"""Database session management"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from app.core.config import settings

# Optimized engine with connection pooling for better performance
engine_args = {
    "echo": settings.DEBUG,
    "connect_args": {"check_same_thread": False},
    "pool_pre_ping": True,
    "pool_recycle": 3600,
}

# SQLite-specific optimizations
if "sqlite" in settings.DATABASE_URL:
    engine_args["connect_args"]["timeout"] = 30
    engine_args["isolation_level"] = "AUTOCOMMIT"

engine = create_engine(settings.DATABASE_URL, **engine_args)

# Apply SQLite PRAGMA optimizations on connect
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_conn, connection_record):
    if "sqlite" in str(dbapi_conn):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA cache_size=-64000")  # 64MB cache
        cursor.execute("PRAGMA temp_store=MEMORY")
        cursor.execute("PRAGMA mmap_size=268435456")  # 256MB mmap
        cursor.close()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
