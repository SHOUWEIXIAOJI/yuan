"""ORM Models — Port Dashboard"""
from sqlalchemy import Column, Integer, String, Float, DateTime, Text, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from app.core.database import Base


class DataImport(Base):
    __tablename__ = "data_imports"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(255), nullable=False)
    file_size = Column(Integer, nullable=False)
    row_count = Column(Integer, default=0)
    ship_count = Column(Integer, default=0)
    status = Column(String(20), default="pending", index=True)  # pending / success / failed
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    containers = relationship("Container", back_populates="data_import")
    ship_visits = relationship("ShipVisit", back_populates="data_import")


class ShipVisit(Base):
    __tablename__ = "ship_visits"

    id = Column(Integer, primary_key=True, index=True)
    import_id = Column(Integer, ForeignKey("data_imports.id"), index=True)
    ship_visit_id = Column(String(50), nullable=False, index=True)
    ship_name = Column(String(200), index=True)
    route = Column(String(20), index=True)
    trade_type = Column(String(20), index=True)
    berth_time = Column(DateTime, index=True)
    departure_time = Column(DateTime)
    berth_duration = Column(Float)
    work_duration = Column(Float)
    total_workload = Column(Integer, default=0, index=True)
    gross_efficiency = Column(Float)
    net_efficiency = Column(Float)
    qc_detail = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    data_import = relationship("DataImport", back_populates="ship_visits")
    containers = relationship("Container", back_populates="ship_visit")


class Container(Base):
    __tablename__ = "containers"

    id = Column(Integer, primary_key=True, index=True)
    import_id = Column(Integer, ForeignKey("data_imports.id"), index=True)
    ship_visit_id = Column(String(50), ForeignKey("ship_visits.ship_visit_id"), index=True)
    container_no = Column(String(20), index=True)
    unit_iso_code = Column(String(10))
    unit_size_code = Column(Integer, index=True)
    unit_type_code = Column(String(10))
    equipment = Column(String(20))
    yard_position = Column(String(50))
    quay_crane = Column(String(10), index=True)
    qc_work_time = Column(DateTime, index=True)
    load_discharge_status = Column(String(10), index=True)  # SO=卸船等
    truck_operator = Column(String(20))
    truck_no = Column(String(20))
    discharge_start = Column(DateTime)
    discharge_end = Column(DateTime)
    load_start = Column(DateTime)
    load_end = Column(DateTime)
    load_20_empty = Column(Integer, default=0)
    load_40_empty = Column(Integer, default=0)
    load_nonstandard_empty = Column(Integer, default=0)
    load_20_heavy = Column(Integer, default=0)
    load_40_heavy = Column(Integer, default=0)
    load_nonstandard_heavy = Column(Integer, default=0)
    discharge_20_empty = Column(Integer, default=0)
    discharge_40_empty = Column(Integer, default=0)
    discharge_nonstandard_empty = Column(Integer, default=0)
    discharge_20_heavy = Column(Integer, default=0)
    discharge_40_heavy = Column(Integer, default=0)
    discharge_nonstandard_heavy = Column(Integer, default=0)
    total_workload = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    data_import = relationship("DataImport", back_populates="containers")
    ship_visit = relationship("ShipVisit", back_populates="containers")
