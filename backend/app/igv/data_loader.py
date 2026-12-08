"""
data_loader.py
xlrd 读取 .xls，构建 DataFrame，列映射与类型标准化
优化项：
1. 日期解析使用 workbook.datemode 而非硬编码 0
2. load_excel_by_path 增加路径安全检查（防止目录遍历）
"""

import xlrd
import pandas as pd
import math
import os
from typing import Optional


# ── Excel 列索引（0-based，Excel A=0 ... AA=26）─────────────────────
COL_QC           = 0   # A  岸桥号
COL_TRUCK_TYPE   = 1   # B  集卡类型
COL_SHIP         = 2   # C  船名
COL_VOYAGE       = 3   # D  艘次
COL_DEPART_TIME  = 4   # E  离港时间
COL_TRADE_ROUTE  = 5   # F  出口航线
COL_TRADE_TYPE   = 6   # G  内外贸
COL_XC_K_20      = 7   # H  卸船·空·20尺
COL_XC_K_40      = 8   # I  卸船·空·40尺
COL_XC_K_NS      = 9   # J  卸船·空·非标
COL_XC_Z_20      = 10  # K  卸船·重·20尺
COL_XC_Z_40      = 11  # L  卸船·重·40尺
COL_XC_Z_NS      = 12  # M  卸船·重·非标
COL_ZC_K_20      = 13  # N  装船·空·20尺
COL_ZC_K_40      = 14  # O  装船·空·40尺
COL_ZC_K_NS      = 15  # P  装船·空·非标
COL_ZC_Z_20      = 16  # Q  装船·重·20尺
COL_ZC_Z_40      = 17  # R  装船·重·40尺
COL_ZC_Z_NS      = 18  # S  装船·重·非标
COL_HATCH        = 19  # T  舱盖数
COL_NET_TIME     = 20  # U  作业净时(h)
COL_GROSS_TIME   = 21  # V  作业毛时(h)
COL_VOLUME       = 22  # W  作业量(自然箱)
COL_STD_BOX      = 23  # X  标准箱
COL_TOTAL_BOX    = 24  # Y  总量
COL_BRIDGE_EFF   = 25  # Z  桥时效率
COL_BRIDGE_GROSS = 26  # AA 桥时毛效率

# ── 集卡类型标准化 ────────────────────────────────────────────────
TRUCK_TYPE_MAP = {
    "有人": "有人", "司机": "有人",
    "无人": "无人",
    "内集": "无人", "外集": "无人",
}
TRUCK_TYPE_EXCLUDE = {"舱盖板", "其他", "总计"}


def _safe_float(v, default=0.0) -> float:
    if v is None:
        return default
    if isinstance(v, float):
        return v if not math.isnan(v) else default
    if isinstance(v, int):
        return float(v)
    try:
        f = float(v)
        return f if not math.isnan(f) else default
    except (ValueError, TypeError):
        return default


def _normalize_truck_type(raw) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    if s in TRUCK_TYPE_EXCLUDE:
        return None
    return TRUCK_TYPE_MAP.get(s, None)


def _parse_date(v, datemode: int = 0) -> str:
    """解析日期，支持字符串和 Excel 序号。
    datemode: 0=1900-based, 1=1904-based（从 workbook.datemode 获取）
    """
    if v is None:
        return ""
    # 处理字符串日期 "2026-04-06 01:15:00"
    if isinstance(v, str):
        s = v.strip()
        # 过滤无效占位值（Excel 中存在字面 "null" 文本，会污染按日期聚合的图表/表格）
        if not s or s.lower() in ("null", "none", "nan", "nat", "-"):
            return ""
        parts = s.split()
        if parts:
            return parts[0]  # 返回 "2026-04-06"
        return ""
    # 处理 Excel 序号
    if isinstance(v, (int, float)):
        try:
            tup = xlrd.xldate_as_tuple(v, datemode)
            return f"{tup[0]}-{tup[1]:02d}-{tup[2]:02d}"
        except:
            return ""
    return ""


def load_excel(file_bytes: bytes) -> pd.DataFrame:
    """从 Excel 二进制内容读取数据，返回 DataFrame"""
    wb = xlrd.open_workbook(file_contents=file_bytes)

    # 获取正确的 datemode（0=1900-based, 1=1904-based）
    datemode = wb.datemode

    # 找 Sheet：优先 ship_crane_truck，其次含 ship_crane 的，最后取第一个 sheet
    sheet_name = None
    for s in wb.sheet_names():
        if s == "ship_crane_truck":
            sheet_name = s; break
    if sheet_name is None:
        for s in wb.sheet_names():
            if "ship_crane" in s:
                sheet_name = s; break
    if sheet_name is None:
        sheet_name = wb.sheet_names()[0]

    sheet = wb.sheet_by_name(sheet_name)

    # 定位列头行（搜索含"岸桥号"的单元格）
    header_row = None
    for i in range(min(20, sheet.nrows)):
        cell = sheet.cell_value(i, 0)
        if isinstance(cell, str) and "岸桥号" in cell:
            header_row = i; break
    if header_row is None:
        raise ValueError("未在 Excel 中找到列头行（含'岸桥号'）")

    data_start = header_row + 4
    if data_start >= sheet.nrows:
        raise ValueError(f"数据起始行（{data_start}）超出 Sheet 行数（{sheet.nrows}）")

    rows = []
    for i in range(data_start, sheet.nrows):
        truck_type = _normalize_truck_type(sheet.cell_value(i, COL_TRUCK_TYPE))
        if truck_type is None:
            continue

        def cf(col): return _safe_float(sheet.cell_value(i, col))

        row = {
            "qc":              str(sheet.cell_value(i, COL_QC)).strip(),
            "truck_type":      truck_type,
            "ship":            str(sheet.cell_value(i, COL_SHIP)).strip(),
            "voyage":          str(sheet.cell_value(i, COL_VOYAGE)).strip(),
            "depart_time":     sheet.cell_value(i, COL_DEPART_TIME),
            "date":            _parse_date(sheet.cell_value(i, COL_DEPART_TIME), datemode),
            "trade_route":     str(sheet.cell_value(i, COL_TRADE_ROUTE)).strip(),
            "trade_type":      str(sheet.cell_value(i, COL_TRADE_TYPE)).strip(),
            "xc_k_20":  cf(COL_XC_K_20),  "xc_k_40":  cf(COL_XC_K_40),  "xc_k_ns":  cf(COL_XC_K_NS),
            "xc_z_20":  cf(COL_XC_Z_20),  "xc_z_40":  cf(COL_XC_Z_40),  "xc_z_ns":  cf(COL_XC_Z_NS),
            "zc_k_20":  cf(COL_ZC_K_20),  "zc_k_40":  cf(COL_ZC_K_40),  "zc_k_ns":  cf(COL_ZC_K_NS),
            "zc_z_20":  cf(COL_ZC_Z_20),  "zc_z_40":  cf(COL_ZC_Z_40),  "zc_z_ns":  cf(COL_ZC_Z_NS),
            "hatch":            cf(COL_HATCH),
            "net_time":         cf(COL_NET_TIME),
            "gross_time":       cf(COL_GROSS_TIME),
            "volume":           cf(COL_VOLUME),
            "std_box":          cf(COL_STD_BOX),
            "total_box":        cf(COL_TOTAL_BOX),
            "bridge_eff":       cf(COL_BRIDGE_EFF),
            "bridge_gross_eff": cf(COL_BRIDGE_GROSS),
        }
        rows.append(row)

    if not rows:
        raise ValueError("未读取到有效数据行（已排除舱盖板/其他）")

    df = pd.DataFrame(rows)

    # schema 校验：列头错位/模板变更会导致列缺失或全空，尽早给出明确错误
    # 而不是让 calculator 在聚合时抛 KeyError 500
    required = {
        "qc": "岸桥号", "truck_type": "集卡类型", "ship": "船名",
        "date": "离泊时间(日期)", "net_time": "净时", "volume": "作业量",
    }
    missing = [label for col, label in required.items() if col not in df.columns]
    if missing:
        raise ValueError(f"数据缺少必需字段: {', '.join(missing)}（请确认 Excel 模板未变更）")
    empty_cols = [label for col, label in required.items()
                  if col != "date" and df[col].astype(str).str.strip().replace("", pd.NA).dropna().empty]
    if empty_cols:
        raise ValueError(f"必需字段全为空: {', '.join(empty_cols)}（请确认导出内容完整）")

    return pd.DataFrame(rows)


def _is_safe_path(path: str, base_dir: Optional[str] = None) -> bool:
    """检查路径是否安全，防止目录遍历攻击。
    如果提供了 base_dir，则要求路径必须在 base_dir 下。
    """
    # 解析为绝对路径
    abs_path = os.path.abspath(path)
    
    # 检查路径是否存在目录遍历（..）
    normalized = os.path.normpath(abs_path)
    if ".." in path.split(os.sep):
        return False
    
    # 如果指定了 base_dir，检查是否在范围内
    if base_dir is not None:
        abs_base = os.path.abspath(base_dir)
        if not normalized.startswith(abs_base):
            return False
    
    return True


def load_excel_by_path(path: str) -> pd.DataFrame:
    """从文件路径加载（开发调试用）
    增加路径安全检查，防止目录遍历。
    """
    if not _is_safe_path(path):
        raise ValueError(f"非法文件路径: {path}")
    
    if not os.path.exists(path):
        raise FileNotFoundError(f"文件不存在: {path}")
    
    with open(path, "rb") as f:
        return load_excel(f.read())
