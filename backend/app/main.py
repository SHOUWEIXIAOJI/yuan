"""Port Dashboard Backend — FastAPI Application"""
import os
import logging
from datetime import datetime
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse
from app.igv.router import router as igv_router, try_auto_load as igv_try_auto_load, cleanup_uploads as igv_cleanup_uploads

from app.core.config import settings
from app.core.paths import get_static_dir
from app.api.v1.router import api_router
from app.core.init_db import init_db
from app.version import __version__

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    logger.info("Starting Port Dashboard Backend...")
    logger.info(f"Database URL: {settings.DATABASE_URL}")
    init_db()
    logger.info("Database initialized.")
    # IGV: auto-load last data source when enabled in app/igv/config.json
    igv_try_auto_load()
    igv_cleanup_uploads(keep=10)
    yield
    logger.info("Shutting down.")


app = FastAPI(
    title="Port Dashboard API",
    description="港口集装箱作业看板 API",
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 全局鉴权：保护数据面 API 与业务页面（须在 CORS 之后注册）
from app.portal.guard import PortalAuthMiddleware
import os as _os
if _os.environ.get("PORTAL_AUTH_DISABLED", "") != "1":
    app.add_middleware(PortalAuthMiddleware)
    logger.info("[Portal] 全局鉴权中间件已启用")

# Handle OPTIONS for all routes (CORS preflight)
@app.options("/{path:path}")
async def options_handler(path: str):
    return {"code": 0, "message": "ok"}

app.include_router(api_router, prefix="/api/v1")

# 聚合门户 API（登录 / 站内消息 / 运行状态）
from app.portal.router import router as portal_router
from app.portal import store as portal_store
app.include_router(portal_router)
portal_store.init_table()

# IGV Dashboard 子应用路由
app.include_router(igv_router)

# IGV Dashboard 静态文件（前端页面）
from app.core.paths import get_meipass
igv_static_dir = str(get_meipass() / "igv_static")
if os.path.exists(igv_static_dir):
    # 版本注入页面路由必须先于 StaticFiles 挂载注册（按注册顺序匹配）
    from app.igv.pages import register_igv_pages
    register_igv_pages(app, igv_static_dir)
    app.mount("/igv", StaticFiles(directory=igv_static_dir, html=True), name="igv_static")
    logger.info(f"IGV Dashboard static files mounted from: {igv_static_dir}")


@app.get("/health")
async def health_check():
    """公网健康检查：返回各模块自检状态、版本号、时间戳。

    只做轻量本地探测，不触发业务计算；任何异常都体现在对应模块的 status 上，
    整体 status=degraded 便于监控快速定位，不因单模块故障返回 500。
    """
    import urllib.request
    import socket

    def probe(name: str, url: str, timeout: float = 2.0) -> dict:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return {"name": name, "status": "ok" if resp.status == 200 else "error",
                        "http": resp.status}
        except Exception as e:
            return {"name": name, "status": "error", "error": type(e).__name__}

    modules = [
        # portal 自身：能返回该响应即正常，无需再 HTTP 自探测（避免端口/鉴权误判）
        {"name": "portal", "status": "ok"},
        # blog 是独立 Node 进程，探测地址可配置（本地开发无博客时为 error，符合预期）
        probe("blog", os.environ.get("PORTAL_BLOG_HEALTH_URL", "http://127.0.0.1:3000/blog/")),
    ]
    # 数据看板 / IGV 与门户同进程：检查前端构建产物是否存在（轻量、无副作用）
    try:
        from app.core.paths import get_static_dir
        dashboard_ok = (get_static_dir() / "index.html").is_file()
    except Exception:
        dashboard_ok = False
    modules.append({"name": "dashboard", "status": "ok" if dashboard_ok else "error"})
    try:
        from app.core.paths import get_meipass
        igv_ok = (get_meipass() / "igv_static" / "index.html").is_file()
    except Exception:
        igv_ok = False
    modules.append({"name": "igv", "status": "ok" if igv_ok else "error"})
    # 持仓看板：数据文件存在即视为就绪（交易日生成）
    try:
        board = os.environ.get("PORTAL_STOCK_BOARD", "/www/wwwroot/stock-dashboard/持仓操作看板.html")
        modules.append({"name": "stock", "status": "ok" if os.path.isfile(board) else "degraded"})
    except Exception:
        modules.append({"name": "stock", "status": "error"})

    # 只有 error 才算故障；degraded（如看板未生成）是可接受的降级状态
    overall = "healthy" if all(m["status"] in ("ok", "degraded") for m in modules) else "degraded"
    return {
        "code": 0,
        "message": "ok" if overall == "healthy" else "degraded",
        "data": {
            "status": overall,
            "version": __version__,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "modules": modules,
        },
    }


# --- 聚合门户页面（门户首页 / 登录 / 站内消息 / 小游戏）---
# 必须在看板 SPA fallback 之前注册，否则会被通用路由吞掉
PORTAL_STATIC = Path(__file__).resolve().parent.parent / "portal_static"
if PORTAL_STATIC.is_dir():
    from app.portal.pages import register_portal
    register_portal(app, str(PORTAL_STATIC))

# --- Frontend static files (serve Vue SPA under /dashboard/) ---
STATIC_DIR = Path(settings.get_static_dir())
if STATIC_DIR.is_dir():
    # assets 仍在根路径，供看板 SPA 加载（其构建产物硬编码了 /assets/...）
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="static-assets")

    @app.get("/dashboard", include_in_schema=False)
    async def dashboard_redirect():
        return RedirectResponse("/dashboard/")

    @app.get("/dashboard/", include_in_schema=False)
    async def dashboard_index():
        return FileResponse(STATIC_DIR / "index.html")

    # SPA fallback：看板前端路由（hash 路由为主，此处兜底）
    @app.get("/dashboard/{path:path}", include_in_schema=False)
    async def serve_spa(path: str):
        file_path = STATIC_DIR / path
        if file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(STATIC_DIR / "index.html")

    logger.info(f"Dashboard SPA mounted at /dashboard/ from: {STATIC_DIR}")
else:
    logger.info(f"No frontend static dir at {STATIC_DIR} — running API-only mode")
