"""聚合门户 API — 登录 / 站内消息 / 运行状态。

前缀 /portal/api，与业务 API 完全隔离。
"""
import os
from typing import Optional

from fastapi import APIRouter, Request, Response, HTTPException
from fastapi.responses import JSONResponse

from app.portal import auth, store
from app.portal.auth import COOKIE_NAME

router = APIRouter(prefix="/portal/api", tags=["聚合门户"])


class LoginBody:
    def __init__(self, password: str = ""):
        self.password = password


@router.post("/login")
async def login(request: Request, body: dict):
    pwd = body.get("password", "")
    if pwd != auth.get_password():
        raise HTTPException(status_code=401, detail="密码错误")
    resp = JSONResponse({"success": True, "message": "登录成功"})
    resp.set_cookie(
        COOKIE_NAME,
        auth.make_token(),
        httponly=True,
        samesite="lax",
        max_age=auth.TTL_SECONDS,
        path="/",
    )
    return resp


@router.post("/logout")
async def logout():
    resp = JSONResponse({"success": True})
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@router.get("/session")
async def session(request: Request):
    return {"logged_in": auth.is_logged_in(request)}


@router.get("/status")
async def status(request: Request):
    """门户运行状态：各模块是否就绪 + 未读消息数（登录后才显示详情）。"""
    modules = {
        "dashboard": {"name": "数据分析平台", "path": "/dashboard/", "ready": True},
        "igv": {"name": "IGV 看板", "path": "/igv/", "ready": True},
        "blog": {"name": "博客系统", "path": os.environ.get("PORTAL_BLOG_URL", "/blog/").rstrip("/") + "/", "ready": True},
        "messages": {"name": "通知中心", "path": "/messages/", "ready": True},
        "games": {"name": "小游戏", "path": "/games/", "ready": True},
    }
    logged = auth.is_logged_in(request)
    return {
        "logged_in": logged,
        "modules": modules,
        "unread": store.unread_count() if logged else 0,
    }


@router.get("/messages")
async def messages(request: Request, limit: int = 50):
    auth.require_login(request)
    return {"items": store.list_messages(limit), "unread": store.unread_count()}


@router.post("/messages")
async def add_message(request: Request, body: dict):
    auth.require_login(request)
    title = (body.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空")
    return store.create_message(
        title=title,
        body=(body.get("body") or "").strip(),
        category=(body.get("category") or "通知").strip(),
    )


@router.post("/messages/read")
async def read_message(request: Request, body: dict):
    auth.require_login(request)
    if body.get("all"):
        store.mark_all_read()
    else:
        mid = body.get("id")
        if not isinstance(mid, int):
            raise HTTPException(status_code=400, detail="需要 id 或 all")
        store.mark_read(mid)
    return {"success": True, "unread": store.unread_count()}


@router.delete("/messages/{message_id}")
async def del_message(message_id: int, request: Request):
    auth.require_login(request)
    store.delete_message(message_id)
    return {"success": True}


@router.post("/events/emit")
async def emit_event(request: Request, body: dict):
    """内部事件写入接口（受登录保护）。

    供分析完成、看板生成、系统自检等服务端脚本回调。
    匿名调用由全局鉴权中间件拦截返回 401；站内消息始终落库，
    微信推送失败不影响主流程。
    """
    auth.require_login(request)
    from app.portal.events import EVENT_TYPES, emit as emit_event_internal

    event_type = (body.get("event_type") or "").strip()
    if event_type not in EVENT_TYPES:
        raise HTTPException(status_code=400, detail="未知事件类型，可用: %s" % ", ".join(EVENT_TYPES))
    title = (body.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空")

    result = emit_event_internal(
        event_type=event_type,
        title=title,
        body=(body.get("body") or "").strip(),
        dedup_key=(body.get("dedup_key") or "").strip(),
        push=bool(body.get("push", True)),
    )
    # 去掉 message 里的内部字段对外不必要暴露，但保留 id 便于调用方追踪
    return {"success": True, **result}


@router.get("/events/types")
async def list_event_types(request: Request):
    """列出可用事件类型（登录保护，供调试与自检脚本核对）。"""
    auth.require_login(request)
    from app.portal.events import EVENT_TYPES
    return {"types": [{"value": k, "category": v} for k, v in EVENT_TYPES.items()]}


# ---- 持仓股票手动配置（F-04-01）：当天保存，次日定时任务按新持仓生成 ----
@router.get("/stock/holdings")
async def get_holdings(request: Request):
    auth.require_login(request)
    from app.portal import holdings
    return holdings.read()


@router.put("/stock/holdings")
async def put_holdings(request: Request, body: dict):
    auth.require_login(request)
    from app.portal import holdings
    items = body.get("stocks")
    if not items:
        raise HTTPException(status_code=400, detail="持仓列表不能为空")
    try:
        payload = holdings.write(items)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"success": True, **payload,
            "message": "已保存，将于下一交易日 16:05 按新持仓生成看板"}
