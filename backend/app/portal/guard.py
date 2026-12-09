"""全局鉴权中间件 — 保护数据面 API 与业务页面。

背景：原实现只保护了 /messages/ 与 /portal/api/messages，
主看板 /api/v1/*、IGV /igv/* 全部裸奔。本中间件统一收口。

策略：
  - 公开：首页 /、登录页、门户静态资源、看板 SPA 构建资源、健康检查、API 文档
  - 保护：/api/v1/*、/igv/*、/dashboard/*、/messages/*、/games/*、/portal/api/*（除白名单）
  - 页面未登录 → 302 到 /login/?next=<原路径>
  - API 未登录 → 401 JSON（不跳转，便于前端判断）

可通过环境变量 PORTAL_AUTH_DISABLED=1 关闭（仅本地调试用，生产禁止）。
"""
import logging

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.portal import auth

logger = logging.getLogger(__name__)

# 完全公开的路径前缀（含其子路径）
PUBLIC_PREFIXES = (
    "/portal/static/",
    "/portal/assets/",
    "/assets/",        # Vue SPA 构建产物，不含业务数据
    "/igv/assets/",    # IGV 前端构建产物
)

# 完全公开的精确路径
PUBLIC_EXACT = {
    "/",
    "/portal",
    "/portal/",
    "/login",
    "/login/",
    "/portal/api/login",
    "/portal/api/logout",
    "/portal/api/session",
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
}

# 被视为 API 的路径前缀（未登录返回 401，而不是跳转）
API_PREFIXES = (
    "/api/v1/",
    "/igv/api/",
    "/portal/api/",
)

# 页面类路径（未登录跳转到登录页）
PAGE_PREFIXES = (
    "/dashboard",
    "/igv",
    "/messages",
    "/games",
    "/stock",
)


def _is_public(path: str) -> bool:
    if path in PUBLIC_EXACT:
        return True
    if any(path.startswith(p) for p in PUBLIC_PREFIXES):
        return True
    # FastAPI 的 /docs、/redoc 会带尾斜杠与静态资源
    if path.startswith("/docs/") or path.startswith("/redoc/"):
        return True
    return False


def _is_api(path: str) -> bool:
    return any(path.startswith(p) for p in API_PREFIXES)


def _needs_auth(path: str) -> bool:
    if _is_public(path):
        return False
    # 未列入公开白名单的 /portal/api/* 一律保护（messages/status 等）
    if path.startswith("/portal/api/"):
        return True
    if _is_api(path):
        return True
    if any(path.startswith(p) for p in PAGE_PREFIXES):
        return True
    # 其余（如 /docs 之外的未知路径）默认放行，避免误伤
    return False


class PortalAuthMiddleware(BaseHTTPMiddleware):
    """在请求进入路由前统一校验登录态。"""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS":
            return await call_next(request)
        if not _needs_auth(path):
            return await call_next(request)

        if auth.is_logged_in(request):
            return await call_next(request)

        if _is_api(path):
            return JSONResponse(
                status_code=401,
                content={"success": False, "detail": "未登录或登录已过期"},
            )

        # 页面类：带 next 跳转，登录后回原页面
        from urllib.parse import quote
        target = path
        if request.url.query:
            target = path + "?" + request.url.query
        login_url = "/login/?next=" + quote(target, safe="")
        return RedirectResponse(login_url, status_code=302)
