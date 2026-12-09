"""IGV Dashboard API Router

将 IGV Dashboard 的 API 端点挂载到 Port Dashboard 的 FastAPI 应用中。
所有路由前缀为 /igv/api/
"""
import os
import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import APIRouter, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.igv.calculator import (
    calc_m1_overview, calc_m1_qc_volume, calc_m1_qc_efficiency, calc_m1_ship_dist,
    calc_m1_qc_volume_by_truck, calc_m1_qc_efficiency_by_truck,
    calc_ships, calc_m2_overview, calc_qc_stats,
    calc_m3_module_a, calc_m3_module_b, calc_m3_box_chart, calc_m3_overview,
    calc_m4_driver_comparison, calc_m4_unmanned_trend_chart, calc_m4_unmanned_trend_table, calc_m4_overview,
    calc_daily, calc_m5_summary, calc_m5_overview,
    calc_m2_route_overview, calc_m2_route_volume_chart,
    calc_m2_route_efficiency_chart, calc_m2_route_share_chart, calc_m2_route_details,
)
from app.igv.data_loader import load_excel, load_excel_by_path
from app.version import __version__

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/igv/api", tags=["IGV Dashboard"])

# ── 全局 DataFrame（模块级，IGV 数据状态唯一持有者）──────────────
_igv_df = None

def _set_igv_df(df):
    global _igv_df
    _igv_df = df

def _get_igv_df():
    return _igv_df

# ── 配置管理（简化版）─────────────────────────────────────────────
IGV_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")

def _get_igv_config() -> dict:
    if os.path.exists(IGV_CONFIG_PATH):
        try:
            with open(IGV_CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "last_data_path": "",
        "auto_load": False,
        "log_level": "INFO",
        "max_file_size_mb": 50,
    }

def _save_igv_config(cfg: dict):
    try:
        with open(IGV_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"[IGV] 配置保存失败: {e}")


def cleanup_uploads(keep: int = 10) -> None:
    """uploads 目录只保留最近 keep 个 IGV 上传文件，防止无限累积。
    仅删除 igv_* 前缀文件（本模块写入的命名），失败不影响启动。"""
    try:
        from pathlib import Path
        from app.core.paths import get_uploads_dir
        d = Path(str(get_uploads_dir()))
        files = sorted(d.glob("igv_*"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[keep:]:
            try:
                p.unlink()
                logger.info(f"[IGV] 清理旧上传文件: {p.name}")
            except OSError:
                pass
    except Exception as e:
        logger.warning(f"[IGV] uploads 清理失败（忽略）: {e}")


def try_auto_load() -> bool:
    """Startup hook: load last IGV data source when auto_load is enabled.

    Returns True if a dataset was loaded. Never raises — startup must not
    fail because of IGV data loading.
    """
    try:
        cfg = _get_igv_config()
        if not cfg.get("auto_load"):
            return False
        path = cfg.get("last_data_path") or ""
        if not path:
            return False
        if not os.path.isabs(path) or not os.path.exists(path):
            # Uploaded files are stored in the uploads dir; also try joining
            # a bare filename with it for configs written by older versions
            from app.core.paths import get_uploads_dir
            candidate = os.path.join(str(get_uploads_dir()), os.path.basename(path))
            if os.path.exists(candidate):
                path = candidate
            else:
                logger.warning(f"[IGV] auto_load 数据文件不存在，跳过: {path}")
                return False
        df = load_excel_by_path(path)
        _set_igv_df(df)
        logger.info(f"[IGV] auto_load 数据加载成功: {path} | {len(df)} 行")
        return True
    except Exception as e:
        logger.warning(f"[IGV] auto_load 加载失败（不影响启动）: {e}")
        return False

@router.get("/bootstrap")
def igv_bootstrap():
    """聚合端点：一次请求返回前端全部模块数据（替代 24 个并发请求）。
    单模块计算失败不影响其他模块（该模块置 None，前端按守卫跳过渲染）。"""
    df = _get_igv_df()
    if df is None:
        return {"loaded": False, "data": {}}

    def _guard(fn, *args):
        try:
            return fn(*args)
        except Exception as e:
            logger.error(f"[IGV] bootstrap 计算 {fn.__name__} 失败: {e}")
            return None

    data = {
        "m1":            _guard(calc_m1_overview, df),
        "qcVol":         _guard(calc_m1_qc_volume, df),
        "qcEff":         _guard(calc_m1_qc_efficiency, df),
        "shipDist":      _guard(calc_m1_ship_dist, df),
        "qcVolByTruck":  _guard(calc_m1_qc_volume_by_truck, df),
        "qcEffByTruck":  _guard(calc_m1_qc_efficiency_by_truck, df),
        "m2Overview":    _guard(calc_m2_overview, df),
        "ships":         _guard(calc_ships, df),
        "qcStats":       _guard(calc_qc_stats, df),
        "m3a":           _guard(calc_m3_module_a, df),
        "m3b":           _guard(calc_m3_module_b, df),
        "m3Ch":          _guard(calc_m3_box_chart, df),
        "m3Overview":    _guard(calc_m3_overview, df),
        "m4Driver":      _guard(calc_m4_driver_comparison, df),
        "m4Trend":       _guard(calc_m4_unmanned_trend_chart, df),
        "m4Overview":    _guard(calc_m4_overview, df),
        "m5Summary":     _guard(calc_m5_summary, df),
        "m5Overview":    _guard(calc_m5_overview, df),
        "daily":         _guard(calc_daily, df),
        "m2RouteOverview": _guard(calc_m2_route_overview, df),
        "m2RouteVol":    _guard(calc_m2_route_volume_chart, df),
        "m2RouteEff":    _guard(calc_m2_route_efficiency_chart, df),
        "m2RouteShare":  _guard(calc_m2_route_share_chart, df),
        "m2RouteDetails": _guard(calc_m2_route_details, df),
    }
    return {"loaded": True, "record_count": len(df), "data": data}


# ════════════════════════════════════════════════════════════════════
#  系统端点
# ════════════════════════════════════════════════════════════════════
@router.get("/health")
def igv_health():
    """健康检查"""
    df = _get_igv_df()
    return {
        "status": "ok",
        "version": __version__,
        "data_loaded": df is not None and len(df) > 0,
        "record_count": len(df) if df is not None else 0,
    }

@router.get("/config")
def igv_get_config():
    """获取配置"""
    return _get_igv_config()

@router.post("/config")
def igv_update_config(cfg: dict):
    """更新配置（白名单）"""
    allowed = {"last_data_path", "auto_load", "log_level", "max_file_size_mb"}
    current = _get_igv_config()
    for k, v in cfg.items():
        if k in allowed:
            current[k] = v
    _save_igv_config(current)
    return current

# ════════════════════════════════════════════════════════════════════
#  数据加载端点
# ════════════════════════════════════════════════════════════════════
@router.post("/data/load")
async def igv_load_data(file: UploadFile = File(...)):
    """上传 Excel 文件加载数据（解析放线程池，避免阻塞事件循环拖垮主看板）"""
    try:
        content = await file.read()

        # 大小校验（max_file_size_mb 配置自此真正生效）
        cfg = _get_igv_config()
        max_mb = float(cfg.get("max_file_size_mb") or 50)
        if len(content) > max_mb * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"文件超过 {max_mb:g}MB 限制")

        # S2: 扩展名 + 内容魔数服务端校验，防伪装扩展名
        from app.utils import upload_guard
        try:
            ext = upload_guard.check_extension(file.filename or "")
            upload_guard.check_content(content, ext)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        from app.core.paths import get_uploads_dir
        from starlette.concurrency import run_in_threadpool

        timestamp = int(time.time() * 1000)
        safe_name = os.path.basename(file.filename or "igv_data.xls")
        saved_path = os.path.join(str(get_uploads_dir()), f"igv_{timestamp}_{safe_name}")
        with open(saved_path, "wb") as f:
            f.write(content)

        df = await run_in_threadpool(load_excel, content)
        _set_igv_df(df)

        # 保存配置（完整路径，供 auto_load 使用）
        cfg["last_data_path"] = saved_path
        _save_igv_config(cfg)

        logger.info(f"[IGV] 数据加载成功: {file.filename} | {len(df)} 行 | 已保存至 {saved_path}")
        # U1: IGV 数据加载完成 → 通知中心 + 可选微信推送（失败不影响主流程）
        try:
            from app.portal.events import emit as emit_event
            from app.portal.push import redact
            emit_event(
                "analysis_done",
                "IGV 数据加载完成",
                "文件 %s 已加载，共 %d 行，可在 IGV 看板查看。" % (file.filename, len(df)),
                dedup_key="igv_%s" % timestamp,
            )
        except Exception as e:
            logger.warning("[IGV][Event] 事件写入失败（忽略）: %s", redact(str(e)))
        return {
            "success": True,
            "filename": file.filename,
            "rows": len(df),
            "columns": len(df.columns),
        }
    except HTTPException:
        raise
    except Exception as e:
        # S2: 错误细节只记日志，返回通用文案避免泄露服务器路径/堆栈
        logger.error(f"[IGV] 数据加载失败: {e}")
        raise HTTPException(status_code=400, detail="数据解析失败，请检查文件格式是否正确")

class LoadPathRequest(BaseModel):
    path: str

@router.post("/data/load_path")
def igv_load_data_path(req: LoadPathRequest):
    """通过服务器路径加载数据"""
    try:
        df = load_excel_by_path(req.path)
        _set_igv_df(df)
        
        cfg = _get_igv_config()
        cfg["last_data_path"] = req.path
        _save_igv_config(cfg)
        
        logger.info(f"[IGV] 数据加载成功: {req.path} | {len(df)} 行")
        return {
            "status": "ok",
            "path": req.path,
            "rows": len(df),
            "columns": len(df.columns),
        }
    except Exception as e:
        logger.error(f"[IGV] 数据加载失败: {e}")
        raise HTTPException(status_code=400, detail=str(e))

# ════════════════════════════════════════════════════════════════════
#  M1 — 整体概览
# ════════════════════════════════════════════════════════════════════
@router.get("/data")
@router.get("/m1/overview")
def igv_m1_overview():
    """M1 总览 KPI"""
    df = _get_igv_df()
    if df is None:
        return {"total_volume": 0, "avg_efficiency": 0, "total_net_time": 0, "record_count": 0}
    return calc_m1_overview(df)

@router.get("/m1/qc-volume")
def igv_m1_qc_volume():
    """各桥作业量"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_m1_qc_volume(df)

@router.get("/m1/qc-efficiency")
def igv_m1_qc_efficiency():
    """各桥平均效率"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_m1_qc_efficiency(df)

@router.get("/m1/ship-dist")
def igv_m1_ship_dist():
    """船型分布"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_m1_ship_dist(df)

@router.get("/m1/qc-volume-by-truck")
def igv_m1_qc_volume_by_truck():
    """各桥有人/无人集卡作业量对比"""
    df = _get_igv_df()
    if df is None:
        return {"categories": [], "series": []}
    return calc_m1_qc_volume_by_truck(df)

@router.get("/m1/qc-efficiency-by-truck")
def igv_m1_qc_efficiency_by_truck():
    """各桥有人/无人集卡效率对比"""
    df = _get_igv_df()
    if df is None:
        return {"categories": [], "series": []}
    return calc_m1_qc_efficiency_by_truck(df)

# ════════════════════════════════════════════════════════════════════
#  M2 — 船舶作业
# ════════════════════════════════════════════════════════════════════
@router.get("/m2/overview")
def igv_m2_overview():
    """M2 KPI 概览"""
    df = _get_igv_df()
    if df is None:
        return {"kpis": []}
    return calc_m2_overview(df)

@router.get("/ships")
def igv_ships():
    """船舶明细"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_ships(df)

@router.get("/qc-stats")
def igv_qc_stats():
    """QC 统计"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_qc_stats(df)

# ════════════════════════════════════════════════════════════════════
#  M3 — 集卡分析
# ════════════════════════════════════════════════════════════════════
@router.get("/m3/overview")
def igv_m3_overview():
    """M3 KPI 概览"""
    df = _get_igv_df()
    if df is None:
        return {"kpis": []}
    return calc_m3_overview(df)

@router.get("/m3/module-a")
def igv_m3_module_a():
    """整体作业情况"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_m3_module_a(df)

@router.get("/m3/module-b")
def igv_m3_module_b():
    """装卸船情况"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_m3_module_b(df)

@router.get("/chart/m3-box")
def igv_chart_m3_box():
    """装卸船对比图"""
    df = _get_igv_df()
    if df is None:
        return {"categories": [], "series": []}
    return calc_m3_box_chart(df)

# ════════════════════════════════════════════════════════════════════
#  M4 — 桥时效率
# ════════════════════════════════════════════════════════════════════
@router.get("/m4/overview")
def igv_m4_overview():
    """M4 KPI 概览"""
    df = _get_igv_df()
    if df is None:
        return {"kpis": []}
    return calc_m4_overview(df)

@router.get("/m4/driver-comparison")
def igv_m4_driver_comparison():
    """有人/无人效率对比"""
    df = _get_igv_df()
    if df is None:
        return {"categories": [], "series": []}
    return calc_m4_driver_comparison(df)

@router.get("/m4/unmanned-trend")
def igv_m4_unmanned_trend():
    """无人作业趋势（图表）"""
    df = _get_igv_df()
    if df is None:
        return {"legend": {}, "xAxis": {}, "yAxis": [], "series": []}
    return calc_m4_unmanned_trend_chart(df)

@router.get("/m4/trend-table")
def igv_m4_trend_table():
    """无人作业趋势（表格）"""
    df = _get_igv_df()
    if df is None:
        return {"title": "无人作业趋势统计", "header": [], "rows": []}
    return calc_m4_unmanned_trend_table(df)

# ════════════════════════════════════════════════════════════════════
#  M5 — 日报汇总
# ════════════════════════════════════════════════════════════════════
@router.get("/m5/overview")
def igv_m5_overview():
    """M5 KPI 概览"""
    df = _get_igv_df()
    if df is None:
        return {"kpis": []}
    return calc_m5_overview(df)

@router.get("/daily")
def igv_daily():
    """日报汇总"""
    df = _get_igv_df()
    if df is None:
        return []
    return calc_daily(df)

@router.get("/m5/summary")
def igv_m5_summary():
    """无人集卡作业汇总"""
    df = _get_igv_df()
    if df is None:
        return {"total": {}, "big": {}, "small": {}}
    return calc_m5_summary(df)

# ════════════════════════════════════════════════════════════════════
#  M2-R 出口航线分析
# ════════════════════════════════════════════════════════════════════
@router.get("/m2/route-overview")
def igv_m2_route_overview():
    """M2-R KPI 概览"""
    df = _get_igv_df()
    if df is None:
        return {"kpis": []}
    return calc_m2_route_overview(df)

@router.get("/m2/route-volume-chart")
def igv_m2_route_volume_chart():
    """M2-R1 各航线作业量对比"""
    df = _get_igv_df()
    if df is None:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}
    return calc_m2_route_volume_chart(df)

@router.get("/m2/route-efficiency-chart")
def igv_m2_route_efficiency_chart():
    """M2-R2 各航线效率对比"""
    df = _get_igv_df()
    if df is None:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}
    return calc_m2_route_efficiency_chart(df)

@router.get("/m2/route-share-chart")
def igv_m2_route_share_chart():
    """M2-R3 各航线作业量占比"""
    df = _get_igv_df()
    if df is None:
        return {"legend": {}, "xAxis": {}, "yAxis": {}, "series": []}
    return calc_m2_route_share_chart(df)

@router.get("/m2/route-details")
def igv_m2_route_details():
    """M2-RT 航线明细"""
    df = _get_igv_df()
    if df is None:
        return {"header": [], "rows": []}
    return calc_m2_route_details(df)

