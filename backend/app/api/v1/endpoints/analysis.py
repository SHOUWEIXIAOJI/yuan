"""Efficiency analysis endpoints — factor correlation and feature importance."""
import logging
from datetime import datetime
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func, text
import pandas as pd
import numpy as np

from app.core.database import get_db
from app.core.response import success, error
from app.core.helpers import best_import_id as _best_import_id, parse_qc_detail as _parse_qc_detail
from app.models.models import Container

logger = logging.getLogger(__name__)
router = APIRouter()


def _build_efficiency_df(db: Session, ship_visit_ids: list[str] | None = None) -> pd.DataFrame:
    """Build DataFrame with Y (efficiency) and X variables for each crane×voyage.
    
    Returns one row per valid (non-zero-duration) crane×ship_visit observation.
    Y = workload / work_hours (boxes per hour)
    """
    # Step 1: find best import_id per ship_visit_id
    sql = "SELECT ship_visit_id, import_id, COUNT(*) as cnt FROM containers"
    params = {}
    if ship_visit_ids:
        placeholders = ",".join(f":vid{i}" for i in range(len(ship_visit_ids)))
        sql += f" WHERE ship_visit_id IN ({placeholders})"
        params = {f"vid{i}": v for i, v in enumerate(ship_visit_ids)}
    sql += " GROUP BY ship_visit_id, import_id"
    rows = db.execute(text(sql), params).fetchall()
    best_import = {}
    for r in rows:
        vid, iid, cnt = r[0], r[1], r[2]
        if vid not in best_import or cnt > best_import[vid][1]:
            best_import[vid] = (iid, cnt)

    # Step 2: for each ship, get qc_detail and build crane×voyage observations
    observations = []
    for vid, (iid, _) in best_import.items():
        sv = db.execute(text(
            "SELECT qc_detail FROM ship_visits "
            "WHERE ship_visit_id = :vid AND import_id = :iid"
        ), {"vid": vid, "iid": iid}).fetchone()
        if not sv or not sv[0]:
            continue
        cranes = _parse_qc_detail(sv[0])
        for c in cranes:
            # Skip zero-duration or near-zero-duration (< 6 minutes)
            # Near-zero durations produce extreme efficiency values (e.g. 2 boxes in 14s = 514 box/h)
            # which are data artifacts, not real productivity measurements
            if c["start_time"] and c["end_time"] and c["start_time"] == c["end_time"]:
                continue
            if not c["start_time"] or not c["end_time"]:
                continue
            work_hours = (c["end_time"] - c["start_time"]).total_seconds() / 3600.0
            if work_hours < 0.1:  # < 6 minutes → exclude as unreliable
                continue
            efficiency = c["workload"] / work_hours
            observations.append({
                "ship_visit_id": vid,
                "quay_crane": c["quay_crane"],
                "workload": c["workload"],
                "work_hours": round(work_hours, 2),
                "efficiency": round(efficiency, 2),
                "import_id": iid,
            })

    if not observations:
        return pd.DataFrame()

    # Step 3: query container-level X variables per ship_visit
    crane_container_map = {}  # (vid, crane) -> list of container rows
    for vid, (iid, _) in best_import.items():
        # Only query ships that appear in observations
        if not any(o["ship_visit_id"] == vid for o in observations):
            continue
        rows = db.execute(text(
            "SELECT quay_crane, equipment, yard_position, truck_no, truck_operator, "
            "  load_discharge_status, unit_size_code, unit_type_code "
            "FROM containers "
            "WHERE ship_visit_id = :vid AND import_id = :iid"
        ), {"vid": vid, "iid": iid}).fetchall()
        # Group by quay_crane
        for r in rows:
            key = (vid, r[0])  # (ship_visit_id, quay_crane)
            if key not in crane_container_map:
                crane_container_map[key] = []
            crane_container_map[key].append({
                "equipment": r[1],
                "yard_position": r[2],
                "truck_no": r[3],
                "truck_operator": r[4],
                "load_discharge_status": r[5],
                "unit_size_code": r[6],
                "unit_type_code": r[7],
            })

    # Step 4: compute X variables for each observation
    for o in observations:
        key = (o["ship_visit_id"], o["quay_crane"])
        containers = crane_container_map.get(key, [])
        n = len(containers)

        # --- Dimension 1: Equipment resources (x1-x6) ---
        # Equipment grouped by prefix: QL=正面吊/牵引, JC=场桥, JQ=集卡
        ql_set = set(c["equipment"] for c in containers if c["equipment"] and c["equipment"].startswith("QL"))
        jc_set = set(c["equipment"] for c in containers if c["equipment"] and c["equipment"].startswith("JC"))
        jq_set = set(c["equipment"] for c in containers if c["equipment"] and c["equipment"].startswith("JQ"))
        ql_count = len(ql_set)
        jc_count = len(jc_set)
        jq_count = len(jq_set)
        o["ql_count"] = ql_count
        o["jc_count"] = jc_count
        o["jq_count"] = jq_count
        o["ql_avg_workload"] = round(n / max(ql_count, 1), 2)
        o["jc_avg_workload"] = round(n / max(jc_count, 1), 2)
        o["jq_avg_workload"] = round(n / max(jq_count, 1), 2)

        # --- Dimension 2: Yard distribution (x4-x6) ---
        yard_zones = [c["yard_position"][:3] for c in containers if c["yard_position"] and len(c["yard_position"]) >= 3]
        yard_zone_set = set(yard_zones)
        # x4: yard block dispersion (number of distinct blocks)
        o["yard_block_count"] = len(yard_zone_set)
        # x5: HHI concentration index (sum of squared shares)
        if yard_zones:
            from collections import Counter
            zone_counts = Counter(yard_zones)
            total_yard = len(yard_zones)
            hhi = sum((cnt / total_yard) ** 2 for cnt in zone_counts.values())
            o["yard_hhi"] = round(hhi, 4)
        else:
            o["yard_hhi"] = 0.0
        # x6: avg boxes per block
        o["avg_boxes_per_block"] = round(n / max(len(yard_zone_set), 1), 2)

        # --- Dimension 3: Truck resources (x10-x11) ---
        truck_set = set(c["truck_no"] for c in containers if c["truck_no"])
        o["truck_count"] = len(truck_set)
        # trucks per box — 衡量拖车充裕度
        o["trucks_per_box"] = round(len(truck_set) / max(n, 1), 4)

        # --- Dimension 4: Load/discharge type (x11-x12) ---
        si_count = sum(1 for c in containers if c["load_discharge_status"] == "SI")
        so_count = sum(1 for c in containers if c["load_discharge_status"] == "SO")
        # x11: SI ratio
        o["si_ratio"] = round(si_count / max(n, 1), 4)
        # x12: purity (max of SI/SO ratio — closer to 1 = more pure operation)
        o["operation_purity"] = round(max(si_count, so_count) / max(n, 1), 4)

        # --- Dimension 5: Container characteristics (x14) ---
        size_40_count = sum(1 for c in containers if c["unit_size_code"] and "40" in str(c["unit_size_code"]))
        o["size_40_ratio"] = round(size_40_count / max(n, 1), 4)

        # --- Dimension 6: Scale (x15) ---
        # x15: work_hours already set above

    df = pd.DataFrame(observations)
    logger.info(f"Built efficiency DataFrame: {len(df)} observations, {len(df.columns)} columns")
    return df


def _controllable_factors() -> dict:
    """Define controllable factors with direction hints for optimization."""
    return {
        "ql_count": {"label": "QL数量", "direction": "optimal", "unit": "台", "hint": "匹配作业节奏，过多造成拥堵"},
        "jc_count": {"label": "JC数量", "direction": "optimal", "unit": "台", "hint": "场桥配比需与岸桥节奏匹配"},
        "jq_count": {"label": "JQ数量", "direction": "optimal", "unit": "台", "hint": "集卡配比需与装卸量匹配"},
        "ql_avg_workload": {"label": "QL平均作业量", "direction": "positive", "unit": "箱/台", "hint": "每台QL处理箱量越高，效率越高，说明QL利用率好"},
        "jc_avg_workload": {"label": "JC平均作业量", "direction": "positive", "unit": "箱/台", "hint": "每台JC处理箱量越高，效率越高"},
        "jq_avg_workload": {"label": "JQ平均作业量", "direction": "positive", "unit": "箱/台", "hint": "每台JQ处理箱量越高，效率越高"},
        "yard_block_count": {"label": "堆场区块数", "direction": "negative", "unit": "个", "hint": "区块越少越集中，跨区运输少，效率高"},
        "avg_boxes_per_block": {"label": "区块均箱量", "direction": "positive", "unit": "箱/区", "hint": "每区箱量越集中，效率越高"},
        "truck_count": {"label": "拖车数", "direction": "optimal", "unit": "辆", "hint": "拖车过多造成拥堵，过少造成等待"},
        "trucks_per_box": {"label": "每箱分配拖车数", "direction": "negative", "unit": "辆/箱", "hint": "拖车/箱比过高说明拥堵，配比需优化"},
    }


@router.get("/optimization-benchmarks")
def optimization_benchmarks(
    routes: str = "",
    db: Session = Depends(get_db),
):
    """Return recommended ranges for controllable factors based on high-efficiency group.
    
    High-efficiency = efficiency > Q75 (top 25%). Returns P25-P75 of that group as 'recommended range'.
    """
    svids = None
    route_list_param = [r.strip() for r in routes.split(",") if r.strip()] if routes else None
    if route_list_param:
        placeholders = ",".join(f":r{i}" for i in range(len(route_list_param)))
        params = {f"r{i}": v for i, v in enumerate(route_list_param)}
        rows = db.execute(text(
            f"SELECT DISTINCT ship_visit_id FROM ship_visits WHERE route IN ({placeholders})"
        ), params).fetchall()
        svids = [r[0] for r in rows]

    df = _build_efficiency_df(db, ship_visit_ids=svids)
    if df.empty or len(df) < 10:
        return error(1, "数据不足，无法计算优化基准")

    # Define high-efficiency group: efficiency > Q75 (top 25%)
    eff_q75 = df["efficiency"].quantile(0.75)
    high_eff = df[df["efficiency"] > eff_q75]
    if len(high_eff) < 5:
        return error(1, "高效组样本不足")

    cf = _controllable_factors()
    benchmarks = []
    for key, info in cf.items():
        if key not in df.columns:
            continue
        all_vals = df[key].dropna()
        high_vals = high_eff[key].dropna()
        if len(high_vals) < 3:
            continue
        benchmarks.append({
            "factor": key,
            "label": info["label"],
            "direction": info["direction"],
            "unit": info["unit"],
            "hint": info["hint"],
            "all_stats": {
                "mean": round(float(all_vals.mean()), 2),
                "p25": round(float(all_vals.quantile(0.25)), 2),
                "p50": round(float(all_vals.quantile(0.50)), 2),
                "p75": round(float(all_vals.quantile(0.75)), 2),
            },
            "high_eff_stats": {
                "mean": round(float(high_vals.mean()), 2),
                "p25": round(float(high_vals.quantile(0.25)), 2),
                "p50": round(float(high_vals.quantile(0.50)), 2),
                "p75": round(float(high_vals.quantile(0.75)), 2),
            },
            "recommended_range": {
                "low": round(float(high_vals.quantile(0.25)), 2),
                "high": round(float(high_vals.quantile(0.75)), 2),
            },
            "n_high_eff": int(len(high_vals)),
            "n_total": int(len(all_vals)),
            "efficiency_threshold": round(float(eff_q75), 2),
        })

    return success({
        "n_total": int(len(df)),
        "n_high_efficiency": int(len(high_eff)),
        "efficiency_threshold": round(float(eff_q75), 2),
        "benchmarks": benchmarks,
    })


@router.get("/optimization-diagnosis")
def optimization_diagnosis(
    routes: str = "",
    db: Session = Depends(get_db),
):
    """Diagnose each route's average configuration vs recommended benchmarks."""
    route_list_param = [r.strip() for r in routes.split(",") if r.strip()] if routes else None

    # Get all data first for benchmarks
    df = _build_efficiency_df(db)
    if df.empty or len(df) < 10:
        return error(1, "数据不足，无法进行诊断")

    # Compute benchmarks from all data — high-efficiency = top 25%
    eff_q75 = df["efficiency"].quantile(0.75)
    high_eff = df[df["efficiency"] > eff_q75]
    cf = _controllable_factors()

    # Build benchmark lookup
    benchmark_lookup = {}
    for key, info in cf.items():
        if key not in df.columns:
            continue
        high_vals = high_eff[key].dropna()
        if len(high_vals) < 3:
            continue
        benchmark_lookup[key] = {
            "label": info["label"],
            "direction": info["direction"],
            "unit": info["unit"],
            "hint": info["hint"],
            "rec_low": round(float(high_vals.quantile(0.25)), 2),
            "rec_high": round(float(high_vals.quantile(0.75)), 2),
            "rec_mean": round(float(high_vals.mean()), 2),
        }

    # Precompute percentile lookup for all factors
    all_percentiles = {}
    for key in benchmark_lookup:
        if key not in df.columns:
            continue
        all_vals = df[key].dropna().sort_values()
        all_percentiles[key] = all_vals

    # Get route-level averages
    # Need to join with ship_visits to get route per observation
    route_map = {}
    sv_rows = db.execute(text("SELECT ship_visit_id, route FROM ship_visits WHERE route IS NOT NULL")).fetchall()
    for r in sv_rows:
        route_map[r[0]] = r[1]

    df_with_route = df.copy()
    df_with_route["route"] = df_with_route["ship_visit_id"].map(route_map)
    df_with_route = df_with_route[df_with_route["route"].notna()]

    if df_with_route.empty:
        return error(1, "无航线数据")

    # If specific routes requested, filter
    if route_list_param:
        df_with_route = df_with_route[df_with_route["route"].isin(route_list_param)]

    # Group by route and compute averages
    route_diagnoses = []
    for route, group in df_with_route.groupby("route"):
        n_obs = len(group)
        route_eff_mean = round(float(group["efficiency"].mean()), 2)
        route_eff_median = round(float(group["efficiency"].median()), 2)

        factors = []
        for key, bm in benchmark_lookup.items():
            if key not in group.columns:
                continue
            val = float(group[key].mean())
            rec_low = bm["rec_low"]
            rec_high = bm["rec_high"]
            direction = bm["direction"]

            # Compute percentile of current value in all data
            pct = 50
            if key in all_percentiles and len(all_percentiles[key]) > 0:
                ranked = (all_percentiles[key] <= val).sum()
                pct = round(float(ranked / len(all_percentiles[key]) * 100), 0)

            # Determine status
            if direction == "positive":
                # Higher is better
                if val < rec_low:
                    status = "偏低"
                    suggestion = f"建议提高至{rec_low}~{rec_high}{bm['unit']}"
                elif val > rec_high:
                    status = "充足"
                    suggestion = "—"
                else:
                    status = "正常"
                    suggestion = "—"
            elif direction == "negative":
                # Lower is better
                if val > rec_high:
                    status = "偏高"
                    suggestion = f"建议降低至{rec_low}~{rec_high}{bm['unit']}"
                elif val < rec_low:
                    status = "良好"
                    suggestion = "—"
                else:
                    status = "正常"
                    suggestion = "—"
            else:  # optimal
                # Within range is best
                if val < rec_low:
                    status = "偏低"
                    suggestion = f"建议增加至{rec_low}~{rec_high}{bm['unit']}"
                elif val > rec_high:
                    status = "偏多"
                    suggestion = f"建议减少至{rec_low}~{rec_high}{bm['unit']}"
                else:
                    status = "正常"
                    suggestion = "—"

            factors.append({
                "factor": key,
                "label": bm["label"],
                "direction": direction,
                "unit": bm["unit"],
                "current": round(val, 2),
                "rec_low": rec_low,
                "rec_high": rec_high,
                "rec_mean": bm["rec_mean"],
                "percentile": int(pct),
                "status": status,
                "suggestion": suggestion,
            })

        route_diagnoses.append({
            "route": route,
            "n_observations": n_obs,
            "efficiency_mean": route_eff_mean,
            "efficiency_median": route_eff_median,
            "factors": factors,
        })

    # Sort by efficiency (ascending so low-efficiency routes appear first = need attention)
    route_diagnoses.sort(key=lambda x: x["efficiency_mean"])

    return success({
        "efficiency_threshold": round(float(eff_q75), 2),
        "n_routes": len(route_diagnoses),
        "routes": route_diagnoses,
    })


@router.get("/route-list")
def route_list(db: Session = Depends(get_db)):
    """Return list of distinct routes with ship count for filtering."""
    rows = db.execute(text(
        "SELECT route, COUNT(*) as cnt FROM ship_visits "
        "WHERE route IS NOT NULL GROUP BY route ORDER BY cnt DESC"
    )).fetchall()
    routes = [{"route": r[0], "ship_count": r[1]} for r in rows]
    return success(routes)


@router.get("/efficiency-factors")
def efficiency_factors(
    exclude_factors: str = "",
    ship_visit_ids: str = "",
    routes: str = "",
    db: Session = Depends(get_db),
):
    """Return correlation analysis and feature importance for crane efficiency."""
    from scipy import stats as sp_stats
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.preprocessing import StandardScaler

    # Convert routes to ship_visit_ids if provided
    svids = [s.strip() for s in ship_visit_ids.split(",") if s.strip()] if ship_visit_ids else None
    route_list_param = [r.strip() for r in routes.split(",") if r.strip()] if routes else None
    if route_list_param:
        placeholders = ",".join(f":r{i}" for i in range(len(route_list_param)))
        params = {f"r{i}": v for i, v in enumerate(route_list_param)}
        rows = db.execute(text(
            f"SELECT DISTINCT ship_visit_id FROM ship_visits WHERE route IN ({placeholders})"
        ), params).fetchall()
        route_svids = [r[0] for r in rows]
        if svids:
            svids = [v for v in svids if v in route_svids]  # intersection
        else:
            svids = route_svids
    df = _build_efficiency_df(db, ship_visit_ids=svids)
    if df.empty:
        return error(1, "No data available for analysis")

    # Define X variable names and labels
    x_vars = {
        "ql_count": "QL数量",
        "jc_count": "JC数量",
        "jq_count": "JQ数量",
        "ql_avg_workload": "QL平均作业量",
        "jc_avg_workload": "JC平均作业量",
        "jq_avg_workload": "JQ平均作业量",
        "yard_block_count": "堆场区块数",
        "yard_hhi": "堆场集中度",
        "avg_boxes_per_block": "区块均箱量",
        "truck_count": "拖车数",
        "trucks_per_box": "每箱分配拖车数",
        "si_ratio": "装船比",
        "operation_purity": "作业纯度",
        "size_40_ratio": "40尺占比",
        "work_hours": "作业时长",
    }
    x_cols = list(x_vars.keys())
    y_col = "efficiency"

    # Apply exclude_factors filter
    excluded = set(e.strip() for e in exclude_factors.split(",") if e.strip()) if exclude_factors else set()
    if excluded:
        invalid = excluded - set(x_cols)
        if invalid:
            return error(1, f"Invalid factor(s) to exclude: {','.join(invalid)}")
        x_cols = [c for c in x_cols if c not in excluded]
        x_vars_filtered = {k: v for k, v in x_vars.items() if k not in excluded}
    else:
        x_vars_filtered = x_vars

    # Drop rows with NaN in analysis columns
    analysis_df = df[x_cols + [y_col]].dropna()
    n_valid = len(analysis_df)
    if n_valid < 10:
        return error(1, f"Not enough data for analysis (n={n_valid}, need >=10). Try selecting more ships.")

    # Pearson correlation + p-values
    pearson_results = []
    for col in x_cols:
        r, p = sp_stats.pearsonr(analysis_df[col], analysis_df[y_col])
        pearson_results.append({
            "factor": col,
            "label": x_vars_filtered[col],
            "pearson_r": round(float(r), 4),
            "pearson_p": round(float(p), 6),
            "significant_005": bool(p < 0.05),
            "significant_001": bool(p < 0.01),
        })

    # Spearman correlation + p-values
    spearman_results = []
    for col in x_cols:
        r, p = sp_stats.spearmanr(analysis_df[col], analysis_df[y_col])
        spearman_results.append({
            "factor": col,
            "label": x_vars_filtered[col],
            "spearman_r": round(float(r), 4),
            "spearman_p": round(float(p), 6),
            "significant_005": bool(p < 0.05),
            "significant_001": bool(p < 0.01),
        })

    # Random Forest feature importance
    X = analysis_df[x_cols].values
    y = analysis_df[y_col].values
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)
    rf = RandomForestRegressor(n_estimators=200, max_depth=8, random_state=42, n_jobs=1)
    rf.fit(X_scaled, y)
    rf_importances = rf.feature_importances_
    rf_results = []
    for i, col in enumerate(x_cols):
        rf_results.append({
            "factor": col,
            "label": x_vars_filtered[col],
            "rf_importance": round(float(rf_importances[i]), 4),
        })
    rf_results.sort(key=lambda x: x["rf_importance"], reverse=True)

    # Combined ranking
    pearson_sorted = sorted(pearson_results, key=lambda x: abs(x["pearson_r"]), reverse=True)
    spearman_sorted = sorted(spearman_results, key=lambda x: abs(x["spearman_r"]), reverse=True)

    return success({
        "n_observations": n_valid,
        "efficiency_stats": {
            "mean": round(float(analysis_df[y_col].mean()), 2),
            "median": round(float(analysis_df[y_col].median()), 2),
            "std": round(float(analysis_df[y_col].std()), 2),
            "min": round(float(analysis_df[y_col].min()), 2),
            "max": round(float(analysis_df[y_col].max()), 2),
        },
        "pearson": pearson_sorted,
        "spearman": spearman_sorted,
        "rf_importance": rf_results,
        "factors": x_vars_filtered,
    })


@router.get("/scatter/{factor}")
def scatter_factor(factor: str, ship_visit_ids: str = "", routes: str = "", db: Session = Depends(get_db)):
    """Return scatter data + OLS regression line for one factor vs efficiency."""
    from scipy import stats as sp_stats

    svids = [s.strip() for s in ship_visit_ids.split(",") if s.strip()] if ship_visit_ids else None
    route_list_param = [r.strip() for r in routes.split(",") if r.strip()] if routes else None
    if route_list_param:
        placeholders = ",".join(f":r{i}" for i in range(len(route_list_param)))
        params = {f"r{i}": v for i, v in enumerate(route_list_param)}
        rows = db.execute(text(
            f"SELECT DISTINCT ship_visit_id FROM ship_visits WHERE route IN ({placeholders})"
        ), params).fetchall()
        route_svids = [r[0] for r in rows]
        if svids:
            svids = [v for v in svids if v in route_svids]
        else:
            svids = route_svids
    df = _build_efficiency_df(db, ship_visit_ids=svids)
    if df.empty or factor not in df.columns:
        return error(1, f"Invalid factor: {factor}")

    analysis_df = df[[factor, "efficiency", "ship_visit_id", "quay_crane"]].dropna()
    if len(analysis_df) < 3:
        return error(1, "Not enough data points")

    # pandas 3.0 兼容：当 factor 与已有列重名时 df[factor] 返回 DataFrame 而非 Series，
    # 导致 float(x_vals[i]) 抛 "only 0-dimensional arrays can be converted"。
    # 统一取第一列并用 tolist() 拿纯 Python float 列表，彻底规避。
    def _as_series(frame, col):
        v = frame[col]
        return v.iloc[:, 0] if hasattr(v, "iloc") and hasattr(v, "columns") else v

    x_vals = _as_series(analysis_df, factor).astype(float).tolist()
    y_vals = _as_series(analysis_df, "efficiency").astype(float).tolist()

    # OLS regression
    slope, intercept, r_value, p_value, std_err = sp_stats.linregress(x_vals, y_vals)

    # Scatter points
    svid_series = _as_series(analysis_df, "ship_visit_id")
    crane_series = _as_series(analysis_df, "quay_crane")
    points = []
    for i in range(len(x_vals)):
        points.append({
            "x": round(float(x_vals[i]), 4),
            "y": round(float(y_vals[i]), 4),
            "ship_visit_id": str(svid_series.iloc[i]),
            "quay_crane": str(crane_series.iloc[i]),
        })

    # Regression line: 2 endpoints
    x_min = float(min(x_vals))
    x_max = float(max(x_vals))
    line = [
        {"x": round(x_min, 4), "y": round(float(slope * x_min + intercept), 4)},
        {"x": round(x_max, 4), "y": round(float(slope * x_max + intercept), 4)},
    ]

    return success({
        "factor": factor,
        "n_points": len(points),
        "points": points,
        "regression": {
            "slope": round(float(slope), 4),
            "intercept": round(float(intercept), 4),
            "r_squared": round(float(r_value ** 2), 4),
            "p_value": round(float(p_value), 6),
            "line": line,
        },
    })


@router.get("/boxplot/{factor}")
def boxplot_factor(factor: str, ship_visit_ids: str = "", routes: str = "", db: Session = Depends(get_db)):
    """Return boxplot data for efficiency grouped by factor quantiles."""
    svids = [s.strip() for s in ship_visit_ids.split(",") if s.strip()] if ship_visit_ids else None
    route_list_param = [r.strip() for r in routes.split(",") if r.strip()] if routes else None
    if route_list_param:
        placeholders = ",".join(f":r{i}" for i in range(len(route_list_param)))
        params = {f"r{i}": v for i, v in enumerate(route_list_param)}
        rows = db.execute(text(
            f"SELECT DISTINCT ship_visit_id FROM ship_visits WHERE route IN ({placeholders})"
        ), params).fetchall()
        route_svids = [r[0] for r in rows]
        if svids:
            svids = [v for v in svids if v in route_svids]
        else:
            svids = route_svids
    df = _build_efficiency_df(db, ship_visit_ids=svids)
    if df.empty or factor not in df.columns:
        return error(1, f"Invalid factor: {factor}")

    analysis_df = df[[factor, "efficiency"]].dropna()
    if len(analysis_df) < 10:
        return error(1, "Not enough data points")

    # Split into quartile groups
    analysis_df = analysis_df.copy()
    # Use qcut with duplicates='drop', then re-label dynamically
    # because some factors (e.g., jc_count, jq_count) have highly skewed distributions
    # where too many duplicate values prevent 4-bin split
    try:
        binned = pd.qcut(analysis_df[factor], q=4, duplicates='drop')
    except ValueError:
        return error(1, f"Factor '{factor}' has insufficient variance for quartile grouping")
    n_bins = binned.nunique()
    if n_bins < 2:
        return error(1, f"Factor '{factor}' has insufficient variance for quartile grouping (only 1 group)")
    group_labels = [f"Q{i+1}" for i in range(n_bins)]
    analysis_df["group"] = pd.qcut(analysis_df[factor], q=4, labels=group_labels, duplicates='drop')

    groups = []
    for g_name in group_labels:
        subset = analysis_df[analysis_df["group"] == g_name]["efficiency"]
        if len(subset) == 0:
            continue
        q1 = float(subset.quantile(0.25))
        q2 = float(subset.quantile(0.50))
        q3 = float(subset.quantile(0.75))
        iqr = q3 - q1
        whisker_low = float(max(subset.min(), q1 - 1.5 * iqr))
        whisker_high = float(min(subset.max(), q3 + 1.5 * iqr))
        outliers = [float(v) for v in subset if v < whisker_low or v > whisker_high]
        # Group range label
        range_min = round(float(analysis_df[analysis_df["group"] == g_name][factor].min()), 4)
        range_max = round(float(analysis_df[analysis_df["group"] == g_name][factor].max()), 4)
        groups.append({
            "group": g_name,
            "range": f"{range_min}~{range_max}",
            "n": int(len(subset)),
            "min": round(float(subset.min()), 2),
            "max": round(float(subset.max()), 2),
            "q1": round(q1, 2),
            "median": round(q2, 2),
            "q3": round(q3, 2),
            "whisker_low": round(whisker_low, 2),
            "whisker_high": round(whisker_high, 2),
            "outliers": outliers[:50],  # cap for safety
            "mean": round(float(subset.mean()), 2),
        })

    return success({
        "factor": factor,
        "n_total": int(len(analysis_df)),
        "groups": groups,
    })
