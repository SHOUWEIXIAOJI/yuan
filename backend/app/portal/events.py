"""统一事件通知服务 — 平台内部状态变化的事实来源。

流程（PRD v1.1 U1）：
    事件源（分析/看板/评论/系统）
      → 5 分钟去重判定
      → 写入 portal_messages（权威记录）
      → 微信推送（可选，失败只记日志不阻塞）
      → 用户查看 → 标记已读

事件类型枚举：
    analysis_done    数据分析完成
    board_generated  持仓看板生成
    blog_comment     博客新评论
    system_alert     系统告警 / 恢复

去重键：event_type + dedup_key（5 分钟窗口内重复触发只写一条）。
去重状态存 SQLite，与 portal_messages.db 同库不同表，重启不丢。

用法：
    from app.portal.events import emit, EVENT_TYPES
    result = emit("board_generated", "看板已生成", "正文", dedup_key="2026-12-09")
    # result: {"written": bool, "dedup_hit": bool, "pushed": bool, "push_detail": str, "message": {...}}
"""
import logging
import os
import sqlite3
from datetime import datetime, timedelta

from app.portal import store
from app.portal.push import send as push_send

logger = logging.getLogger(__name__)

EVENT_TYPES = {
    "analysis_done": "分析结果",
    "board_generated": "看板生成",
    "blog_comment": "博客动态",
    "system_alert": "系统告警",
}

DEDUP_WINDOW_MINUTES = 5

# 深度链接：事件点击后跳转的页面（供前端将来扩展，写入 body 末尾纯粹留痕）
EVENT_PAGES = {
    "analysis_done": "/dashboard/",
    "board_generated": "/stock/",
    "blog_comment": "/blog/",
    "system_alert": "/messages/",
}


def _dedup_db_path() -> str:
    return store.DB_PATH


def _init_dedup_table() -> None:
    with sqlite3.connect(_dedup_db_path()) as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS portal_event_dedup (
                dedup_key TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


_init_dedup_table()


def _is_duplicate(dedup_key: str) -> bool:
    cutoff = (datetime.now() - timedelta(minutes=DEDUP_WINDOW_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(_dedup_db_path()) as c:
        row = c.execute(
            "SELECT created_at FROM portal_event_dedup WHERE dedup_key=?", (dedup_key,)
        ).fetchone()
    if not row:
        return False
    return row[0] >= cutoff


def _mark(dedup_key: str, event_type: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(_dedup_db_path()) as c:
        c.execute(
            "INSERT OR REPLACE INTO portal_event_dedup (dedup_key,event_type,created_at) VALUES (?,?,?)",
            (dedup_key, event_type, now),
        )
        # 顺手清理过期记录，避免表无限增长
        cutoff = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        c.execute("DELETE FROM portal_event_dedup WHERE created_at < ?", (cutoff,))


def emit(
    event_type: str,
    title: str,
    body: str = "",
    dedup_key: str = "",
    push: bool = True,
    message_category: str = None,
) -> dict:
    """.emit 一个平台事件。

    :param event_type: EVENT_TYPES 中的枚举值
    :param title: 消息标题
    :param body: 消息正文（同时作为微信推送正文）
    :param dedup_key: 去重键；空则按 事件类型+标题+正文 生成
    :param push: 是否尝试微信推送（站内消息始终写入）
    :param message_category: 覆盖消息分类（默认按事件类型映射）
    """
    if event_type not in EVENT_TYPES:
        raise ValueError("未知事件类型: %s（可用: %s）" % (event_type, ", ".join(EVENT_TYPES)))

    key = dedup_key or "%s|%s|%s" % (event_type, title, body)
    if _is_duplicate(key):
        logger.info("[Event] 去重命中，跳过: type=%s key=%s", event_type, key)
        return {"written": False, "dedup_hit": True, "pushed": False,
                "push_detail": "去重跳过", "message": None}

    category = message_category or EVENT_TYPES[event_type]
    msg = store.create_message(title=title, body=body, category=category)
    _mark(key, event_type)
    logger.info("[Event] 已写入: type=%s id=%s title=%s", event_type, msg.get("id"), title)

    pushed, detail = False, "未尝试"
    if push:
        pushed, detail = push_send(title, body)
        logger.info("[Event] 推送结果: type=%s success=%s detail=%s",
                    event_type, pushed, detail)

    return {"written": True, "dedup_hit": False, "pushed": pushed,
            "push_detail": detail, "message": msg}
