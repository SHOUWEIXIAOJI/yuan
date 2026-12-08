"""Ship detail endpoints — single ship visit deep analysis."""
import logging
from datetime import datetime
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, case

from app.core.database import get_db
from app.core.response import success, error
from app.core.helpers import best_import_id as _best_import_id, parse_qc_detail as _parse_qc_detail
from app.models.models import DataImport, ShipVisit, Container

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/{ship_visit_id}")
async def ship_detail(ship_visit_id: str, db: Session = Depends(get_db)):
    """Get complete overview for a single ship visit."""
    import_id = _best_import_id(db, ship_visit_id)
    if not import_id:
        return success(None)

    ship = (
        db.query(ShipVisit)
        .filter(ShipVisit.import_id == import_id, ShipVisit.ship_visit_id == ship_visit_id)
        .first()
    )
    if not ship:
        return error(40401, "航次不存在")

    # Container aggregates
    containers_q = (
        db.query(Container)
        .filter(Container.import_id == import_id, Container.ship_visit_id == ship_visit_id)
    )

    si_count = containers_q.filter(Container.load_discharge_status == "SI").count()
    so_count = containers_q.filter(Container.load_discharge_status == "SO").count()

    # Calculate TEU: 20ft = 1 TEU, 40ft = 2 TEU
    teu_result = containers_q.with_entities(
        func.sum(case(
            (Container.unit_size_code == 20, 1),
            (Container.unit_size_code == 40, 2),
            else_=0
        )).label('teu')
    ).scalar()
    teu = int(teu_result or 0)

    # Unique equipment and yard positions
    equipment_rows = (
        containers_q.filter(Container.equipment.isnot(None))
        .group_by(Container.equipment).all()
    )
    # PRD: 堆场数量 = COUNT(DISTINCT LEFT(yard_position, 3))
    yard_rows = (
        containers_q.filter(Container.yard_position.isnot(None))
        .with_entities(func.substr(Container.yard_position, 1, 3).label('yard_no'))
        .group_by(func.substr(Container.yard_position, 1, 3)).all()
    )

    # Truck count (by truck_no, not operator)
    truck_rows = (
        containers_q.filter(Container.truck_no.isnot(None))
        .group_by(Container.truck_no).all()
    )

    return success({
        "ship_visit_id": ship.ship_visit_id,
        "ship_name": ship.ship_name,
        "route": ship.route,
        "trade_type": ship.trade_type,
        "berth_time": ship.berth_time.isoformat() if ship.berth_time else None,
        "departure_time": ship.departure_time.isoformat() if ship.departure_time else None,
        "berth_duration": ship.berth_duration,
        "work_duration": ship.work_duration,
        "total_workload": ship.total_workload,
        "teu": teu,
        "gross_efficiency": ship.gross_efficiency,
        "net_efficiency": ship.net_efficiency,
        "qc_detail": ship.qc_detail,
        "load_count": si_count,
        "discharge_count": so_count,
        "crane_count": len([c for c in (ship.qc_detail or "").split(",") if c.strip()]) if ship.qc_detail else 0,
        "equipment_count": len(equipment_rows),
        "yard_count": len(yard_rows),  # DISTINCT LEFT(yard_position, 3)
        "truck_count": len(truck_rows),  # DISTINCT truck_no
    })


@router.get("/{ship_visit_id}/cranes")
async def ship_cranes(ship_visit_id: str, db: Session = Depends(get_db)):
    """Crane-level analysis for a ship visit.

    Returns unified `cranes` array combining summary (containers table) and
    detail (qc_detail field). Each item includes:
      - Aggregated: container_count, workload, load_count, discharge_count
      - Time: start_time, end_time, work_hours (from qc_detail)
      - Efficiency: efficiency = container_count / work_hours (null if 0)
      - Resources: equipment_list, yard_list, truck_operator_list, truck_no_list
    """
    import_id = _best_import_id(db, ship_visit_id)
    if not import_id:
        return success([])

    ship = (
        db.query(ShipVisit)
        .filter(ShipVisit.import_id == import_id, ShipVisit.ship_visit_id == ship_visit_id)
        .first()
    )
    if not ship:
        return error(40401, "航次不存在")

    # --- Per-crane aggregated stats from containers ---
    rows = (
        db.query(
            Container.quay_crane.label("crane"),
            func.count(Container.id).label("container_count"),
            func.sum(Container.total_workload).label("workload"),
            func.sum(case((Container.load_discharge_status == "SI", 1), else_=0)).label("load_count"),
            func.sum(case((Container.load_discharge_status == "SO", 1), else_=0)).label("discharge_count"),
        )
        .filter(Container.import_id == import_id, Container.ship_visit_id == ship_visit_id)
        .group_by(Container.quay_crane)
        .order_by(Container.quay_crane)
        .all()
    )

    # Build summary map keyed by crane name
    summary_map: dict[str, dict] = {}
    for r in rows:
        summary_map[r.crane] = {
            "container_count": r.container_count,
            "workload": int(r.workload or 0),
            "load_count": int(r.load_count or 0),
            "discharge_count": int(r.discharge_count or 0),
        }

    # --- Parse qc_detail for time data ---
    detail_list = _parse_qc_detail(ship.qc_detail)
    detail_map: dict[str, dict] = {}
    for d in detail_list:
        detail_map[d["quay_crane"]] = d

    # --- Per-crane resource lists ---
    resource_rows = (
        db.query(
            Container.quay_crane,
            Container.equipment,
            func.substr(Container.yard_position, 1, 3).label("yard_zone"),
            Container.truck_operator,
            Container.truck_no,
        )
        .filter(
            Container.import_id == import_id,
            Container.ship_visit_id == ship_visit_id,
            Container.quay_crane.isnot(None),
        )
        .all()
    )
    resource_map: dict[str, dict[str, set]] = {}
    for r in resource_rows:
        crane = r.quay_crane
        if crane not in resource_map:
            resource_map[crane] = {
                "equipment": set(),
                "yard_zone": set(),
                "truck_operator": set(),
                "truck_no": set(),
            }
        if r.equipment:
            resource_map[crane]["equipment"].add(r.equipment)
        if r.yard_zone:
            resource_map[crane]["yard_zone"].add(r.yard_zone)
        if r.truck_operator:
            resource_map[crane]["truck_operator"].add(r.truck_operator)
        if r.truck_no:
            resource_map[crane]["truck_no"].add(r.truck_no)

    # --- Merge all into unified cranes array ---
    all_cranes = set(summary_map.keys()) | set(detail_map.keys())
    cranes_result = []

    for crane_name in sorted(all_cranes):
        s = summary_map.get(crane_name, {})
        d = detail_map.get(crane_name, {})
        res = resource_map.get(crane_name, {})

        # Calculate work_hours from detail start/end
        work_hours = None
        start_time = d.get("start_time", "")
        end_time = d.get("end_time", "")
        if start_time and end_time:
            try:
                st = datetime.strptime(start_time, "%Y-%m-%d %H:%M:%S")
                et = datetime.strptime(end_time, "%Y-%m-%d %H:%M:%S")
                delta = (et - st).total_seconds() / 3600
                if delta > 0:
                    work_hours = round(delta, 2)
            except ValueError:
                pass

        # Efficiency = workload (natural box count from qc_detail) / work_hours
        qc_workload = d.get("workload", s.get("container_count", 0))  # prefer qc_detail
        efficiency = None
        # Exclude near-zero duration (< 6 min) — produces unreliable efficiency values
        if work_hours and work_hours >= 0.1 and qc_workload:
            efficiency = round(qc_workload / work_hours, 2)
        elif work_hours and 0 < work_hours < 0.1 and qc_workload:
            efficiency = None  # mark as unreliable, frontend shows "--"

        cranes_result.append({
            "quay_crane": crane_name,
            "container_count": s.get("container_count", d.get("workload", 0)),
            "workload": d.get("workload", s.get("workload", 0)),  # prefer qc_detail (natural box count)
            "load_count": s.get("load_count", 0),
            "discharge_count": s.get("discharge_count", 0),
            "start_time": start_time,
            "end_time": end_time,
            "work_hours": work_hours,
            "efficiency": efficiency,
            "equipment_list": sorted(res.get("equipment", set())),
            "yard_list": sorted(res.get("yard_zone", set())),
            "truck_operator_list": sorted(res.get("truck_operator", set())),
            "truck_no_list": sorted(res.get("truck_no", set())),
        })

    return success(cranes_result)


@router.get("/{ship_visit_id}/resources")
async def ship_resources(ship_visit_id: str, db: Session = Depends(get_db)):
    """Resource usage analysis: equipment by type prefix, yard by zone, truck by truck_no."""
    import_id = _best_import_id(db, ship_visit_id)
    if not import_id:
        return success({"equipment": [], "yards": [], "trucks": []})

    ship = (
        db.query(ShipVisit)
        .filter(ShipVisit.import_id == import_id, ShipVisit.ship_visit_id == ship_visit_id)
        .first()
    )
    if not ship:
        return error(40401, "航次不存在")

    # Equipment breakdown by specific equipment code (QL08, JQ01, etc.)
    equip_rows = (
        db.query(
            Container.equipment.label("equipment_code"),
            func.count(Container.id).label("container_count"),
        )
        .filter(
            Container.import_id == import_id,
            Container.ship_visit_id == ship_visit_id,
            Container.equipment.isnot(None),
        )
        .group_by(Container.equipment)
        .order_by(func.count(Container.id).desc())
        .all()
    )

    equipment_result = []
    for r in equip_rows:
        equipment_result.append({
            "equipment_code": r.equipment_code,
            "container_count": r.container_count,
        })

    # Empty yard zones (空箱堆场) — exclude from yard distribution
    EMPTY_YARD_ZONES = {"113","114","115","116","213","214","215","216",
                        "313","314","315","316","001","002","003","004",
                        "005","006","007","008","009","010","011","012"}

    # Yard position breakdown by zone (first 3 chars), excluding empty-yard zones
    yard_rows = (
        db.query(
            func.substr(Container.yard_position, 1, 3).label("yard_zone"),
            func.count(Container.id).label("container_count"),
        )
        .filter(
            Container.import_id == import_id,
            Container.ship_visit_id == ship_visit_id,
            Container.yard_position.isnot(None),
        )
        .group_by(func.substr(Container.yard_position, 1, 3))
        .order_by(func.count(Container.id).desc())
        .all()
    )
    # Filter out empty-yard zones (only keep 重箱堆场)
    yard_rows = [r for r in yard_rows if r.yard_zone not in EMPTY_YARD_ZONES]

    # Truck breakdown by truck_no (not operator)
    truck_rows = (
        db.query(
            Container.truck_no.label("name"),
            func.count(Container.id).label("count"),
        )
        .filter(
            Container.import_id == import_id,
            Container.ship_visit_id == ship_visit_id,
            Container.truck_no.isnot(None),
        )
        .group_by(Container.truck_no)
        .order_by(func.count(Container.id).desc())
        .limit(20)
        .all()
    )

    # Operator (truck_operator) breakdown with detail
    operator_rows = (
        db.query(
            Container.truck_operator.label("name"),
            func.count(Container.id).label("container_count"),
            func.sum(func.iif(Container.load_discharge_status == "SI", 1, 0)).label("si_count"),
            func.sum(func.iif(Container.load_discharge_status == "SO", 1, 0)).label("so_count"),
        )
        .filter(
            Container.import_id == import_id,
            Container.ship_visit_id == ship_visit_id,
            Container.truck_operator.isnot(None),
        )
        .group_by(Container.truck_operator)
        .order_by(func.count(Container.id).desc())
        .all()
    )

    # For each operator, get related cranes, trucks, and yard zones
    operator_detail = []
    for op in operator_rows:
        related = (
            db.query(
                func.group_concat(func.distinct(Container.quay_crane)).label("cranes"),
                func.group_concat(func.distinct(Container.truck_no)).label("trucks"),
                func.group_concat(func.distinct(func.substr(Container.yard_position, 1, 3))).label("yard_zones"),
            )
            .filter(
                Container.import_id == import_id,
                Container.ship_visit_id == ship_visit_id,
                Container.truck_operator == op.name,
            )
            .first()
        )
        crane_list = [c for c in (related.cranes or "").split(",") if c]
        truck_list = [t for t in (related.trucks or "").split(",") if t]
        yard_list = [y for y in (related.yard_zones or "").split(",") if y and y not in EMPTY_YARD_ZONES]
        operator_detail.append({
            "name": op.name,
            "container_count": op.container_count,
            "si_count": op.si_count or 0,
            "so_count": op.so_count or 0,
            "crane_count": len(crane_list),
            "truck_count": len(truck_list),
            "yard_count": len(yard_list),
            "cranes": sorted(crane_list),
            "trucks": sorted(truck_list),
            "yard_zones": sorted(yard_list),
        })

    return success({
        "equipment": equipment_result,
        "yards": [{"yard_zone": r.yard_zone, "container_count": r.container_count} for r in yard_rows],
        "empty_yard_zones": sorted(EMPTY_YARD_ZONES),
        "trucks": [{"name": r.name, "count": r.count} for r in truck_rows],
        "operators": operator_detail,
    })


@router.get("/{ship_visit_id}/containers")
async def ship_containers(
    ship_visit_id: str,
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=200),
    status: str = Query("", description="SI/SO filter"),
    db: Session = Depends(get_db),
):
    """Container list for a specific ship visit with filters."""
    import_id = _best_import_id(db, ship_visit_id)
    if not import_id:
        return success({"list": [], "total": 0, "page": 1, "pageSize": 20})

    query = (
        db.query(Container)
        .filter(Container.import_id == import_id, Container.ship_visit_id == ship_visit_id)
    )
    if status:
        query = query.filter(Container.load_discharge_status == status)

    total = query.count()
    records = query.offset((page - 1) * pageSize).limit(pageSize).all()

    from app.core.response import paged
    return paged(
        [
            {
                "container_number": r.container_no,
                "container_size": r.unit_size_code,
                "container_type": r.unit_type_code,
                "equipment": r.equipment,
                "yard_location": r.yard_position,
                "quay_crane": r.quay_crane,
                "load_discharge": r.load_discharge_status,
                "truck_operator": r.truck_operator,
                "truck_no": r.truck_no,
                "total_workload": r.total_workload,
            }
            for r in records
        ],
        total, page, pageSize,
    )
