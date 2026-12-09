"""向平台通知中心推送通知 / 事件（供定时任务 / 分析脚本调用）。

复用现有登录接口，不新增公开 API，不需要改动鉴权配置。

用法:
    # 普通站内消息（不推送微信）
    PORTAL_PASSWORD=xxx python tools/notify.py "系统告警" "磁盘使用率 90%" 系统

    # 事件通知（写库 + 可选微信推送 + 5分钟去重）
    PORTAL_PASSWORD=xxx python tools/notify.py --event board_generated \
        "持仓看板已生成" "2026-12-09 看板正文" --dedup-key 2026-12-09 --push

环境变量:
    PORTAL_BASE_URL  门户后端地址，默认 http://127.0.0.1:8091
    PORTAL_PASSWORD  门户登录密码（必需）
    PUSH_ENABLED     0=关闭微信推送（由服务端读取，本脚本不判断）
"""
import json
import os
import sys
from http.cookiejar import CookieJar
from urllib.request import Request, build_opener, HTTPCookieProcessor


def main() -> int:
    args = sys.argv[1:]
    event_type = ""
    dedup_key = ""
    do_push = False

    # 解析可选参数
    cleaned = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--event" and i + 1 < len(args):
            event_type, i = args[i + 1], i + 2
            continue
        if a == "--dedup-key" and i + 1 < len(args):
            dedup_key, i = args[i + 1], i + 2
            continue
        if a == "--push":
            do_push, i = True, i + 1
            continue
        cleaned.append(a)
        i += 1

    if len(cleaned) < 2:
        print("用法: notify.py [--event TYPE] [--dedup-key KEY] [--push] <标题> <内容> [分类]")
        return 2

    title, body = cleaned[0], cleaned[1]
    category = cleaned[2] if len(cleaned) > 2 else "系统"
    base = os.environ.get("PORTAL_BASE_URL", "http://127.0.0.1:8091").rstrip("/")
    password = os.environ.get("PORTAL_PASSWORD", "")
    if not password:
        print("缺少 PORTAL_PASSWORD 环境变量")
        return 2

    opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def post(path: str, payload: dict) -> dict:
        req = Request(
            base + path,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with opener.open(req, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))

    post("/portal/api/login", {"password": password})
    if event_type:
        result = post("/portal/api/events/emit", {
            "event_type": event_type,
            "title": title,
            "body": body,
            "dedup_key": dedup_key,
            "push": do_push,
        })
        if result.get("dedup_hit"):
            print("事件去重命中，跳过:", title)
        elif result.get("pushed"):
            print("事件已发布并推送:", title)
        else:
            print("事件已发布（未推送）:", title)
    else:
        post("/portal/api/messages", {
            "title": title,
            "body": body,
            "category": category,
        })
        print("已发布通知:", title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
