"""Dashboard endpoints — summary, ship list, container list."""
import logging
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, case

from app.core.database import get_db
from app.core.response import success, error, paged
from app.core.helpers import get_latest_import as _get_latest_import
from app.models.models import DataImport, ShipVisit, Container

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/summary")
async def get_summary(db: Session = Depends(get_db)):
    """Get key metric summary from the latest successful import."""
    latest = (
        db.query(DataImport)
        .filter(DataImport.status == "success")
        .order_by(DataImport.created_at.desc())
        .first()
    )
    if not latest:
        return success(None)

    ships = db.query(ShipVisit).filter(ShipVisit.import_id == latest.id)

    total_ships = ships.count()
    total_containers = db.query(Container).filter(Container.import_id == latest.id).count()

    avg_berth = ships.filter(ShipVisit.berth_duration.isnot(None)).with_entities(
        func.avg(ShipVisit.berth_duration)
    ).scalar()
    avg_gross = ships.filter(ShipVisit.gross_efficiency.isnot(None)).with_entities(
        func.avg(ShipVisit.gross_efficiency)
    ).scalar()
    avg_net = ships.filter(ShipVisit.net_efficiency.isnot(None)).with_entities(
        func.avg(ShipVisit.net_efficiency)
    ).scalar()
    total_workload = ships.with_entities(func.sum(ShipVisit.total_workload)).scalar()

    # Calculate total TEU: 20ft = 1 TEU, 40ft = 2 TEU
    teu_result = db.query(
        func.sum(
            case(
                (Container.unit_size_code == 20, 1),
                (Container.unit_size_code == 40, 2),
                else_=0
            )
        )
    ).filter(Container.import_id == latest.id).scalar()
    total_teu = int(teu_result or 0)

    return success({
        "total_ships": total_ships,
        "total_containers": total_containers,
        "total_workload": int(total_workload or 0),
        "total_teu": total_teu,
        "avg_berth_duration": round(float(avg_berth or 0), 2),
        "avg_gross_efficiency": round(float(avg_gross or 0), 2),
        "avg_net_efficiency": round(float(avg_net or 0), 2),
        "import_id": latest.id,
        "filename": latest.filename,
        "imported_at": latest.created_at.isoformat() if latest.created_at else None,
    })


@router.get("/ships")
async def list_ships(
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=10000),
    route: str = Query("", description="航线筛选"),
    trade_type: str = Query("", description="贸易类型筛选"),
    db: Session = Depends(get_db),
):
    """Get paginated ship visit list with filters."""
    from sqlalchemy import func, case
    
    latest = _get_latest_import(db)
    if not latest:
        return paged([], 0, 1, 20)

    query = db.query(ShipVisit).filter(ShipVisit.import_id == latest.id)

    if route:
        query = query.filter(ShipVisit.route == route)
    if trade_type:
        query = query.filter(ShipVisit.trade_type == trade_type)

    # Optimize: Use single query with window function for total count
    from sqlalchemy import over
    from sqlalchemy.orm import aliased
    
    # Get paginated records and total in one go using subquery
    subq = query.subquery()
    count_result = db.query(func.count(subq.c.id)).scalar()
    total = count_result or 0
    
    records = query.order_by(ShipVisit.id.desc()).offset(
        (page - 1) * pageSize
    ).limit(pageSize).all()
    
    # Optimize: Batch query route averages and container stats in parallel
    # Only query routes that appear in current page records
    page_routes = list(set(r.route for r in records if r.route))
    ship_ids = [r.ship_visit_id for r in records]
    
    route_avg_map = {}
    container_map = {}
    
    if page_routes:
        route_avg_query = db.query(
            ShipVisit.route,
            func.avg(ShipVisit.net_efficiency).label('avg_eff')
        ).filter(
            ShipVisit.import_id == latest.id,
            ShipVisit.net_efficiency.isnot(None),
            ShipVisit.route.in_(page_routes)
        ).group_by(ShipVisit.route).all()
        route_avg_map = {r.route: r.avg_eff for r in route_avg_query}
    
    if ship_ids:
        container_stats = db.query(
            Container.ship_visit_id,
            func.count(Container.id).label('total'),
            func.sum(case((Container.load_discharge_status == 'SI', 1), else_=0)).label('load_count'),
            func.sum(case((Container.load_discharge_status == 'SO', 1), else_=0)).label('discharge_count'),
            func.count(func.distinct(Container.quay_crane)).label('crane_count')
        ).filter(
            Container.import_id == latest.id,
            Container.ship_visit_id.in_(ship_ids)
        ).group_by(Container.ship_visit_id).all()
        container_map = {s.ship_visit_id: s for s in container_stats}

    return paged(
        [
            {
                "ship_visit_id": r.ship_visit_id,
                "ship_name": r.ship_name,
                "route": r.route,
                "trade_type": r.trade_type,
                "berth_time": r.berth_time.isoformat() if r.berth_time else None,
                "departure_time": r.departure_time.isoformat() if r.departure_time else None,
                "berth_duration": r.berth_duration,
                "work_duration": r.work_duration,
                "total_workload": r.total_workload,
                "gross_efficiency": r.gross_efficiency,
                "net_efficiency": r.net_efficiency,
                "load_count": getattr(container_map.get(r.ship_visit_id), 'load_count', 0) or 0,
                "discharge_count": getattr(container_map.get(r.ship_visit_id), 'discharge_count', 0) or 0,
                "crane_count": getattr(container_map.get(r.ship_visit_id), 'crane_count', 0) or 0,
                "is_low_eff": _is_low_efficiency(r, route_avg_map),
            }
            for r in records
        ],
        total,
        page,
        pageSize,
    )


def _is_low_efficiency(ship: ShipVisit, route_avg_map: dict) -> bool:
    """Check if ship efficiency is low (below 1/3 of route average)."""
    if ship.net_efficiency is None or ship.route not in route_avg_map:
        return False
    route_avg = route_avg_map.get(ship.route, 0)
    if route_avg <= 0:
        return False
    return ship.net_efficiency < (route_avg / 3)


@router.get("/containers")
async def list_containers(
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=100),
    ship_visit_id: str = Query("", description="航次筛选"),
    route: str = Query("", description="航线筛选"),
    quay_crane: str = Query("", description="岸桥号筛选"),
    db: Session = Depends(get_db),
):
    """Get paginated container list with filters."""
    latest = _get_latest_import(db)
    if not latest:
        return paged([], 0, 1, 20)

    query = db.query(Container).filter(Container.import_id == latest.id)

    if ship_visit_id:
        query = query.filter(Container.ship_visit_id == ship_visit_id)
    if route:
        # Need to join with ship_visit for route filter
        ship_ids = (
            db.query(ShipVisit.ship_visit_id)
            .filter(ShipVisit.import_id == latest.id, ShipVisit.route == route)
            .all()
        )
        route_ids = [s[0] for s in ship_ids]  # Fix: query result is tuple
        if route_ids:
            query = query.filter(Container.ship_visit_id.in_(route_ids))
    if quay_crane:
        query = query.filter(Container.quay_crane == quay_crane)

    total = query.count()
    records = query.offset((page - 1) * pageSize).limit(pageSize).all()

    return paged(
        [
            {
                "ship_visit_id": r.ship_visit_id,
                "container_no": r.container_no,
                "unit_iso_code": r.unit_iso_code,
                "unit_size_code": r.unit_size_code,
                "unit_type_code": r.unit_type_code,
                "equipment": r.equipment,
                "yard_position": r.yard_position,
                "quay_crane": r.quay_crane,
                "load_discharge_status": r.load_discharge_status,
                "truck_no": r.truck_no,
                "total_workload": r.total_workload,
            }
            for r in records
        ],
        total,
        page,
        pageSize,
    )


@router.get("/filters")
async def get_filter_options(db: Session = Depends(get_db)):
    """Get available filter values (routes, trade types, cranes)."""
    latest = _get_latest_import(db)
    if not latest:
        return success({"routes": [], "trade_types": [], "cranes": []})

    routes = (
        db.query(ShipVisit.route)
        .filter(ShipVisit.import_id == latest.id, ShipVisit.route.isnot(None))
        .distinct()
        .all()
    )
    trade_types = (
        db.query(ShipVisit.trade_type)
        .filter(ShipVisit.import_id == latest.id, ShipVisit.trade_type.isnot(None))
        .distinct()
        .all()
    )
    cranes = (
        db.query(Container.quay_crane)
        .filter(Container.import_id == latest.id, Container.quay_crane.isnot(None))
        .distinct()
        .all()
    )

    return success({
        "routes": [r[0] for r in routes],
        "trade_types": [t[0] for t in trade_types],
        "cranes": [c[0] for c in cranes],
    })
