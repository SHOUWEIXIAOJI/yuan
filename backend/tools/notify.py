"""向平台通知中心推送一条通知（供定时任务 / 分析脚本调用）。

复用现有登录接口，不新增公开 API，不需要改动鉴权配置。

用法:
    PORTAL_PASSWORD=xxx python tools/notify.py "系统告警" "磁盘使用率 90%" 系统

环境变量:
    PORTAL_BASE_URL  门户后端地址，默认 http://127.0.0.1:8091
    PORTAL_PASSWORD  门户登录密码（必需）
"""
import json
import os
import sys
from http.cookiejar import CookieJar
from urllib.request import Request, build_opener, HTTPCookieProcessor


def main() -> int:
    if len(sys.argv) < 3:
        print("用法: notify.py <标题> <内容> [分类]")
        return 2

    title, body = sys.argv[1], sys.argv[2]
    category = sys.argv[3] if len(sys.argv) > 3 else "系统"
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
        with opener.open(req, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    post("/portal/api/login", {"password": password})
    post("/portal/api/messages", {
        "title": title,
        "body": body,
        "category": category,
    })
    print("已发布通知:", title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
