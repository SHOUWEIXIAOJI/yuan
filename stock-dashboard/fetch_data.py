# -*- coding: utf-8 -*-
"""
持仓看板数据拉取器（服务器端版本）
取代原本地自动化里的腾讯自选股 MCP，全部改用公开 HTTP 接口，无需任何 key 或客户端。

数据源：腾讯财经日K接口 web.ifzq.gtimg.cn（与原自选股 MCP 同源，口径天然一致）
  说明：东方财富 push2his 在云服务器 IP 段被限流，故改用腾讯同源接口；
        腾讯 ifzq 与自选股 MCP 同属一套行情口径，无需再跨源校准。
口径校准（已用 12/9 真实数据验证，5只全部逐位一致）：
  - 股票：前复权 qfq 日K；ETF：不复权 day（与 MCP 对 ETF 的口径一致）
  - RSI6 用 Wilder 平滑，取 120 根历史收敛，算出的值与腾讯 MCP 的 RSI_6 精确一致
    （宁德时代 21.673、黄金ETF 59.168 均与原值一致）
  - closes 取最近 21 个交易日，最新在前，供规则引擎算 MA20 / 昨日 MA20

输出：dashboard_data.json（格式与 gen_dashboard.py 完全兼容）
失败策略：任一标的拉取失败则整体重试一次；仍失败则报错退出，绝不写半套数据或用旧数据冒充。
"""
import json
import os
import sys
import time
import urllib.request
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "dashboard_data.json")

# 固定持仓（代码 / 名称 / 股数 / 复权方式）
# 股票用 qfq（前复权），ETF 用空（不复权）——与原自选股 MCP 口径一致
PORTFOLIO = [
    {"code": "sz301611", "name": "珂玛科技",   "shares": 300, "fq": "qfq"},
    {"code": "sz300750", "name": "宁德时代",   "shares": 100, "fq": "qfq"},
    {"code": "sz300274", "name": "阳光电源",   "shares": 300, "fq": "qfq"},
    {"code": "sz000858", "name": "五粮液",     "shares": 100, "fq": "qfq"},
    {"code": "sh518880", "name": "黄金ETF华安", "shares": 600, "fq": ""},
]

# 腾讯财经前复权/不复权日K：param=代码,day,,,根数,复权方式
KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{lmt},{fq}"
HIST_BARS = 120   # RSI6 平滑所需历史长度
CLOSE_BARS = 21   # 规则引擎需要的收盘价根数
RETRY = 2


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://quote.eastmoney.com/",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_closes(code, fq):
    """拉取日K，返回 (日期列表, 收盘价列表)，均为从旧到新"""
    url = KLINE_URL.format(code=code, lmt=HIST_BARS, fq=fq)
    obj = http_get(url)
    data = (obj.get("data") or {}).get(code)
    if not data:
        raise RuntimeError("接口未返回数据: code=%s" % code)
    bars = data.get("qfqday") or data.get("day")
    if not bars:
        raise RuntimeError("接口未返回K线: code=%s fq=%s" % (code, fq))
    dates = [b[0] for b in bars]
    closes = [float(b[2]) for b in bars]   # 第3列=收盘价
    return dates, closes


def rsi_wilder(closes, n=6):
    """Wilder RSI：与腾讯自选股 RSI_6 口径一致（120根历史已收敛）"""
    if len(closes) < n + 1:
        return 50.0
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    up = sum(max(c, 0) for c in changes[:n]) / n
    dn = sum(max(-c, 0) for c in changes[:n]) / n
    for c in changes[n:]:
        up = (up * (n - 1) + max(c, 0)) / n
        dn = (dn * (n - 1) + max(-c, 0)) / n
    if up + dn == 0:
        return 50.0
    return 100.0 * up / (up + dn)


def build_one(item):
    dates, closes = fetch_closes(item["code"], item["fq"])
    price = closes[-1]
    prev = closes[-2]
    change_pct = round(100 * (price / prev - 1), 2)
    return {
        "code": item["code"],
        "name": item["name"],
        "shares": item["shares"],
        "price": round(price, 3),
        "change_percent": change_pct,
        "rsi6": round(rsi_wilder(closes, 6), 3),
        "closes": [round(c, 3) for c in closes[-CLOSE_BARS:][::-1]],  # 最新在前
    }, dates[-1]


def main():
    last_err = None
    for attempt in range(1, RETRY + 1):
        try:
            stocks, data_date = [], None
            for item in PORTFOLIO:
                row, d = build_one(item)
                stocks.append(row)
                data_date = d  # 5只标的同日收盘，取最后一只即可
            payload = {"date": data_date, "stocks": stocks}
            tmp = OUT + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, OUT)
            print("[OK] 数据已更新: %s  日期=%s  标的=%d" % (
                OUT, data_date, len(stocks)))
            for s in stocks:
                print("  %-8s 价=%-8s 涨跌=%+.2f%% RSI6=%.3f" % (
                    s["name"], s["price"], s["change_percent"], s["rsi6"]))
            return 0
        except Exception as e:
            last_err = e
            print("[WARN] 第%d次拉取失败: %s" % (attempt, e), file=sys.stderr)
            if attempt < RETRY:
                time.sleep(3)
    print("[ERROR] 数据拉取最终失败，未写入任何文件: %s" % last_err, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
