"""Optimized data import service — vectorized bulk insert."""
import logging
from typing import Optional
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import func, create_engine, text
import pandas as pd
import numpy as np

from app.utils.excel_parser import ExcelParser, ExcelParseError
from app.models.models import DataImport, ShipVisit, Container
from app.core.config import settings

logger = logging.getLogger(__name__)

# Integer container columns
INT_CONTAINER_COLS = [
    "load_20_empty", "load_40_empty", "load_nonstandard_empty",
    "load_20_heavy", "load_40_heavy", "load_nonstandard_heavy",
    "discharge_20_empty", "discharge_40_empty", "discharge_nonstandard_empty",
    "discharge_20_heavy", "discharge_40_heavy", "discharge_nonstandard_heavy",
    "total_workload",
]

# Datetime container columns
DT_CONTAINER_COLS = [
    "qc_work_time", "discharge_start", "discharge_end",
    "load_start", "load_end",
]

BATCH_SIZE = 200  # SQLite has SQLITE_MAX_VARIABLE_NUMBER limit; 32 cols * 200 = 6400 params < 32766


class DataImportServiceOptimized:
    """Optimized service for importing Excel data using vectorized operations."""

    def __init__(self, db: Session):
        self.db = db
        # Dedicated TRANSACTIONAL engine for the import pipeline.
        # The global engine (app.core.database) runs in AUTOCOMMIT isolation
        # for read performance, which makes Session.commit/rollback no-ops at
        # the DBAPI level. Imports need real transactions, so this engine uses
        # the pysqlite default isolation (implicit BEGIN before DML).
        self.engine = create_engine(settings.DATABASE_URL)

    def create_import_record(self, filename: str, file_size: int) -> DataImport:
        record = DataImport(
            filename=filename, file_size=file_size,
            status="pending", created_at=datetime.utcnow(),
        )
        self.db.add(record)
        self.db.commit()
        self.db.refresh(record)
        return record

    def update_import_record(self, import_id, status, row_count=0, ship_count=0, error_message=None):
        record = self.db.query(DataImport).get(import_id)
        if record:
            record.status = status
            record.row_count = row_count
            record.ship_count = ship_count
            if error_message:
                record.error_message = error_message
            self.db.commit()

    def import_file(self, file_path: str, import_id: int = None, original_filename: str = None) -> dict:
        """Optimized import pipeline using vectorized operations.

        Atomicity guarantee: clear + import record + all inserts run inside a
        SINGLE transaction. A mid-import crash rolls back to the previous
        complete dataset instead of leaving a half-empty database.
        """
        import time
        start_time = time.time()

        parser = ExcelParser(file_path)
        check = parser.validate()
        if not check["ok"]:
            raise ExcelParseError(check["error"])

        # Parse Excel BEFORE opening the write transaction (parsing is slow
        # and must not hold write locks on the database)
        parse_start = time.time()
        df = parser.parse()
        summary = parser.get_summary(df)
        logger.info(f"Excel parsing took {time.time() - parse_start:.2f}s")

        filename = original_filename if original_filename else check["filename"]

        # Use a dedicated session on the transactional engine (the injected
        # request session runs on the AUTOCOMMIT engine and cannot roll back)
        s = Session(bind=self.engine)

        try:
            # Speed-up PRAGMAs (connection-level, issued before any DML so no
            # SQLite transaction is open yet)
            s.execute(text("PRAGMA synchronous=OFF"))
            s.execute(text("PRAGMA cache_size=-128000"))  # 128MB cache
            s.execute(text("PRAGMA temp_store=MEMORY"))

            now = datetime.utcnow()

            # --- Single atomic transaction: clear + recreate record + inserts ---
            s.execute(text("DELETE FROM containers"))
            s.execute(text("DELETE FROM ship_visits"))
            s.execute(text("DELETE FROM data_imports"))

            # Re-create import record (was deleted in clear step)
            record = DataImport(
                filename=filename, file_size=check["size"],
                status="processing", created_at=now,
            )
            s.add(record)
            s.flush()
            import_id = record.id
            logger.info("Cleared all existing data inside import transaction")

            # --- Vectorized Ship Visit Insert (same transaction) ---
            ship_start = time.time()
            ship_df = self._prepare_ship_data(df, import_id, now)
            ship_rows = ship_df.to_dict('records')
            if ship_rows:
                s.execute(ShipVisit.__table__.insert(), ship_rows)
                s.flush()
            logger.info(f"Ship insert took {time.time() - ship_start:.2f}s, count={len(ship_rows)}")

            # --- Vectorized Container Insert (same transaction) ---
            # pandas does NOT issue its own commit when the passed connection
            # is already inside a transaction (verified for pandas >= 3.0:
            # SQLDatabase.run_transaction yields without commit), so this
            # joins the session transaction below.
            container_start = time.time()
            container_df = self._prepare_container_data(df, import_id, now)
            total_containers = len(container_df)
            if total_containers > 0:
                container_df.to_sql(
                    'containers',
                    s.connection(),
                    if_exists='append',
                    index=False,
                    method='multi',
                    chunksize=BATCH_SIZE,
                )
            logger.info(f"Container insert took {time.time() - container_start:.2f}s, count={total_containers}")

            # Finalize import record (still same transaction)
            record.status = "success"
            record.row_count = summary["row_count"]
            record.ship_count = summary["ship_count"]

            # Single atomic commit — everything or nothing
            s.commit()
            logger.info("Import transaction committed atomically")
        except Exception as e:
            # Roll back: the previous complete dataset is fully restored
            s.rollback()
            logger.error(f"Import failed, transaction rolled back: {e}")
            # Record the failure in its own transaction so it survives rollback
            try:
                fail_record = DataImport(
                    filename=filename, file_size=check["size"],
                    status="failed", error_message=str(e)[:500],
                    created_at=datetime.utcnow(),
                )
                s.add(fail_record)
                s.commit()
            except Exception:
                s.rollback()
            raise
        finally:
            # Restore SQLite durability setting
            try:
                s.execute(text("PRAGMA synchronous=NORMAL"))
            except Exception:
                pass
            s.close()

        total_time = time.time() - start_time
        logger.info(f"Total import took {total_time:.2f}s")

        return {
            "import_id": import_id,
            "filename": check["filename"],
            "row_count": summary["row_count"],
            "ship_count": summary["ship_count"],
            "containers_count": summary["row_count"],  # 前端兼容字段
            "ship_visits_count": summary["ship_count"],  # 前端兼容字段
            "time_seconds": round(total_time, 2),
        }

    def _calc_work_duration_from_qc(self, qc_detail: str) -> Optional[float]:
        """Calculate work duration (hours) from qc_detail string.
        Format: QCxx#YYYY-MM-DD HH:MM:SS<>YYYY-MM-DD HH:MM:SS<count
        """
        if not qc_detail or pd.isna(qc_detail):
            return None
        try:
            # Split by '#' to get the time part
            if '#' not in qc_detail:
                return None
            time_part = qc_detail.split('#')[1]
            # Split by '<>' to get start and end times
            if '<>' not in time_part:
                return None
            start_str, rest = time_part.split('<>', 1)
            # rest may contain end_time<>count or just end_time
            if '<>' in rest:
                end_str = rest.split('<>')[0]
            else:
                # Try to extract datetime before any non-datetime characters
                import re
                match = re.search(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})', rest)
                if match:
                    end_str = match.group(1)
                else:
                    return None
            
            start_dt = pd.to_datetime(start_str, errors='coerce')
            end_dt = pd.to_datetime(end_str, errors='coerce')
            
            if pd.isna(start_dt) or pd.isna(end_dt):
                return None
            
            duration_hours = (end_dt - start_dt).total_seconds() / 3600
            return round(duration_hours, 2)
        except Exception:
            return None

    def _prepare_ship_data(self, df: pd.DataFrame, import_id: int, now: datetime) -> pd.DataFrame:
        """Vectorized ship data preparation."""
        # Group by ship_visit_id and take first row for each ship
        ship_group = df.groupby("ship_visit_id").first().reset_index()
        
        # For fields that may be empty in some rows, get the first non-null value per ship
        # This handles Excel files where ship-level data is only in the first row
        numeric_cols = ["berth_duration", "work_duration", "gross_efficiency", "net_efficiency"]
        for col in numeric_cols:
            if col in df.columns:
                # Get first non-null value for each ship
                non_null_values = df.groupby("ship_visit_id")[col].apply(lambda x: x.dropna().iloc[0] if len(x.dropna()) > 0 else None)
                ship_group[col] = ship_group["ship_visit_id"].map(non_null_values)
        
        # If work_duration is still null, calculate from qc_detail
        if "work_duration" in ship_group.columns and "qc_detail" in ship_group.columns:
            mask = ship_group["work_duration"].isna() | (ship_group["work_duration"] == 0)
            if mask.any():
                calculated_durations = ship_group.loc[mask, "qc_detail"].apply(self._calc_work_duration_from_qc)
                ship_group.loc[mask, "work_duration"] = calculated_durations
        
        # Vectorized operations
        ship_df = pd.DataFrame({
            "import_id": import_id,
            "ship_visit_id": ship_group["ship_visit_id"],
            "ship_name": ship_group["ship_name"],
            "route": ship_group["route"],
            "trade_type": ship_group["trade_type"],
            "berth_time": pd.to_datetime(ship_group["berth_time"], errors="coerce"),
            "departure_time": pd.to_datetime(ship_group["departure_time"], errors="coerce"),
            "berth_duration": pd.to_numeric(ship_group["berth_duration"], errors="coerce"),
            "work_duration": pd.to_numeric(ship_group["work_duration"], errors="coerce"),
            "total_workload": pd.to_numeric(ship_group["total_workload"], errors="coerce").fillna(0).astype(int),
            "gross_efficiency": pd.to_numeric(ship_group["gross_efficiency"], errors="coerce"),
            "net_efficiency": pd.to_numeric(ship_group["net_efficiency"], errors="coerce"),
            "qc_detail": ship_group["qc_detail"].astype(str),
            "created_at": now,
        })
        
        # Replace NaT with None for datetime columns
        for col in ["berth_time", "departure_time"]:
            ship_df[col] = ship_df[col].replace({pd.NaT: None})
        
        return ship_df

    def _prepare_container_data(self, df: pd.DataFrame, import_id: int, now: datetime) -> pd.DataFrame:
        """Vectorized container data preparation."""
        # Base columns
        container_df = pd.DataFrame({
            "import_id": import_id,
            "ship_visit_id": df["ship_visit_id"],
            "container_no": df["container_no"],
            "unit_iso_code": df["unit_iso_code"],
            "unit_size_code": pd.to_numeric(df["unit_size_code"], errors="coerce").astype("Int64"),
            "unit_type_code": df["unit_type_code"],
            "equipment": df["equipment"],
            "yard_position": df["yard_position"],
            "quay_crane": df["quay_crane"],
            "qc_work_time": pd.to_datetime(df["qc_work_time"], errors="coerce"),
            "load_discharge_status": df["load_discharge_status"],
            "truck_operator": df["truck_operator"].astype(str).str.replace(r'\.0$', '', regex=True),
            "truck_no": df["truck_no"].astype(str).str.replace(r'\.0$', '', regex=True),
            "discharge_start": pd.to_datetime(df["discharge_start"], errors="coerce"),
            "discharge_end": pd.to_datetime(df["discharge_end"], errors="coerce"),
            "load_start": pd.to_datetime(df["load_start"], errors="coerce"),
            "load_end": pd.to_datetime(df["load_end"], errors="coerce"),
            "created_at": now,
        })
        
        # Replace NaT with None
        for col in DT_CONTAINER_COLS:
            container_df[col] = container_df[col].replace({pd.NaT: None})
        
        # Integer columns - vectorized
        for col in INT_CONTAINER_COLS:
            container_df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)
        
        return container_df

    def delete_import(self, import_id: int) -> bool:
        record = self.db.query(DataImport).get(import_id)
        if not record:
            return False
        self.db.query(Container).filter(Container.import_id == import_id).delete()
        self.db.query(ShipVisit).filter(ShipVisit.import_id == import_id).delete()
        self.db.delete(record)
        self.db.commit()
        return True

    def get_imports(self, page: int = 1, page_size: int = 20) -> dict:
        query = self.db.query(DataImport).order_by(DataImport.created_at.desc())
        total = query.count()
        records = query.offset((page - 1) * page_size).limit(page_size).all()
        return {
            "list": [
                {
                    "id": r.id, "filename": r.filename, "file_size": r.file_size,
                    "row_count": r.row_count, "ship_count": r.ship_count,
                    "status": r.status, "error_message": r.error_message,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in records
            ],
            "total": total, "page": page, "pageSize": page_size,
        }
