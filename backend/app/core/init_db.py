"""Database initialization — create tables and optional seed data."""
import logging
from app.core.database import engine, SessionLocal, Base
from app.models.models import DataImport, ShipVisit, Container

logger = logging.getLogger(__name__)


def init_db():
    """Create all tables."""
    Base.metadata.create_all(bind=engine)
    logger.info("Database tables created.")


def seed_test_data():
    """Import test data from the local Excel file for development."""
    import os
    from app.services.data_service_optimized import DataImportService

    # Look for test data file
    candidates = [
        os.path.join("data", "数据看板.xls"),
        os.path.join("..", "data", "数据看板.xls"),
        r"D:\sovi\aclaw\port-dashboard\data\数据看板.xls",
        r"D:\sovi\aclaw\0430数据看板.xls",
    ]
    test_file = None
    for c in candidates:
        if os.path.exists(c):
            test_file = c
            break

    if not test_file:
        logger.warning("No test data file found. Skipping seed.")
        return

    db = SessionLocal()
    try:
        # Check if data already imported
        existing = db.query(DataImport).filter(DataImport.status == "success").count()
        if existing > 0:
            logger.info(f"Database already has {existing} import(s). Skipping seed.")
            return

        logger.info(f"Importing test data from: {test_file}")
        service = DataImportService(db)
        result = service.import_file(test_file)
        logger.info(f"Seed complete: {result}")
    except Exception as e:
        logger.error(f"Seed failed: {e}")
        db.rollback()
    finally:
        db.close()
