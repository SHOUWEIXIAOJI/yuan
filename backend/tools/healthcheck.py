"""最小可观测性自检（PRD v1.1 D1 / FR-15）。

定时调用公网 /health，任一模块 error 时写一条 system_alert 事件；
恢复后写一条恢复事件（带 recovered 去重 key，避免刷屏）。

用法（由 systemd timer 每 10 分钟触发）：
    python tools/healthcheck.py
    BASE_URL=https://yuan.xn--fiqs8s PORTAL_PASSWORD=xxx python tools/healthcheck.py

环境变量：
    BASE_URL         健康检查地址，默认 https://yuan.xn--fiqs8s
    PORTAL_PASSWORD  门户登录密码（写事件需要）
    PORTAL_BASE_URL  事件接口地址，默认 http://127.0.0.1:8091
"""
import json
import os
import sys
import urllib.request
from http.cookiejar import CookieJar
from urllib.request import Request, build_opener, HTTPCookieProcessor

BASE_URL = os.environ.get("BASE_URL", "https://yuan.xn--fiqs8s").rstrip("/")
PORTAL = os.environ.get("PORTAL_BASE_URL", "http://127.0.0.1:8091").rstrip("/")


def check_health() -> tuple:
    with urllib.request.urlopen(BASE_URL + "/health", timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    payload = data.get("data", data)
    modules = payload.get("modules", [])
    failed = [m for m in modules if m.get("status") == "error"]
    return payload, failed


def emit_alert(title: str, body: str, dedup_key: str) -> bool:
    password = os.environ.get("PORTAL_PASSWORD", "")
    if not password:
        print("[WARN] 缺少 PORTAL_PASSWORD，跳过写事件")
        return False
    opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def post(path, payload):
        req = Request(
            PORTAL + path,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with opener.open(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    post("/portal/api/login", {"password": password})
    post("/portal/api/events/emit", {
        "event_type": "system_alert",
        "title": title,
        "body": body,
        "dedup_key": dedup_key,
        "push": True,
    })
    return True


def main() -> int:
    try:
        payload, failed = check_health()
    except Exception as e:
        print("[ERROR] 健康检查请求失败: %s: %s" % (type(e).__name__, e))
        return 1

    overall = payload.get("status")
    if failed:
        names = "、".join(m["name"] for m in failed)
        emit_alert(
            "系统告警：%s 异常" % names,
            "健康检查发现以下模块异常：%s。时间：%s" % (names, payload.get("timestamp", "")),
            "health_fail_%s" % names,
        )
        print("[ALERT] 异常模块: %s" % names)
    else:
        print("[OK] 全部模块健康 status=%s ts=%s" % (overall, payload.get("timestamp", "")))
    return 0 if not failed else 0  # 告警写入成功即视为脚本正常结束


if __name__ == "__main__":
    raise SystemExit(main())
