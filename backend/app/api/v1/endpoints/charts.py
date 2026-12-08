"""Charts endpoints — aggregate data for dashboard visualizations."""
import logging
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, case, extract, cast, String
from sqlalchemy.sql import label

from app.core.database import get_db
from app.core.response import success
from app.core.helpers import get_latest_import as _latest_import
from app.models.models import DataImport, ShipVisit, Container

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/trend")
async def workload_trend(db: Session = Depends(get_db)):
    """Daily workload trend with ship count and efficiency."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    rows = (
        db.query(
            func.date(ShipVisit.berth_time).label("berth_date"),
            func.sum(ShipVisit.total_workload).label("workload"),
            func.count(ShipVisit.id).label("ship_count"),
            func.avg(ShipVisit.gross_efficiency).label("gross_eff"),
            func.avg(ShipVisit.net_efficiency).label("net_eff"),
        )
        .filter(ShipVisit.import_id == latest.id, ShipVisit.berth_time.isnot(None))
        .group_by(func.date(ShipVisit.berth_time))
        .order_by(func.date(ShipVisit.berth_time))
        .all()
    )
    return success([
        {
            "berth_date": str(r.berth_date),
            "workload": int(r.workload or 0),
            "ship_count": r.ship_count,
            "gross_eff": round(float(r.gross_eff or 0), 2),
            "net_eff": round(float(r.net_eff or 0), 2),
        }
        for r in rows
    ])


@router.get("/route-distribution")
async def route_distribution(db: Session = Depends(get_db)):
    """Workload distribution by route."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    total_wl = (
        db.query(func.sum(ShipVisit.total_workload))
        .filter(ShipVisit.import_id == latest.id)
        .scalar() or 0
    )

    rows = (
        db.query(
            ShipVisit.route.label("route"),
            func.sum(ShipVisit.total_workload).label("workload"),
            func.count(ShipVisit.id).label("ship_count"),
        )
        .filter(ShipVisit.import_id == latest.id, ShipVisit.route.isnot(None))
        .group_by(ShipVisit.route)
        .order_by(func.sum(ShipVisit.total_workload).desc())
        .all()
    )
    return success([
        {
            "route": r.route,
            "workload": int(r.workload or 0),
            "ship_count": r.ship_count,
            "percentage": round(float(r.workload or 0) / total_wl * 100, 1) if total_wl else 0,
        }
        for r in rows
    ])


@router.get("/trade-distribution")
async def trade_distribution(db: Session = Depends(get_db)):
    """Container count by trade type."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    # 按贸易类型统计集装箱数量（按箱号去重）
    rows = (
        db.query(
            ShipVisit.trade_type.label("type"),
            func.count(func.distinct(Container.container_no)).label("count"),
        )
        .join(ShipVisit, Container.ship_visit_id == ShipVisit.ship_visit_id)
        .filter(
            Container.import_id == latest.id,
            ShipVisit.import_id == latest.id,
            ShipVisit.trade_type.isnot(None)
        )
        .group_by(ShipVisit.trade_type)
        .order_by(func.count(func.distinct(Container.container_no)).desc())
        .all()
    )
    
    # 计算总数用于百分比
    total = sum(r.count for r in rows) or 1
    
    type_map = {"NEI": "内贸", "WAI": "外贸", "NWT": "内外贸同船"}
    return success([
        {
            "type": r.type,
            "label": type_map.get(r.type, r.type),
            "count": r.count,
            "percentage": round(r.count / total * 100, 1),
        }
        for r in rows
    ])


@router.get("/container-type")
async def container_type(db: Session = Depends(get_db)):
    """Container count by type code (GP, HC, etc.)."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    rows = (
        db.query(
            Container.unit_type_code.label("type"),
            func.count(Container.id).label("count"),
        )
        .filter(Container.import_id == latest.id, Container.unit_type_code.isnot(None))
        .group_by(Container.unit_type_code)
        .order_by(func.count(Container.id).desc())
        .all()
    )
    return success([{"type": r.type, "count": r.count} for r in rows])


@router.get("/container-size")
async def container_size(db: Session = Depends(get_db)):
    """Container count by size (20ft vs 40ft)."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    total = (
        db.query(func.count(Container.id))
        .filter(Container.import_id == latest.id)
        .scalar() or 1
    )

    rows = (
        db.query(
            Container.unit_size_code.label("size"),
            func.count(Container.id).label("count"),
        )
        .filter(Container.import_id == latest.id, Container.unit_size_code.isnot(None))
        .group_by(Container.unit_size_code)
        .order_by(Container.unit_size_code)
        .all()
    )
    return success([
        {"size": r.size, "count": r.count, "percentage": round(r.count / total * 100, 1)}
        for r in rows
    ])


@router.get("/load-discharge")
async def load_discharge(db: Session = Depends(get_db)):
    """Load vs discharge daily breakdown."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    # Load: SI containers, Discharge: SO containers
    rows = (
        db.query(
            func.date(ShipVisit.berth_time).label("berth_date"),
            func.sum(case((Container.load_discharge_status == "SI", Container.total_workload), else_=0)).label("load"),
            func.sum(case((Container.load_discharge_status == "SO", Container.total_workload), else_=0)).label("discharge"),
        )
        .join(ShipVisit, Container.ship_visit_id == ShipVisit.ship_visit_id)
        .filter(Container.import_id == latest.id, ShipVisit.berth_time.isnot(None))
        .group_by(func.date(ShipVisit.berth_time))
        .order_by(func.date(ShipVisit.berth_time))
        .all()
    )
    return success([
        {"berth_date": str(r.berth_date), "load": int(r.load or 0), "discharge": int(r.discharge or 0)}
        for r in rows
    ])


@router.get("/load-discharge-status")
async def load_discharge_status(db: Session = Depends(get_db)):
    """Overall load vs discharge container count."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    rows = (
        db.query(
            Container.load_discharge_status.label("status"),
            func.count(Container.id).label("count"),
        )
        .filter(Container.import_id == latest.id, Container.load_discharge_status.isnot(None))
        .group_by(Container.load_discharge_status)
        .all()
    )
    status_map = {"SI": "装船", "SO": "卸船"}
    return success([
        {"status": r.status, "label": status_map.get(r.status, r.status), "count": r.count}
        for r in rows
    ])


@router.get("/crane-distribution")
async def crane_distribution(db: Session = Depends(get_db)):
    """Container count by quay crane."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    rows = (
        db.query(
            Container.quay_crane.label("crane"),
            func.count(Container.id).label("count"),
        )
        .filter(Container.import_id == latest.id, Container.quay_crane.isnot(None))
        .group_by(Container.quay_crane)
        .order_by(Container.quay_crane)
        .all()
    )
    return success([{"crane": r.crane, "count": r.count} for r in rows])


@router.get("/ship-rankings")
async def ship_rankings(
    metric: str = Query("net_efficiency", description="workload|gross_efficiency|net_efficiency|berth_duration"),
    db: Session = Depends(get_db),
):
    """Top 5 and bottom 5 ships by net_efficiency (default), including TEU."""
    latest = _latest_import(db)
    if not latest:
        return success({"top5": [], "bottom5": []})

    # Default to net_efficiency for rankings
    orm_col = {
        "workload": ShipVisit.total_workload,
        "gross_efficiency": ShipVisit.gross_efficiency,
        "net_efficiency": ShipVisit.net_efficiency,
        "berth_duration": ShipVisit.berth_duration,
    }.get(metric, ShipVisit.net_efficiency)

    # Single query: get all ships with valid metric, then slice in Python
    all_ships = (
        db.query(ShipVisit)
        .filter(ShipVisit.import_id == latest.id, orm_col.isnot(None))
        .all()
    )
    
    # Sort by metric and slice
    sorted_ships = sorted(all_ships, key=lambda s: getattr(s, orm_col.key) or 0, reverse=True)
    top5_ships = sorted_ships[:5]
    bottom5_ships = sorted_ships[-5:][::-1]  # Reverse to ascending order

    # Get TEU for each ship (single query)
    ship_ids = [s.ship_visit_id for s in (top5_ships + bottom5_ships)]
    teu_data = (
        db.query(
            Container.ship_visit_id,
            func.sum(case((Container.unit_size_code == 20, 1), (Container.unit_size_code == 40, 2), else_=0)).label("teu")
        )
        .filter(Container.import_id == latest.id, Container.ship_visit_id.in_(ship_ids))
        .group_by(Container.ship_visit_id)
        .all()
    )
    teu_map = {s.ship_visit_id: int(s.teu or 0) for s in teu_data}

    def ship_dict(s):
        return {
            "ship_visit_id": s.ship_visit_id,
            "ship_name": s.ship_name,
            "route": s.route,
            "net_efficiency": float(s.net_efficiency or 0),
            "teu": teu_map.get(s.ship_visit_id, 0),
        }

    return success({"top5": [ship_dict(s) for s in top5_ships], "bottom5": [ship_dict(s) for s in bottom5_ships]})


@router.get("/efficiency-scatter")
async def efficiency_scatter(
    x_axis: str = Query("workload", description="workload|berth_duration|work_duration"),
    db: Session = Depends(get_db),
):
    """Scatter plot data: x_axis vs net_efficiency for each ship."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    col_map = {
        "workload": ShipVisit.total_workload,
        "berth_duration": ShipVisit.berth_duration,
        "work_duration": ShipVisit.work_duration,
    }
    col = col_map.get(x_axis, ShipVisit.total_workload)

    rows = (
        db.query(
            ShipVisit.ship_name,
            ShipVisit.route,
            col.label("x_value"),
            ShipVisit.net_efficiency,
        )
        .filter(ShipVisit.import_id == latest.id, col.isnot(None), ShipVisit.net_efficiency.isnot(None))
        .all()
    )
    return success([
        {
            "ship_name": r.ship_name,
            "route": r.route,
            "x_value": float(r.x_value),
            "net_efficiency": float(r.net_efficiency),
        }
        for r in rows
    ])


@router.get("/correlation-heatmap")
async def correlation_heatmap(db: Session = Depends(get_db)):
    """Correlation matrix data between numeric ship metrics."""
    latest = _latest_import(db)
    if not latest:
        return success({"columns": [], "matrix": []})

    columns = ["total_workload", "berth_duration", "work_duration", "gross_efficiency", "net_efficiency"]
    col_objs = [
        ShipVisit.total_workload,
        ShipVisit.berth_duration,
        ShipVisit.work_duration,
        ShipVisit.gross_efficiency,
        ShipVisit.net_efficiency,
    ]

    rows = (
        db.query(*col_objs)
        .filter(ShipVisit.import_id == latest.id)
        .all()
    )

    import math
    n = len(rows)
    if n < 3:
        return success({"columns": columns, "matrix": [[0]*len(columns) for _ in columns]})

    data = {}
    for i, c in enumerate(columns):
        vals = [float(getattr(r, c) or 0) for r in rows]
        data[c] = vals

    # Compute Pearson correlation
    def pearson(x, y):
        mx, my = sum(x)/n, sum(y)/n
        sx = math.sqrt(sum((xi-mx)**2 for xi in x))
        sy = math.sqrt(sum((yi-my)**2 for yi in y))
        if sx == 0 or sy == 0:
            return 0
        return sum((x[i]-mx)*(y[i]-my) for i in range(n)) / (sx * sy)

    matrix = []
    for i, c1 in enumerate(columns):
        row = []
        for j, c2 in enumerate(columns):
            row.append(round(pearson(data[c1], data[c2]), 3))
        matrix.append(row)

    return success({"columns": columns, "matrix": matrix})


@router.get("/crane-route-efficiency")
async def crane_route_efficiency(db: Session = Depends(get_db)):
    """Average net efficiency by route, with low-eff threshold (route avg / 3)."""
    latest = _latest_import(db)
    if not latest:
        return success([])

    rows = (
        db.query(
            ShipVisit.route.label("route"),
            func.avg(ShipVisit.net_efficiency).label("avg_net_eff"),
        )
        .filter(ShipVisit.import_id == latest.id, ShipVisit.net_efficiency.isnot(None), ShipVisit.route.isnot(None))
        .group_by(ShipVisit.route)
        .order_by(func.avg(ShipVisit.net_efficiency).desc())
        .all()
    )
    return success([
        {
            "route": r.route,
            "avg_net_eff": round(float(r.avg_net_eff or 0), 2),
            "threshold": round(float(r.avg_net_eff or 0) / 3, 2),
        }
        for r in rows
    ])
