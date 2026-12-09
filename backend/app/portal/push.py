"""统一推送模块 — 个人微信 / PushPlus，凭证走环境变量，失败不阻塞主流程。

设计原则（PRD v1.1 S1）：
  - token / sendkey / webhook 只从环境变量读取，禁止写入脚本、仓库、日志
  - PUSH_ENABLED=0 时只写站内、不推送（替代已砍掉的 FR-05 设置页）
  - 单次超时 15 秒，最多重试 1 次
  - 任何失败都只记日志，不向上抛异常

支持后端：
  pushplus   : https://www.pushplus.plus/send   环境变量 PUSHPLUS_TOKEN
  serverchan : https://sctapi.ftqq.com/<key>.send 环境变量 SERVERCHAN_SENDKEY
  wecom      : 企业微信群机器人（备用）            环境变量 WECOM_WEBHOOK_KEY

用法：
  from app.portal.push import send, push_enabled, redact
  ok, detail = send("标题", "正文")
"""
import json
import logging
import os
import re
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

TIMEOUT = 15
MAX_RETRY = 1

# 日志脱敏：这些片段一律打 ***
_SECRET_PATTERNS = (
    re.compile(r"(token[=:]\s*)[^&\s\"']+", re.I),
    re.compile(r"(sendkey[=:]\s*)[^&\s\"']+", re.I),
    re.compile(r"(key[=:]\s*)[^&\s\"']+", re.I),
    re.compile(r"(password[=:]\s*)[^&\s\"']+", re.I),
    re.compile(r"([A-Za-z0-9]{20,})"),  # 长串凭证兜底
)


def redact(text: str) -> str:
    """日志输出前脱敏，避免把 token / 密码写进日志文件。"""
    s = str(text)
    for pattern in _SECRET_PATTERNS:
        s = pattern.sub(lambda m: (m.group(1) if m.lastindex else "") + "***", s)
    return s


def push_enabled() -> bool:
    """PUSH_ENABLED=0 关闭推送；默认开启。"""
    return os.environ.get("PUSH_ENABLED", "1").strip() not in ("0", "false", "False")


def current_backend() -> str:
    return os.environ.get("PUSH_BACKEND", "pushplus").strip().lower()


def _post(url: str, payload: dict, form: bool = False) -> str:
    if form:
        body = urllib.parse.urlencode(payload).encode("utf-8")
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
    else:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", "replace")


def _send_once(title: str, content: str, backend: str) -> str:
    if backend == "pushplus":
        token = os.environ.get("PUSHPLUS_TOKEN", "")
        if not token:
            raise RuntimeError("缺少 PUSHPLUS_TOKEN 环境变量")
        resp = _post(
            "https://www.pushplus.plus/send",
            {"token": token, "title": title, "content": content, "template": "txt"},
        )
        data = json.loads(resp)
        if data.get("code") != 200:
            raise RuntimeError("PushPlus 返回: %s" % redact(resp))
        return "pushplus ok"

    if backend == "serverchan":
        key = os.environ.get("SERVERCHAN_SENDKEY", "")
        if not key:
            raise RuntimeError("缺少 SERVERCHAN_SENDKEY 环境变量")
        resp = _post(
            "https://sctapi.ftqq.com/%s.send" % key,
            {"title": title, "desp": content},
            form=True,
        )
        data = json.loads(resp)
        if data.get("code") != 0:
            raise RuntimeError("Server酱返回: %s" % redact(resp))
        return "serverchan ok"

    if backend == "wecom":
        key = os.environ.get("WECOM_WEBHOOK_KEY", "")
        if not key:
            raise RuntimeError("缺少 WECOM_WEBHOOK_KEY 环境变量")
        resp = _post(
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=" + key,
            {"msgtype": "text", "text": {"content": title + "\n" + content}},
        )
        data = json.loads(resp)
        if data.get("errcode") != 0:
            raise RuntimeError("企业微信机器人返回: %s" % redact(resp))
        return "wecom ok"

    raise RuntimeError("未知推送后端: %s" % backend)


def send(title: str, content: str, backend: str = None) -> tuple:
    """推送消息。返回 (success: bool, detail: str)。永不抛异常。"""
    if not push_enabled():
        return True, "推送已关闭(PUSH_ENABLED=0)"

    backend = backend or current_backend()
    last_err = ""
    for attempt in range(MAX_RETRY + 1):
        try:
            detail = _send_once(title, content, backend)
            logger.info("[Push] 推送成功 backend=%s title=%s", backend, redact(title))
            return True, detail
        except Exception as e:
            last_err = "%s: %s" % (type(e).__name__, redact(str(e)))
            logger.warning("[Push] 推送失败 attempt=%d/%d %s",
                           attempt + 1, MAX_RETRY + 1, last_err)
    return False, last_err
