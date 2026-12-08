"""Excel file parser — reads .xls/.xlsx into structured DataFrame"""
import os
import logging
import pandas as pd
from typing import Optional
from datetime import datetime

logger = logging.getLogger(__name__)


# 42-column mapping for the port dashboard data format (v0.3.0)
COLUMN_NAMES = [
    "ship_visit_id", "container_no", "unit_iso_code", "unit_size_code", "unit_type_code",
    "equipment", "yard_position", "quay_crane", "qc_work_time", "qc_operator_time",
    "load_discharge_status", "truck_operator", "truck_no", "ship_visit_id_dup",
    "ship_name", "route", "trade_type", "berth_time", "departure_time",
    "discharge_start", "discharge_end", "load_start", "load_end",
    "berth_duration", "work_duration", "hatch_ops",
    "load_20_empty", "load_40_empty", "load_nonstandard_empty",
    "load_20_heavy", "load_40_heavy", "load_nonstandard_heavy",
    "discharge_20_empty", "discharge_40_empty", "discharge_nonstandard_empty",
    "discharge_20_heavy", "discharge_40_heavy", "discharge_nonstandard_heavy",
    "total_workload", "qc_detail", "gross_efficiency", "net_efficiency",
]

# Columns to skip (duplicates / not needed in DB)
SKIP_COLUMNS = {"ship_visit_id_dup", "qc_operator_time"}

# Expected column count
EXPECTED_COLUMNS = 42


class ExcelParseError(Exception):
    """Raised when Excel file parsing fails."""
    pass


def fix_encoding(val):
    """Fix common Chinese encoding issues in Excel files."""
    if not isinstance(val, str):
        return val
    
    # If already valid UTF-8, return as-is
    try:
        val.encode('utf-8')
        return val
    except UnicodeEncodeError:
        pass
    
    # Try common Chinese encodings
    encodings = ['gbk', 'gb2312', 'gb18030', 'big5', 'latin1']
    for enc in encodings:
        try:
            # Try decoding from bytes if it's a string that was mis-encoded
            if isinstance(val, str):
                # Some Excel files store GBK bytes as Latin-1 strings
                return val.encode('latin1').decode(enc)
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    
    return val


class ExcelParser:
    """Parse port dashboard Excel files into structured data."""

    def __init__(self, file_path: str, max_size_mb: int = 40):
        self.file_path = file_path
        self.max_size_mb = max_size_mb

    def validate(self) -> dict:
        """Validate file before parsing. Returns {ok, filename, size, error}."""
        if not os.path.exists(self.file_path):
            return {"ok": False, "error": f"文件不存在: {self.file_path}"}

        size_bytes = os.path.getsize(self.file_path)
        size_mb = size_bytes / (1024 * 1024)
        filename = os.path.basename(self.file_path)

        if size_mb > self.max_size_mb:
            return {"ok": False, "error": f"文件过大: {size_mb:.1f}MB > {self.max_size_mb}MB"}

        ext = os.path.splitext(filename)[1].lower()
        if ext not in (".xls", ".xlsx"):
            return {"ok": False, "error": f"不支持的文件格式: {ext}"}

        return {"ok": True, "filename": filename, "size": size_bytes, "size_mb": round(size_mb, 2)}

    def parse(self, chunksize: Optional[int] = None) -> pd.DataFrame:
        """Parse Excel file and return DataFrame with standardized column names.
        
        Args:
            chunksize: If set, read file in chunks to reduce memory usage for large files.
        
        Raises:
            ExcelParseError: on any parsing failure.
        """
        # Validate first
        check = self.validate()
        if not check["ok"]:
            raise ExcelParseError(check["error"])

        ext = os.path.splitext(self.file_path)[1].lower()

        try:
            # For large files, use chunking to reduce memory footprint
            if chunksize and check.get("size_mb", 0) > 10:
                logger.info(f"Using chunked reading with chunksize={chunksize}")
                chunks = []
                if ext == ".xls":
                    reader = pd.read_excel(self.file_path, sheet_name=0, engine="xlrd", chunksize=chunksize)
                else:
                    reader = pd.read_excel(self.file_path, sheet_name=0, engine="openpyxl", chunksize=chunksize)
                for chunk in reader:
                    chunks.append(self._process_chunk(chunk))
                df = pd.concat(chunks, ignore_index=True)
            else:
                if ext == ".xls":
                    df = pd.read_excel(self.file_path, sheet_name=0, engine="xlrd")
                else:
                    df = pd.read_excel(self.file_path, sheet_name=0, engine="openpyxl")
                df = self._process_chunk(df)
        except Exception as e:
            raise ExcelParseError(f"Excel 读取失败: {e}")

        return df
    
    def _process_chunk(self, df: pd.DataFrame) -> pd.DataFrame:
        """Process a chunk of DataFrame: validate columns, clean data."""
        # Validate column count
        if len(df.columns) != EXPECTED_COLUMNS:
            raise ExcelParseError(
                f"列数不匹配: 期望 {EXPECTED_COLUMNS} 列, 实际 {len(df.columns)} 列"
            )

        # Assign standardized column names
        df.columns = COLUMN_NAMES

        # Drop skipped columns
        df = df.drop(columns=list(SKIP_COLUMNS), errors="ignore")

        # Strip string whitespace and fix encoding
        for col in ["ship_visit_id", "ship_name", "route", "trade_type", "equipment",
                     "yard_position", "quay_crane", "container_no"]:
            if col in df.columns:
                df[col] = df[col].astype(str).str.strip().apply(fix_encoding)

        # Ensure numeric columns
        numeric_cols = [
            "unit_size_code", "berth_duration", "work_duration",
            "load_20_empty", "load_40_empty", "load_nonstandard_empty",
            "load_20_heavy", "load_40_heavy", "load_nonstandard_heavy",
            "discharge_20_empty", "discharge_40_empty", "discharge_nonstandard_empty",
            "discharge_20_heavy", "discharge_40_heavy", "discharge_nonstandard_heavy",
            "total_workload", "gross_efficiency", "net_efficiency",
        ]
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        return df

    def get_summary(self, df: pd.DataFrame) -> dict:
        """Extract summary statistics from parsed DataFrame."""
        ship_ids = df["ship_visit_id"].dropna().unique()
        return {
            "row_count": len(df),
            "ship_count": len(ship_ids),
            "route_count": df["route"].nunique(),
            "trade_types": df["trade_type"].value_counts().to_dict(),
        }
