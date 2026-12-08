"""站内消息存储 — 使用独立 SQLite 文件，不触碰看板业务库。

表 portal_messages:
  id, title, body, category, pinned, created_at, read_flag
"""
import os
import sqlite3
from typing import List, Dict, Any

from app.core.paths import get_data_dir

DB_PATH = os.path.join(str(get_data_dir()), "portal_messages.db")


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_table() -> None:
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS portal_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '通知',
                pinned INTEGER NOT NULL DEFAULT 0,
                read_flag INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
        """)
        count = c.execute("SELECT COUNT(*) FROM portal_messages").fetchone()[0]
        if count == 0:
            c.executemany(
                "INSERT INTO portal_messages (title,body,category,pinned) VALUES (?,?,?,?)",
                [
                    ("欢迎使用聚合平台", "这里是站内消息中心。数据看板、IGV 看板、博客与小游戏的更新通知都会发布在这里。", "系统", 1),
                    ("数据每天更新两次", "港口作业数据与 IGV 桥时效率数据由管理员在网页端手动上传，建议每天上午、下午各更新一次。", "公告", 0),
                ],
            )


def list_messages(limit: int = 50) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM portal_messages ORDER BY pinned DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def unread_count() -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM portal_messages WHERE read_flag=0").fetchone()[0]


def create_message(title: str, body: str, category: str = "通知") -> Dict[str, Any]:
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO portal_messages (title,body,category) VALUES (?,?,?)",
            (title, body, category),
        )
        return dict(c.execute("SELECT * FROM portal_messages WHERE id=?", (cur.lastrowid,)).fetchone())


def mark_read(message_id: int) -> None:
    with _conn() as c:
        c.execute("UPDATE portal_messages SET read_flag=1 WHERE id=?", (message_id,))


def mark_all_read() -> None:
    with _conn() as c:
        c.execute("UPDATE portal_messages SET read_flag=1")


def delete_message(message_id: int) -> None:
    with _conn() as c:
        c.execute("DELETE FROM portal_messages WHERE id=?", (message_id,))
