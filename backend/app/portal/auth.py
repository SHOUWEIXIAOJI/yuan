"""简单登录鉴权 — 基于签名 Cookie，无外部依赖。

密码从环境变量 PORTAL_PASSWORD 读取，未设置时使用默认值（仅本地开发）。
登录成功后写入 HttpOnly Cookie：portal_token = base64(payload).signature
有效期 7 天。所有门户页面与站内消息 API 均校验该 Cookie。
"""
import os
import base64
import hashlib
import hmac
import time
from typing import Optional

from fastapi import Request, HTTPException

COOKIE_NAME = "portal_token"
DEFAULT_PASSWORD = "yuan2026"
TTL_SECONDS = 7 * 24 * 3600


def _secret() -> str:
    return os.environ.get("PORTAL_SECRET", "portal-dashboard-default-secret-change-me")


def get_password() -> str:
    return os.environ.get("PORTAL_PASSWORD", DEFAULT_PASSWORD)


def _sign(payload: str) -> str:
    return hmac.new(_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()


def _b64encode(text: str) -> str:
    # URL-safe 且去掉 = 填充，避免 Cookie 值被浏览器/Starlette 加引号
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _b64decode(payload: str) -> str:
    padded = payload + "=" * (-len(payload) % 4)
    return base64.urlsafe_b64decode(padded.encode()).decode()


def make_token() -> str:
    expire = str(int(time.time()) + TTL_SECONDS)
    payload = _b64encode(expire)
    return payload + "." + _sign(payload)


def verify_token(token: Optional[str]) -> bool:
    if not token or "." not in token:
        return False
    token = token.strip('"')  # 兼容旧版被加引号的 Cookie
    payload, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(_sign(payload), sig):
        return False
    try:
        expire = int(_b64decode(payload))
    except Exception:
        return False
    return time.time() < expire


def is_logged_in(request: Request) -> bool:
    return verify_token(request.cookies.get(COOKIE_NAME))


def require_login(request: Request) -> None:
    if not is_logged_in(request):
        raise HTTPException(status_code=401, detail="未登录")
