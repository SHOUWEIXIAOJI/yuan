"""IGV Dashboard 子模块

数据状态唯一持有者是 router._igv_df（calculator 均为纯函数，接收 df 参数）。
"""
from .data_loader import load_excel, load_excel_by_path

__all__ = ["load_excel", "load_excel_by_path"]
