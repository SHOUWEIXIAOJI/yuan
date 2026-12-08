"""Shared helper functions for API endpoints."""
import logging
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import func, text

from app.models.models import DataImport, Container

logger = logging.getLogger(__name__)


def get_latest_import(db: Session) -> DataImport | None:
    """Get the latest successful import record."""
    return (
        db.query(DataImport)
        .filter(DataImport.status == "success")
        .order_by(DataImport.created_at.desc())
        .first()
    )


def best_import_id(db: Session, ship_visit_id: str) -> int | None:
    """Find the import_id with the most container records for this ship_visit_id."""
    row = (
        db.query(Container.import_id, func.count(Container.id).label("cnt"))
        .filter(Container.ship_visit_id == ship_visit_id)
        .group_by(Container.import_id)
        .order_by(func.count(Container.id).desc())
        .first()
    )
    return row.import_id if row else None


def parse_qc_detail(qc_detail_str: str | None) -> list[dict]:
    """Parse qc_detail field into list of {quay_crane, start_time, end_time, workload}.
    
    Format: QCxx#YYYY-MM-DD HH:MM:SS<>YYYY-MM-DD HH:MM:SS<>count, QCyy#...
    """
    result = []
    if not qc_detail_str:
        return result
    for seg in qc_detail_str.split(","):
        seg = seg.strip()
        if not seg:
            continue
        if "#" in seg:
            crane_name, rest = seg.split("#", 1)
        else:
            crane_name = seg
            rest = ""
        parts = rest.split("<>") if rest else []
        start_str = parts[0].strip() if len(parts) > 0 else ""
        end_str = parts[1].strip() if len(parts) > 1 else ""
        try:
            workload_val = int(parts[2].strip()) if len(parts) > 2 and parts[2].strip() else 0
        except ValueError:
            workload_val = 0
        try:
            start_time = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S") if start_str else None
        except ValueError:
            start_time = None
        try:
            end_time = datetime.strptime(end_str, "%Y-%m-%d %H:%M:%S") if end_str else None
        except ValueError:
            end_time = None
        result.append({
            "quay_crane": crane_name.strip(),
            "start_time": start_time,
            "end_time": end_time,
            "workload": workload_val,
        })
    return result
