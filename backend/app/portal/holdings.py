"""持仓配置读写（需求 F-04-01）。

配置文件路径由 PORTAL_HOLDINGS_FILE 指定；缺省时按“backend 上两级/stock-dashboard/holdings.json”
推断，兼容本地与线上目录结构。写入采用临时文件 + os.replace，避免定时任务读到半截文件。
"""
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

CODE_RE = re.compile(r"^(sh|sz)\d{6}$", re.I)
MAX_ITEMS = 30


def holdings_path() -> Path:
    env = os.environ.get("PORTAL_HOLDINGS_FILE")
    if env:
        return Path(env)
    backend = Path(__file__).resolve().parents[2]  # .../portal-platform/backend
    return backend.parent.parent / "stock-dashboard" / "holdings.json"


def is_etf(code: str) -> bool:
    c = code.lower()
    return c.startswith(("sh51", "sh56", "sh58", "sz15", "sz16"))


def normalize(items):
    """校验并规范化持仓列表；返回 (clean, error)。"""
    if not isinstance(items, list):
        return None, "持仓列表格式错误"
    if len(items) > MAX_ITEMS:
        return None, "最多支持 %d 只标的" % MAX_ITEMS
    clean, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            return None, "存在无效的持仓条目"
        code = str(it.get("code", "")).strip().lower()
        name = str(it.get("name", "")).strip()
        if not CODE_RE.match(code):
            return None, "代码格式错误：%s（应为 sh/sz + 6 位数字）" % (code or "空")
        if not name or len(name) > 40:
            return None, "名称不能为空且不超过 40 字：%s" % code
        try:
            shares = int(it.get("shares"))
        except (TypeError, ValueError):
            return None, "股数必须为整数：%s" % code
        if shares <= 0 or shares > 10_000_000:
            return None, "股数须在 1 ~ 10000000 之间：%s" % code
        if code in seen:
            return None, "重复持仓：%s" % code
        seen.add(code)
        clean.append({
            "code": code,
            "name": name,
            "shares": shares,
            "fq": "" if is_etf(code) else "qfq",
        })
    return clean, None


def read():
    path = holdings_path()
    if not path.exists():
        return {"updated": "", "stocks": []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return {"updated": str(cfg.get("updated", "")), "stocks": cfg.get("stocks") or []}
    except Exception:
        return {"updated": "", "stocks": []}


def write(items):
    clean, err = normalize(items)
    if err:
        raise ValueError(err)
    path = holdings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"updated": date.today().isoformat(), "stocks": clean}
    fd, tmp = tempfile.mkstemp(prefix=".holdings-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return payload
