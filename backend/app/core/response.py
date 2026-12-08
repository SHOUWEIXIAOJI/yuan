"""Unified response models"""
from typing import Any, Optional, List
from pydantic import BaseModel


class ApiResponse(BaseModel):
    code: int = 0
    message: str = "ok"
    data: Any = None


class PagedData(BaseModel):
    items: List[Any]
    total: int
    page: int
    pageSize: int


class PagedResponse(BaseModel):
    code: int = 0
    message: str = "ok"
    data: PagedData


def success(data: Any = None) -> dict:
    return {"code": 0, "message": "ok", "data": data}


def error(code: int, message: str) -> dict:
    return {"code": code, "message": message, "data": None}


def paged(items: List, total: int, page: int, page_size: int) -> dict:
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "items": items,
            "total": total,
            "page": page,
            "pageSize": page_size,
        },
    }
