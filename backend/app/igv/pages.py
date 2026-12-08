"""IGV Dashboard 页面路由

在 StaticFiles 挂载之前注册（路由按注册顺序匹配，先注册者优先），
/igv、/igv/、/igv/index.html 由本模块动态服务：

- 版本唯一来源为 app/version.py（与主看板、发行包命名同源）
- 对 index.html 做 __IGV_VERSION__ 占位符替换（title / 缓存戳 / 打印页脚共用）
- 替换失败时降级为原样返回——版本注入绝不能阻断页面打开
"""
import logging
import os
import time

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse

from app.version import __version__

logger = logging.getLogger(__name__)


def _version_stamp() -> str:
    """正式版返回纯版本号；dev 版附加启动时间戳，
    保证开发期改动前端后无需手动 bump 缓存戳，重启强刷即可。"""
    if "dev" in __version__:
        return f"{__version__}.{int(time.time())}"
    return __version__


def _render_index(static_dir: str):
    path = os.path.join(static_dir, "index.html")
    try:
        with open(path, "r", encoding="utf-8") as f:
            html = f.read()
        return HTMLResponse(content=html.replace("__IGV_VERSION__", _version_stamp()))
    except Exception as e:
        logger.warning(f"[IGV] index.html 版本注入失败，降级原样返回: {e}")
        return FileResponse(path, media_type="text/html")


def register_igv_pages(app: FastAPI, static_dir: str) -> None:
    """注册 IGV 页面路由。必须在 app.mount('/igv', StaticFiles...) 之前调用。"""

    @app.get("/igv", include_in_schema=False)
    def igv_index():
        return _render_index(static_dir)

    @app.get("/igv/", include_in_schema=False)
    def igv_index_slash():
        return _render_index(static_dir)

    @app.get("/igv/index.html", include_in_schema=False)
    def igv_index_html():
        return _render_index(static_dir)

    logger.info("[IGV] 页面路由已注册（版本注入启用，源: app/version.py）")
