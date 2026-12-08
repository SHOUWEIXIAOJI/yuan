"""
calculator.py
所有看板计算函数，输入 DataFrame，输出 API 响应格式
优化项：所有箱量相关数据（自然箱、标准箱、总量）改用整数显示
"""

import pandas as pd
from typing import Dict, List, Any

BIG_QCS   = {"QC05", "QC06", "QC07", "QC08", "QC09", "QC10"}
SMALL_QCS = {"QC01", "QC02", "QC03", "QC04"}

def _safe_div(a: float, b: float, dec: int = 2) -> float:
    if not b or b == 0:
        return 0.0
    return round(a / b, dec)

def _dated(df: pd.DataFrame) -> pd.DataFrame:
    """过滤日期无效的行，供按日期聚合的统计使用。
    拒收：NaN/None、空串、以及 "null"/"nan"/"-" 等占位文本
    （正常情况下 data_loader._parse_date 已拒收，此处做深度防御）。"""
    if df is None or "date" not in df.columns:
        return df
    d = df["date"]
    bad = d.isna() | d.astype(str).str.strip().str.lower().isin(
        ["", "null", "none", "nan", "nat", "-"])
    return df[~bad]

# ── M1 概览 ──────────────────────────────────────────────────────
def calc_m1_overview(df: pd.DataFrame) -> Dict[str, Any]:
    tv = df["volume"].sum()
    tt = df["net_time"].sum()
    return {
        "total_volume":    int(round(tv)),
        "avg_efficiency":  _safe_div(tv, tt),
        "total_net_time":  round(tt, 2),
        "record_count":    int(len(df)),
    }

def calc_m1_qc_volume(df: pd.DataFrame) -> Dict[str, Any]:
    """各桥作业量 — 返回 ECharts 完整配置"""
    g = df.groupby("qc")["volume"].sum().reset_index()
    categories = []
    values = []
    for i in range(1, 11):
        qc = f"QC{i:02d}"
        row = g[g["qc"] == qc]
        categories.append(qc)
        values.append(int(round(row["volume"].values[0])) if len(row) else 0)
    
    bar_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}
    
    return {
        "title": {"text": "各桥作业量", "show": False},
        "legend": {"data": ["作业量"], "top": 0},
        "xAxis": {"type": "category", "data": categories, "axisLabel": {"fontSize": 12}},
        "yAxis": {"type": "value", "name": "自然箱", "axisLabel": {"fontSize": 12}, "nameTextStyle": {"fontSize": 12}},
        "grid": {"left": 60, "right": 20, "top": 40, "bottom": 30},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}},
        "series": [{
            "name": "作业量", "type": "bar",
            "data": values,
            "itemStyle": {"color": bar_grad, "borderRadius": [4, 4, 0, 0]},
            "label": {"show": True, "position": "top", "fontSize": 12, "color": "#6b7280", "formatter": "{c}", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [2, 6]},
            "barMaxWidth": 50,
            "animationDuration": 1200,
            "animationEasing": "cubicOut"
        }]
    }

def calc_m1_qc_efficiency(df: pd.DataFrame) -> Dict[str, Any]:
    """各桥平均效率 — 返回 ECharts 完整配置"""
    g = df.groupby("qc").agg(vol=("volume","sum"), nt=("net_time","sum")).reset_index()
    g["eff"] = g.apply(lambda r: _safe_div(r["vol"], r["nt"]), axis=1)
    categories = []
    values = []
    for i in range(1, 11):
        qc = f"QC{i:02d}"
        row = g[g["qc"] == qc]
        categories.append(qc)
        values.append(float(row["eff"].values[0]) if len(row) else 0.0)
    
    return {
        "title": {"text": "各桥平均效率", "show": False},
        "legend": {"data": ["平均效率"], "top": 0},
        "xAxis": {"type": "category", "data": categories, "axisLabel": {"fontSize": 12}},
        "yAxis": {"type": "value", "name": "箱/时", "axisLabel": {"fontSize": 12}, "nameTextStyle": {"fontSize": 12}},
        "grid": {"left": 60, "right": 20, "top": 40, "bottom": 30},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}},
        "series": [{
            "name": "平均效率", "type": "line",
            "data": values,
            "itemStyle": {"color": "#22c55e"},
            "lineStyle": {"width": 3},
            "symbol": "circle", "symbolSize": 6,
            "areaStyle": {"color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                "colorStops": [{"offset": 0, "color": "rgba(16,185,129,0.3)"}, {"offset": 1, "color": "rgba(16,185,129,0)"}]}},
            "label": {"show": True, "position": "top", "fontSize": 11, "color": "#6b7280", "formatter": "{c}", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [2, 4], "distance": 5, "rotate": 30},
            "smooth": True,
            "animationDuration": 1400,
            "animationEasing": "cubicOut"
        }]
    }

def calc_m1_ship_dist(df: pd.DataFrame) -> Dict[str, Any]:
    """船型分布 — 返回 ECharts 饼图完整配置"""
    g = df.groupby(["ship","voyage"]).size().reset_index(name="count")
    g2 = g.groupby("ship").agg(count=("count","count"), voyage=("voyage","first")).reset_index()
    g2 = g2.sort_values("count", ascending=False).head(15)
    
    pie_data = [{"name": r["ship"], "value": int(r["count"])} for _, r in g2.iterrows()]
    colors = ['#3b82f6', '#22c55e', '#f59e0b', '#ef4444', '#8b5cf6', '#ec4899', '#06b6d4', '#84cc16',
              '#f97316', '#14b8a6', '#6366f1', '#a855f7', '#e11d48', '#0ea5e9', '#64748b']
    
    return {
        "title": {"text": "船型分布", "show": False},
        "legend": {"orient": "vertical", "right": 10, "top": "center", "textStyle": {"fontSize": 12}},
        "color": colors,
        "tooltip": {"trigger": "item", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}, "formatter": "{b}: {c} 艘次 ({d}%)"},
        "series": [{
            "name": "船型", "type": "pie",
            "radius": ["35%", "65%"], "center": ["40%", "50%"],
            "data": pie_data,
            "label": {"show": False, "fontSize": 12},
            "emphasis": {"scale": True, "scaleSize": 8, "label": {"show": True, "fontSize": 14, "fontWeight": "bold", "color": "#1f2937"}},
            "animationType": "scale",
            "animationDuration": 1000,
            "animationEasing": "bounceIn"
        }]
    }

# ── M2 船舶明细 ─────────────────────────────────────────────────
def calc_ships(df: pd.DataFrame) -> List[Dict[str, Any]]:
    if df is None:
        return []
    return df[["qc","ship","trade_route","trade_type","truck_type","net_time","volume","bridge_eff"]].to_dict(orient="records")

def calc_m2_overview(df: pd.DataFrame) -> Dict[str, Any]:
    """M2 KPI 概览"""
    if df is None or df.empty:
        return {"kpis": [
            {"label": "总记录数", "value": 0, "unit": "条", "color": "primary"},
            {"label": "有人记录", "value": 0, "unit": "条", "color": "success"},
            {"label": "无人记录", "value": 0, "unit": "条", "color": "danger"},
            {"label": "平均桥时效率", "value": 0, "unit": "箱/时", "color": "warn", "decimals": 2},
        ]}
    total = len(df)
    you = len(df[df["truck_type"] == "有人"])
    wu = len(df[df["truck_type"] == "无人"])
    avg_eff = _safe_div(df["volume"].sum(), df["net_time"].sum())
    return {"kpis": [
        {"label": "总记录数", "value": total, "unit": "条", "color": "primary"},
        {"label": "有人记录", "value": you, "unit": "条", "color": "success"},
        {"label": "无人记录", "value": wu, "unit": "条", "color": "danger"},
        {"label": "平均桥时效率", "value": avg_eff, "unit": "箱/时", "color": "warn", "decimals": 2},
    ]}

# ── M3 概览 ──────────────────────────────────────────────────────
def calc_m3_overview(df: pd.DataFrame) -> Dict[str, Any]:
    """M3 KPI 概览"""
    if df is None or df.empty:
        return {"kpis": [
            {"label": "有人作业量", "value": 0, "unit": "自然箱", "color": "primary"},
            {"label": "无人作业量", "value": 0, "unit": "自然箱", "color": "danger"},
            {"label": "有人效率", "value": 0, "unit": "箱/时", "color": "success", "decimals": 2},
            {"label": "无人效率", "value": 0, "unit": "箱/时", "color": "warn", "decimals": 2},
        ]}
    you_df = df[df["truck_type"] == "有人"]
    wu_df = df[df["truck_type"] == "无人"]
    you_vol = int(round(you_df["volume"].sum())) if len(you_df) else 0
    wu_vol = int(round(wu_df["volume"].sum())) if len(wu_df) else 0
    you_eff = _safe_div(you_df["volume"].sum(), you_df["net_time"].sum()) if len(you_df) else 0
    wu_eff = _safe_div(wu_df["volume"].sum(), wu_df["net_time"].sum()) if len(wu_df) else 0
    return {"kpis": [
        {"label": "有人作业量", "value": you_vol, "unit": "自然箱", "color": "primary"},
        {"label": "无人作业量", "value": wu_vol, "unit": "自然箱", "color": "danger"},
        {"label": "有人效率", "value": you_eff, "unit": "箱/时", "color": "success", "decimals": 2},
        {"label": "无人效率", "value": wu_eff, "unit": "箱/时", "color": "warn", "decimals": 2},
    ]}

# ── M4 概览 ──────────────────────────────────────────────────────
def calc_m4_overview(df: pd.DataFrame) -> Dict[str, Any]:
    """M4 KPI 概览"""
    if df is None or df.empty:
        return {"kpis": [
            {"label": "有人平均效率", "value": 0, "unit": "箱/时", "color": "primary", "decimals": 2},
            {"label": "无人平均效率", "value": 0, "unit": "箱/时", "color": "danger", "decimals": 2},
            {"label": "最高效率岸桥", "value": "-", "unit": "", "color": "success"},
            {"label": "最低效率岸桥", "value": "-", "unit": "", "color": "warn"},
        ]}
    you_df = df[df["truck_type"] == "有人"]
    wu_df = df[df["truck_type"] == "无人"]
    you_eff = _safe_div(you_df["volume"].sum(), you_df["net_time"].sum()) if len(you_df) else 0
    wu_eff = _safe_div(wu_df["volume"].sum(), wu_df["net_time"].sum()) if len(wu_df) else 0
    
    qc_eff = []
    for i in range(1, 11):
        qc = f"QC{i:02d}"
        sub = df[df["qc"] == qc]
        eff = _safe_div(sub["volume"].sum(), sub["net_time"].sum()) if len(sub) else 0
        if eff > 0:
            qc_eff.append((qc, eff))
    
    max_qc = max(qc_eff, key=lambda x: x[1]) if qc_eff else ("-", 0)
    min_qc = min(qc_eff, key=lambda x: x[1]) if qc_eff else ("-", 0)
    
    return {"kpis": [
        {"label": "有人平均效率", "value": you_eff, "unit": "箱/时", "color": "primary", "decimals": 2},
        {"label": "无人平均效率", "value": wu_eff, "unit": "箱/时", "color": "danger", "decimals": 2},
        {"label": "最高效率岸桥", "value": f"{max_qc[0]} ({max_qc[1]:.2f})", "unit": "", "color": "success"},
        {"label": "最低效率岸桥", "value": f"{min_qc[0]} ({min_qc[1]:.2f})", "unit": "", "color": "warn"},
    ]}

# ── M5 概览 ──────────────────────────────────────────────────────
def calc_m5_overview(df: pd.DataFrame) -> Dict[str, Any]:
    """M5 KPI 概览"""
    if df is None or df.empty or "date" not in df.columns:
        return {"kpis": [
            {"label": "总天数", "value": 0, "unit": "天", "color": "primary"},
            {"label": "日均作业量", "value": 0, "unit": "自然箱", "color": "success"},
            {"label": "日均效率", "value": 0, "unit": "箱/时", "color": "warn", "decimals": 2},
            {"label": "总船舶数", "value": 0, "unit": "艘", "color": "danger"},
        ]}
    g = _dated(df).groupby("date").agg(
        total_volume=("volume","sum"), total_net_time=("net_time","sum"),
        ship_count=("ship","nunique")
    ).reset_index()
    g["avg_efficiency"] = g.apply(lambda r: _safe_div(r["total_volume"], r["total_net_time"]), axis=1)
    
    total_days = len(g)
    avg_volume = int(round(g["total_volume"].mean())) if len(g) else 0
    avg_eff = round(g["avg_efficiency"].mean(), 2) if len(g) else 0
    total_ships = int(df["ship"].nunique())
    
    return {"kpis": [
        {"label": "总天数", "value": total_days, "unit": "天", "color": "primary"},
        {"label": "日均作业量", "value": avg_volume, "unit": "自然箱", "color": "success"},
        {"label": "日均效率", "value": avg_eff, "unit": "箱/时", "color": "warn", "decimals": 2},
        {"label": "总船舶数", "value": total_ships, "unit": "艘", "color": "danger"},
    ]}

# ── QC 统计 ──────────────────────────────────────────────────────
def calc_qc_stats(df: pd.DataFrame) -> List[Dict[str, Any]]:
    g = df.groupby("qc").agg(vol=("volume","sum"), nt=("net_time","sum")).reset_index()
    g["efficiency"] = g.apply(lambda r: _safe_div(r["vol"], r["nt"]), axis=1)
    result = []
    for i in range(1, 11):
        qc = f"QC{i:02d}"
        row = g[g["qc"] == qc]
        if len(row):
            d = row.iloc[0]
            result.append({"qc": qc, "volume": int(round(d["vol"])), "net_time": float(d["nt"]), "efficiency": float(d["efficiency"])})
        else:
            result.append({"qc": qc, "volume": 0, "net_time": 0, "efficiency": 0})
    return result


# ── M1-CH4: 各桥有人/无人集卡作业量对比 ───────────────────────────────
def calc_m1_qc_volume_by_truck(df):
    ordered = [f"QC{i:02d}" for i in range(1, 11)]
    you_data, wu_data = [], []
    for qc in ordered:
        sub = df[df["qc"] == qc]
        you = sub[sub["truck_type"] == "有人"]
        wu  = sub[sub["truck_type"] == "无人"]
        you_data.append(int(round(you["volume"].sum())) if len(you) else 0)
        wu_data.append(int(round(wu["volume"].sum())) if len(wu) else 0)
    bar_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}
    bar2_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                  "colorStops": [{"offset": 0, "color": "#34d399"}, {"offset": 1, "color": "#059669"}]}
    label_cfg = {"show": True, "position": "top", "fontSize": 11, "color": "#6b7280", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [2, 4]}
    series = [
        {"name": "有人集卡", "type": "bar", "itemStyle": {"color": bar_grad}, "data": you_data, "label": label_cfg, "barMaxWidth": 40},
        {"name": "无人集卡", "type": "bar", "itemStyle": {"color": bar2_grad}, "data": wu_data, "label": label_cfg, "barMaxWidth": 40},
    ]
    return {
        "title": {"text": "各桥有人/无人集卡作业量对比", "show": False},
        "legend": {"data": ["有人集卡", "无人集卡"], "top": 0},
        "xAxis": {"type": "category", "data": ordered, "axisLabel": {"fontSize": 12}},
        "yAxis": {"type": "value", "name": "自然箱", "axisLabel": {"fontSize": 12}, "nameTextStyle": {"fontSize": 12}},
        "grid": {"left": 60, "right": 20, "top": 40, "bottom": 30},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}},
        "series": series
    }


# ── M1-CH5: 各桥有人/无人集卡岸桥效率对比 ───────────────────────────────
def calc_m1_qc_efficiency_by_truck(df):
    ordered = [f"QC{i:02d}" for i in range(1, 11)]
    you_data, wu_data = [], []
    for qc in ordered:
        sub = df[df["qc"] == qc]
        you = sub[sub["truck_type"] == "有人"]
        wu  = sub[sub["truck_type"] == "无人"]
        you_data.append(_safe_div(you["volume"].sum(), you["net_time"].sum()) if len(you) else 0)
        wu_data.append(_safe_div(wu["volume"].sum(), wu["net_time"].sum()) if len(wu) else 0)
    bar_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}
    bar2_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                  "colorStops": [{"offset": 0, "color": "#34d399"}, {"offset": 1, "color": "#059669"}]}
    label_cfg = {"show": True, "position": "top", "fontSize": 11, "color": "#6b7280", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [2, 4]}
    series = [
        {"name": "有人集卡", "type": "bar", "itemStyle": {"color": bar_grad}, "data": you_data, "label": label_cfg, "barMaxWidth": 40},
        {"name": "无人集卡", "type": "bar", "itemStyle": {"color": bar2_grad}, "data": wu_data, "label": label_cfg, "barMaxWidth": 40},
    ]
    return {
        "title": {"text": "各桥有人/无人集卡效率对比", "show": False},
        "legend": {"data": ["有人集卡", "无人集卡"], "top": 0},
        "xAxis": {"type": "category", "data": ordered, "axisLabel": {"fontSize": 12}},
        "yAxis": {"type": "value", "name": "箱/时", "axisLabel": {"fontSize": 12}, "nameTextStyle": {"fontSize": 12}},
        "grid": {"left": 60, "right": 20, "top": 40, "bottom": 30},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}},
        "series": series
    }


# ── M3-A ─────────────────────────────────────────────────────────
def calc_m3_module_a(df: pd.DataFrame) -> Dict[str, Any]:
    rows = []
    for tt in ["有人", "无人"]:
        sub = df[df["truck_type"] == tt]
        vt  = sub["volume"].sum()
        vs  = sub[sub["qc"].isin(SMALL_QCS)]["volume"].sum()
        vb  = sub[sub["qc"].isin(BIG_QCS)]["volume"].sum()
        nt  = sub["net_time"].sum()
        nts = sub[sub["qc"].isin(SMALL_QCS)]["net_time"].sum()
        ntb = sub[sub["qc"].isin(BIG_QCS)]["net_time"].sum()
        rows.append({
            "type": tt, "std_box": int(round(sub["std_box"].sum())),
            "net_time": round(nt,2), "vol_small": int(round(vs)), "vol_big": int(round(vb)),
            "volume": int(round(vt)), "eff_small": _safe_div(vs,nts),
            "eff_big": _safe_div(vb,ntb), "efficiency": _safe_div(vt,nt),
            "record_count": int(len(sub)),
        })
    # 合计
    vt  = df["volume"].sum()
    vs  = df[df["qc"].isin(SMALL_QCS)]["volume"].sum()
    vb  = df[df["qc"].isin(BIG_QCS)]["volume"].sum()
    nt  = df["net_time"].sum()
    nts = df[df["qc"].isin(SMALL_QCS)]["net_time"].sum()
    ntb = df[df["qc"].isin(BIG_QCS)]["net_time"].sum()
    rows.append({
        "type":"合计","std_box":int(round(df["std_box"].sum())),"net_time":round(nt,2),
        "vol_small":int(round(vs)),"vol_big":int(round(vb)),"volume":int(round(vt)),
        "eff_small":_safe_div(vs,nts),"eff_big":_safe_div(vb,ntb),"efficiency":_safe_div(vt,nt),
        "record_count":int(len(df)),
    })
    return {"header":["类型","标准箱","净时(h)","小箱","大箱","总箱","小效","大效","效率","记录"],"rows":rows}

# ── M3-B ─────────────────────────────────────────────────────────
def calc_m3_module_b(df: pd.DataFrame) -> Dict[str, Any]:
    if df is None:
        return {"header":["类型","卸船空","卸船重","装船空","装船重"],"rows":[]}
    def sum_cols(d, cols): return int(round(d[cols].sum().sum()))
    rows = []
    for tt in ["有人","无人"]:
        sub = df[df["truck_type"]==tt]
        rows.append({
            "type":tt,
            "卸船空":sum_cols(sub,["xc_k_20","xc_k_40","xc_k_ns"]),
            "卸船重":sum_cols(sub,["xc_z_20","xc_z_40","xc_z_ns"]),
            "装船空":sum_cols(sub,["zc_k_20","zc_k_40","zc_k_ns"]),
            "装船重":sum_cols(sub,["zc_z_20","zc_z_40","zc_z_ns"]),
        })
    rows.append({
        "type":"合计",
        "卸船空":sum_cols(df,["xc_k_20","xc_k_40","xc_k_ns"]),
        "卸船重":sum_cols(df,["xc_z_20","xc_z_40","xc_z_ns"]),
        "装船空":sum_cols(df,["zc_k_20","zc_k_40","zc_k_ns"]),
        "装船重":sum_cols(df,["zc_z_20","zc_z_40","zc_z_ns"]),
    })
    return {"header":["类型","卸船空","卸船重","装船空","装船重"],"rows":rows}

def calc_m3_box_chart(df: pd.DataFrame) -> Dict[str, Any]:
    rows = calc_m3_module_b(df)["rows"]
    cats = [r["type"] for r in rows]
    gradient_colors = [
        ["#60a5fa", "#2563eb"],   # 卸船空 - 蓝
        ["#34d399", "#059669"],   # 卸船重 - 绿
        ["#fbbf24", "#d97706"],   # 装船空 - 黄
        ["#f87171", "#dc2626"],   # 装船重 - 红
    ]
    label_cfg = {"show": True, "position": "top", "fontSize": 11, "color": "#6b7280", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [2, 4]}
    series = []
    for i, (name, key) in enumerate([("卸船空","卸船空"),("卸船重","卸船重"),("装船空","装船空"),("装船重","装船重")]):
        gc = gradient_colors[i]
        series.append({
            "name": name, "type": "bar",
            "itemStyle": {
                "color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                    "colorStops": [{"offset": 0, "color": gc[0]}, {"offset": 1, "color": gc[1]}]}
            },
            "data": [r[key] for r in rows],
            "label": label_cfg,
            "barMaxWidth": 40
        })
    return {
        "title": {"text": "装卸船对比", "show": False},
        "legend": {"data": [s["name"] for s in series], "top": 0},
        "xAxis": {"type": "category", "data": cats, "axisLabel": {"fontSize": 12}},
        "yAxis": {"type": "value", "name": "自然箱数量", "axisLabel": {"fontSize": 12}, "nameTextStyle": {"fontSize": 12}},
        "grid": {"left": 60, "right": 20, "top": 40, "bottom": 30},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}},
        "series": series
    }

# ── M4-D ─────────────────────────────────────────────────────────
def calc_m4_driver_comparison(df: pd.DataFrame) -> Dict[str, Any]:
    ordered = [f"QC{i:02d}" for i in range(1,11)]
    you_data, wu_data, tot_data = [], [], []
    for qc in ordered:
        sub = df[df["qc"]==qc]
        you = sub[sub["truck_type"]=="有人"]
        wu  = sub[sub["truck_type"]=="无人"]
        you_data.append(_safe_div(you["volume"].sum(),you["net_time"].sum()) if len(you) else 0)
        wu_data.append(_safe_div(wu["volume"].sum(),wu["net_time"].sum()) if len(wu) else 0)
        tot_data.append(_safe_div(sub["volume"].sum(),sub["net_time"].sum()) if len(sub) else 0)
    bar_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}
    bar2_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                  "colorStops": [{"offset": 0, "color": "#34d399"}, {"offset": 1, "color": "#059669"}]}
    label_bar = {"show": True, "position": "top", "fontSize": 10, "color": "#6b7280", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [1, 3], "distance": 3}
    label_line = {"show": True, "position": "top", "fontSize": 10, "color": "#f59e0b", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [1, 3], "distance": 3, "rotate": 45}
    series = [
        {"name":"有人集卡","type":"bar","itemStyle":{"color": bar_grad},"data":you_data,"label":label_bar,"barMaxWidth":35},
        {"name":"无人集卡","type":"bar","itemStyle":{"color": bar2_grad},"data":wu_data,"label":label_bar,"barMaxWidth":35},
        {"name":"合计效率","type":"line","lineStyle":{"type":"dashed","width":3},"itemStyle":{"color":"#f59e0b"},"symbol":"circle","symbolSize":5,"data":tot_data,"label":label_line},
    ]
    return {
        "title": {"text": "有人/无人效率对比", "show": False},
        "legend":{"data":["有人集卡","无人集卡","合计效率"],"top":0},
        "xAxis":{"type":"category","data":ordered,"axisLabel":{"fontSize":12}},
        "yAxis":{"type":"value","name":"效率（箱/时）","axisLabel":{"fontSize":12},"nameTextStyle":{"fontSize":12}},
        "grid": {"left": 60, "right": 20, "top": 40, "bottom": 30},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}},
        "series":series
    }

# ── M4-E: 图表配置 ─────────────────────────────────────────────────
def calc_m4_unmanned_trend_chart(df: pd.DataFrame) -> Dict[str, Any]:
    """无人作业趋势 — 仅返回 ECharts 图表配置"""
    if df is None or df.empty or "truck_type" not in df.columns:
        return {"legend":{},"xAxis":{},"yAxis":[],"series":[]}
    sub = df[df["truck_type"]=="无人"].copy()
    if sub.empty or "date" not in sub.columns:
        return {"legend":{},"xAxis":{},"yAxis":[],"series":[]}
    g = _dated(sub).groupby("date").agg(net_time=("net_time","sum"),volume=("std_box","sum")).reset_index().sort_values("date")
    avg_nt = round(g["net_time"].mean(), 2) if len(g) else 0
    avg_vol = int(round(g["volume"].mean())) if len(g) else 0
    dates = g["date"].tolist() + ["平均值"]
    bar_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}
    label_cfg = {"show": True, "position": "top", "fontSize": 11, "color": "#6b7280", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [2, 4]}
    label_line = {"show": True, "position": "top", "fontSize": 10, "color": "#d97706", "backgroundColor": "rgba(255,255,255,0.9)", "padding": [2, 4], "distance": 3}
    series = [
        {"name":"作业时长(H)","type":"bar","itemStyle":{"color": bar_grad},"data":g["net_time"].round(2).tolist() + [avg_nt],"label":label_cfg,"barMaxWidth":40},
        {"name":"标准箱","type":"line","itemStyle":{"color":"#f59e0b"},"yAxisIndex":1,"symbol":"circle","symbolSize":6,
         "lineStyle":{"width": 3},"data":[int(round(v)) for v in g["volume"].tolist()] + [avg_vol],"label":label_line},
    ]
    return {
        "title": {"text": "无人作业趋势", "show": False},
        "legend":{"data":["作业时长(H)","标准箱"],"top":0},
        "xAxis":{"type":"category","data":dates,"axisLabel":{"fontSize":12}},
        "yAxis":[{"type":"value","name":"作业时长(H)","position":"left","axisLabel":{"fontSize":12},"nameTextStyle":{"fontSize":12}},
                 {"type":"value","name":"标准箱","position":"right","splitLine":{"show":False},"axisLabel":{"fontSize":12},"nameTextStyle":{"fontSize":12}}],
        "grid": {"left": 70, "right": 70, "top": 40, "bottom": 30},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)", "borderColor": "#e5e7eb", "borderWidth": 1, "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 13}},
        "series":series,
    }

# ── M4-E: 表格数据 ─────────────────────────────────────────────────
def calc_m4_unmanned_trend_table(df: pd.DataFrame) -> Dict[str, Any]:
    """无人作业趋势 — 仅返回表格数据"""
    if df is None or df.empty or "truck_type" not in df.columns:
        return {"title": "无人作业趋势统计", "header": ["日期", "作业时长(H)", "标准箱"], "rows": []}
    sub = df[df["truck_type"]=="无人"].copy()
    if sub.empty or "date" not in sub.columns:
        return {"title": "无人作业趋势统计", "header": ["日期", "作业时长(H)", "标准箱"], "rows": []}
    g = _dated(sub).groupby("date").agg(net_time=("net_time","sum"),volume=("std_box","sum")).reset_index().sort_values("date")
    rows = [{"日期": r["date"], "作业时长(H)": round(r["net_time"], 2), "标准箱": int(round(r["volume"]))} for _, r in g.iterrows()]
    # 平均值行
    avg_nt = round(g["net_time"].mean(), 2) if len(g) else 0
    avg_vol = int(round(g["volume"].mean())) if len(g) else 0
    rows.append({"日期": "平均值", "作业时长(H)": avg_nt, "标准箱": avg_vol})
    return {"title": "无人作业趋势统计", "header": ["日期", "作业时长(H)", "标准箱"], "rows": rows}

# ── M5 日报 ──────────────────────────────────────────────────────
def calc_daily(df: pd.DataFrame) -> List[Dict[str, Any]]:
    if df is None or "date" not in df.columns:
        return []
    g = _dated(df).groupby("date").agg(
        total_volume=("volume","sum"), total_net_time=("net_time","sum"),
        ship_count=("ship","nunique"), record_count=("volume","count")
    ).reset_index().sort_values("date")
    g["avg_efficiency"] = g.apply(lambda r: _safe_div(r["total_volume"],r["total_net_time"]), axis=1)
    result = []
    for _, r in g.iterrows():
        result.append({
            "date": r["date"], "total_volume": int(round(r["total_volume"])),
            "total_net_time": round(r["total_net_time"],2), "avg_efficiency": round(r["avg_efficiency"],2),
            "ship_count": int(r["ship_count"]), "record_count": int(r["record_count"]),
        })
    return result


# ── M5 汇总 ──────────────────────────────────────────────────────
def calc_m5_summary(df: pd.DataFrame) -> Dict[str, Any]:
    """M5-SUM: 作业汇总摘要"""
    if df is None or df.empty:
        return {
            "total_hours": 0, "total_volume": 0, "total_teu": 0,
            "big_hours": 0, "big_volume": 0, "big_teu": 0, "big_eff": 0,
            "small_hours": 0, "small_volume": 0, "small_teu": 0, "small_eff": 0,
        }
    df = df[df["truck_type"] == "无人"]
    if df.empty:
        return {"total_hours": 0, "total_volume": 0, "total_teu": 0,
                "big_hours": 0, "big_volume": 0, "big_teu": 0, "big_eff": 0,
                "small_hours": 0, "small_volume": 0, "small_teu": 0, "small_eff": 0}
    # total
    total_hours = round(df["net_time"].sum(), 2)
    total_volume = int(round(df["volume"].sum()))
    total_teu = int(round(df["std_box"].sum()))
    # big cranes
    big = df[df["qc"].isin(BIG_QCS)]
    big_hours = round(big["net_time"].sum(), 2)
    big_volume = int(round(big["volume"].sum()))
    big_teu = int(round(big["std_box"].sum()))
    big_eff = _safe_div(big_volume, big_hours)
    # small cranes
    small = df[df["qc"].isin(SMALL_QCS)]
    small_hours = round(small["net_time"].sum(), 2)
    small_volume = int(round(small["volume"].sum()))
    small_teu = int(round(small["std_box"].sum()))
    small_eff = _safe_div(small_volume, small_hours)
    return {
        "total_hours": total_hours, "total_volume": total_volume, "total_teu": total_teu,
        "big_hours": big_hours, "big_volume": big_volume, "big_teu": big_teu, "big_eff": big_eff,
        "small_hours": small_hours, "small_volume": small_volume, "small_teu": small_teu, "small_eff": small_eff,
    }

# ════════════════════════════════════════════════════════════════════
#  M2-R 出口航线分析（有人集卡 vs 无人集卡）
# ════════════════════════════════════════════════════════════════════
TOP_N_ROUTE = 12   # 最多显示前 N 条航线，其余归入"其他"

def _calc_route_pivot(df: pd.DataFrame):
    """返回 (透视表, 航线列表, 航线别名映射) — 透视表 index=航线, columns=truck_type"""
    d = df[df["truck_type"].isin(["有人", "无人"])].copy()
    d = d[d["trade_route"].notna() & (d["trade_route"].astype(str).str.strip() != "")]
    if d.empty:
        return pd.DataFrame(columns=["vol", "nt", "eff"]), [], {}

    g = d.groupby(["trade_route", "truck_type"]).agg(
        vol=("volume", "sum"), nt=("net_time", "sum"),
        qc=("qc", "nunique"), ship=("ship", "nunique"), n=("volume", "count")
    ).reset_index()
    g["eff"] = g.apply(lambda r: _safe_div(r["vol"], r["nt"]), axis=1)

    route_tot = g.groupby("trade_route")["vol"].sum().sort_values(ascending=False)
    top_routes = route_tot.head(TOP_N_ROUTE).index.tolist()
    other_routes = route_tot.iloc[TOP_N_ROUTE:].index.tolist()

    if other_routes:
        # 归并 others
        extra = g[g["trade_route"].isin(other_routes)].groupby("truck_type").agg(
            vol=("vol", "sum"), nt=("nt", "sum"),
            qc=("qc", "nunique"), ship=("ship", "nunique"), n=("n", "sum")
        ).reset_index()
        extra["eff"] = extra.apply(lambda r: _safe_div(r["vol"], r["nt"]), axis=1)
        extra["trade_route"] = "其他"
        g = pd.concat([g[g["trade_route"].isin(top_routes)], extra], ignore_index=True)

    pivot = g.pivot_table(index="trade_route", columns="truck_type",
                           values=["vol", "nt", "eff", "qc", "ship", "n"],
                           aggfunc="first").fillna(0)
    pivot.columns = [f"{c[1]}_{c[0]}" for c in pivot.columns]
    pivot = pivot.reset_index()
    for col in ["有人_vol", "无人_vol", "有人_nt", "无人_nt",
                "有人_eff", "无人_eff", "有人_n", "无人_n"]:
        if col not in pivot.columns:
            pivot[col] = 0.0
    pivot["total_vol"] = pivot["有人_vol"] + pivot["无人_vol"]
    pivot["you_eff"] = pivot["有人_eff"]
    pivot["wu_eff"] = pivot["无人_eff"]
    pivot["eff_diff"] = round(pivot["you_eff"] - pivot["wu_eff"], 2)
    pivot = pivot.sort_values("total_vol", ascending=False)
    return pivot, top_routes, {}

def calc_m2_route_overview(df: pd.DataFrame) -> Dict[str, Any]:
    """M2-R KPI 概览：航线数、人/无人占比、效率差"""
    if df is None or df.empty:
        return {"kpis": [
            {"label": "航线总数",      "value": 0, "unit": "条",   "color": "primary"},
            {"label": "有人作业量占比", "value": 0,  "unit": "%",   "color": "success", "decimals": 1},
            {"label": "无人作业量占比", "value": 0,  "unit": "%",   "color": "danger",  "decimals": 1},
            {"label": "人/无人效率差",  "value": 0,  "unit": "箱/时", "color": "warn",    "decimals": 2},
        ]}
    pivot, _, _ = _calc_route_pivot(df)
    total_vol = pivot["total_vol"].sum() if len(pivot) else 0
    you_vol   = pivot["有人_vol"].sum()
    wu_vol    = pivot["无人_vol"].sum()
    you_nt    = pivot[pivot["有人_nt"] > 0]["有人_nt"].sum()
    wu_nt     = pivot[pivot["无人_nt"] > 0]["无人_nt"].sum()
    you_eff   = _safe_div(you_vol, you_nt)
    wu_eff    = _safe_div(wu_vol, wu_nt)
    eff_diff  = round(you_eff - wu_eff, 2)
    you_pct   = round(you_vol / total_vol * 100, 1) if total_vol else 0
    wu_pct    = round(wu_vol  / total_vol * 100, 1) if total_vol else 0
    route_cnt = len(pivot)
    return {"kpis": [
        {"label": "航线总数",      "value": route_cnt, "unit": "条",    "color": "primary"},
        {"label": "有人作业量占比", "value": you_pct,   "unit": "%  ", "color": "success", "decimals": 1},
        {"label": "无人作业量占比", "value": wu_pct,    "unit": "%  ", "color": "danger",  "decimals": 1},
        {"label": "人/无人效率差",  "value": eff_diff,  "unit": "箱/时", "color": "warn",    "decimals": 2},
    ]}

def calc_m2_route_volume_chart(df: pd.DataFrame) -> Dict[str, Any]:
    """M2-R1 各航线 有人/无人 作业量对比 — 分组柱状图"""
    if df is None or df.empty:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}
    pivot, _, _ = _calc_route_pivot(df)
    if pivot.empty:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}

    routes   = pivot["trade_route"].tolist()
    you_data = [int(round(v)) for v in pivot["有人_vol"]]
    wu_data  = [int(round(v)) for v in pivot["无人_vol"]]

    bar_grad  = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}
    bar2_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#34d399"}, {"offset": 1, "color": "#059669"}]}
    label_cfg = {"show": True, "position": "top", "fontSize": 9, "color": "#6b7280",
                 "backgroundColor": "rgba(255,255,255,0.9)", "padding": [1, 2], "distance": 2}
    return {
        "title":  {"text": "各航线作业量对比", "show": False},
        "legend":  {"data": ["有人集卡", "无人集卡"], "top": 0},
        "xAxis":   {"type": "category", "data": routes, "axisLabel": {"fontSize": 11, "rotate": 20}},
        "yAxis":   {"type": "value", "name": "自然箱", "axisLabel": {"fontSize": 11}, "nameTextStyle": {"fontSize": 11}},
        "grid":    {"left": 55, "right": 15, "top": 38, "bottom": 55},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)",
                     "borderColor": "#e5e7eb", "borderWidth": 1,
                     "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 12}},
        "series": [
            {"name": "有人集卡", "type": "bar",
             "itemStyle": {"color": bar_grad}, "data": you_data,
             "label": label_cfg, "barMaxWidth": 28, "animationDuration": 1000},
            {"name": "无人集卡", "type": "bar",
             "itemStyle": {"color": bar2_grad}, "data": wu_data,
             "label": label_cfg, "barMaxWidth": 28, "animationDuration": 1000},
        ]
    }

def calc_m2_route_efficiency_chart(df: pd.DataFrame) -> Dict[str, Any]:
    """M2-R2 各航线 有人/无人 平均效率对比 — 分组柱状图"""
    if df is None or df.empty:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}
    pivot, _, _ = _calc_route_pivot(df)
    if pivot.empty:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}

    routes   = pivot["trade_route"].tolist()
    you_data = [round(float(v), 1) for v in pivot["有人_eff"]]
    wu_data  = [round(float(v), 1) for v in pivot["无人_eff"]]

    bar_grad  = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}
    bar2_grad = {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                 "colorStops": [{"offset": 0, "color": "#34d399"}, {"offset": 1, "color": "#059669"}]}
    label_cfg = {"show": True, "position": "top", "fontSize": 9, "color": "#6b7280",
                 "backgroundColor": "rgba(255,255,255,0.9)", "padding": [1, 2], "distance": 2}
    return {
        "title":  {"text": "各航线效率对比", "show": False},
        "legend":  {"data": ["有人集卡", "无人集卡"], "top": 0},
        "xAxis":   {"type": "category", "data": routes, "axisLabel": {"fontSize": 11, "rotate": 20}},
        "yAxis":   {"type": "value", "name": "箱/时", "axisLabel": {"fontSize": 11}, "nameTextStyle": {"fontSize": 11}},
        "grid":    {"left": 55, "right": 15, "top": 38, "bottom": 55},
        "tooltip": {"trigger": "axis", "backgroundColor": "rgba(255,255,255,0.96)",
                     "borderColor": "#e5e7eb", "borderWidth": 1,
                     "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 12}},
        "series": [
            {"name": "有人集卡", "type": "bar",
             "itemStyle": {"color": bar_grad}, "data": you_data,
             "label": label_cfg, "barMaxWidth": 28, "animationDuration": 1000},
            {"name": "无人集卡", "type": "bar",
             "itemStyle": {"color": bar2_grad}, "data": wu_data,
             "label": label_cfg, "barMaxWidth": 28, "animationDuration": 1000},
        ]
    }

def calc_m2_route_share_chart(df: pd.DataFrame) -> Dict[str, Any]:
    """M2-R3 各航线 有人/无人 作业量占比 — 100% 堆叠柱状图"""
    if df is None or df.empty:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}
    pivot, _, _ = _calc_route_pivot(df)
    if pivot.empty:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}

    routes  = pivot["trade_route"].tolist()
    totals  = pivot["total_vol"].values
    you_pct = [round(v / t * 100, 1) if t > 0 else 0 for v, t in zip(pivot["有人_vol"], totals)]
    wu_pct  = [round(v / t * 100, 1) if t > 0 else 0 for v, t in zip(pivot["无人_vol"], totals)]
    you_abs = [int(round(v)) for v in pivot["有人_vol"]]
    wu_abs  = [int(round(v)) for v in pivot["无人_vol"]]

    def label_formatter(p):
        v = p.value
        return f"{v:.0f}%" if v > 8 else ""

    return {
        "title":  {"text": "各航线作业量占比", "show": False},
        "legend":  {"data": ["有人集卡", "无人集卡"], "top": 0},
        "xAxis":   {"type": "category", "data": routes, "axisLabel": {"fontSize": 11, "rotate": 20}},
        "yAxis":   {"type": "value", "name": "%", "max": 100,
                     "axisLabel": {"fontSize": 11, "formatter": "{value}%"}, "nameTextStyle": {"fontSize": 11}},
        "grid":    {"left": 55, "right": 15, "top": 38, "bottom": 55},
        "tooltip": {"trigger": "axis",
                     "formatter": lambda p: f"{p.name}<br/>有人: {you_abs[p.dataIndex]:,} 箱 ({you_pct[p.dataIndex]:.1f}%)<br/>无人: {wu_abs[p.dataIndex]:,} 箱 ({wu_pct[p.dataIndex]:.1f}%)",
                     "backgroundColor": "rgba(255,255,255,0.96)",
                     "borderColor": "#e5e7eb", "borderWidth": 1,
                     "padding": [8, 12], "textStyle": {"color": "#1f2937", "fontSize": 12}},
        "series": [
            {"name": "有人集卡", "type": "bar", "stack": "total",
             "itemStyle": {"color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                           "colorStops": [{"offset": 0, "color": "#60a5fa"}, {"offset": 1, "color": "#2563eb"}]}},
             "data": you_pct, "barMaxWidth": 40, "animationDuration": 1000,
             "label": {"show": True, "position": "inside", "fontSize": 9,
                       "color": "#fff", "formatter": label_formatter}},
            {"name": "无人集卡", "type": "bar", "stack": "total",
             "itemStyle": {"color": {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                           "colorStops": [{"offset": 0, "color": "#34d399"}, {"offset": 1, "color": "#059669"}]}},
             "data": wu_pct, "barMaxWidth": 40, "animationDuration": 1000,
             "label": {"show": True, "position": "inside", "fontSize": 9,
                       "color": "#fff", "formatter": label_formatter}},
        ]
    }

def calc_m2_route_details(df: pd.DataFrame) -> Dict[str, Any]:
    """M2-RT 航线对比明细表"""
    if df is None or df.empty:
        return {"header": [], "rows": []}
    pivot, _, _ = _calc_route_pivot(df)
    if pivot.empty:
        return {"header": [], "rows": []}
    rows = []
    for _, r in pivot.iterrows():
        you_vol = int(round(r["有人_vol"]))
        wu_vol  = int(round(r["无人_vol"]))
        total   = int(round(r["total_vol"]))
        you_eff = round(float(r["有人_eff"]), 2)
        wu_eff  = round(float(r["无人_eff"]), 2)
        n       = int(round(r["有人_n"])) + int(round(r["无人_n"]))
        rows.append({
            "航线名称":   r["trade_route"],
            "有人作业量": you_vol,
            "无人作业量": wu_vol,
            "合计作业量": total,
            "有人效率":  you_eff,
            "无人效率":  wu_eff,
            "效率差":    round(you_eff - wu_eff, 2),
            "记录数":    n,
        })
    return {
        "header": ["航线名称", "有人作业量", "无人作业量", "合计作业量", "有人效率", "无人效率", "效率差", "记录数"],
        "rows":   rows,
    }

