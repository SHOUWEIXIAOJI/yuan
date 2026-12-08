"""API v1 Router"""
from fastapi import APIRouter
from app.api.v1.endpoints import data, dashboard, charts, ships, analysis
from app.version import __version__

api_router = APIRouter()


@api_router.get("/version", tags=["系统"])
async def get_version():
    """获取当前版本号"""
    return {"code": 0, "message": "ok", "data": {"version": __version__}}


api_router.include_router(data.router, prefix="/data", tags=["数据导入"])
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["看板数据"])
api_router.include_router(charts.router, prefix="/charts", tags=["图表数据"])
api_router.include_router(ships.router, prefix="/ships", tags=["单船详情"])
api_router.include_router(analysis.router, prefix="/analysis", tags=["效率分析"])
