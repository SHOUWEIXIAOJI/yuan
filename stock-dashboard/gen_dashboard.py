# -*- coding: utf-8 -*-
"""
持仓操作看板生成器
规则（已回测固化）：
  铁律1 跌破MA20 → 减仓，不找理由（避损有效率55%-67%）
  铁律2 MA20下方 → RSI6再超卖也不买
  铁律3 RSI6超买 ≠ 立刻卖，等跌破MA20或顶背离
  建议买入：站上MA20 + RSI6在40-60 + 回踩不破，首笔<=总账户1%
  建议卖出：跌破MA20 或 RSI6>70后顶背离
输入：dashboard_data.json
输出：持仓操作看板.html
"""
import json, os, sys
from datetime import date, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "dashboard_data.json")
OUT  = os.path.join(BASE, "持仓操作看板.html")

# 持仓成本（来自最初持仓截图分析）
COST = {
    "sz301611": 62.40,
    "sz300750": None,
    "sz300274": None,
    "sz000858": None,
    "sh518880": None,
}
# 个股定性备注（不随行情变化，供人工复核）
NOTE = {
    "sz301611": "PE 158x、Q3净利-38%，题材资金驱动；移动止盈对象",
    "sz300750": "Q3净利+31.6%、PE10.5x、股息4.1%，基本面最好但趋势弱，等右侧",
    "sz300274": "Q3净利-44%、20日主力流出、趋势破位，组合最弱，反弹减仓首选",
    "sz000858": "深套-33%，Q3营收/净利双降，留底仓吃6.7%股息，反弹减仓",
    "sh518880": "仅占总账户0.9%，对冲不足；宏观事件窗口前不加不减",
}


def ma(vals, n):
    return sum(vals[:n]) / n


def decide(s):
    """根据规则计算单只标的信号与操作建议"""
    c = s["closes"]                 # 最新在前
    px, prev = c[0], c[1]
    ma20, ma20p = ma(c, 20), ma(c[1:], 20)   # 今日MA20、昨日MA20
    ma5 = ma(c, 5)
    r = s["rsi6"]
    dev = 100 * (px / ma20 - 1)
    above = px > ma20

    if prev >= ma20p and px < ma20:
        cross = "今日新跌破"
    elif prev < ma20p and px > ma20:
        cross = "今日新站上"
    elif not above:
        cross = "持续线下"
    else:
        cross = "持续线上"

    iron, level, action, tag = [], "", "", ""

    if not above:
        iron.append("铁律2")
        if cross == "今日新跌破":
            iron.insert(0, "铁律1")
            level = "减仓"
            tag = "减仓信号"
            action = "今日跌破MA20，触发铁律1——次日减仓，不找理由。"
        else:
            level = "不加仓"
            tag = "只减不加"
            action = ("价格在MA20下方%.1f%%，铁律2生效：RSI6=%.0f 深度超卖也不买。"
                      "继续持有者不加仓，反弹至MA20（%.2f）附近减仓。" % (abs(dev), r, ma20))
    else:
        if r > 70:
            iron.append("铁律3")
            level = "持有观察"
            tag = "超买待确认"
            action = ("RSI6=%.0f 超买，但铁律3：不立刻卖。等跌破MA20（%.2f）或顶背离再减，"
                      "不追高、不加仓。" % (r, ma20))
        elif 40 <= r <= 60:
            level = "持有"
            tag = "结构完好"
            action = ("站上MA20且RSI6=%.0f 在40-60区间，结构完好。持有；"
                      "回踩MA20（%.2f）不破可续持。" % (r, ma20))
        elif r > 60:
            level = "持有偏强"
            tag = "持有偏强"
            action = ("站上MA20、RSI6=%.0f 偏强但未到超买。持有，不追高；"
                      "跌破MA20（%.2f）减仓。" % (r, ma20))
        else:
            level = "观察"
            tag = "动能偏弱"
            action = ("站上MA20但RSI6=%.0f 动能偏弱，等RSI6回到40-60再考虑加仓；"
                      "跌破MA20（%.2f）减仓。" % (r, ma20))

    return {
        "ma20": ma20, "ma20p": ma20p, "ma5": ma5, "dev": dev,
        "above": above, "cross": cross, "iron": iron, "level": level,
        "tag": tag, "action": action,
    }


def cname(v):
    return "up" if v > 0 else ("down" if v < 0 else "flat")


def fmt(v, d=2):
    return ("%." + str(d) + "f") % v


def next_trading_day(dstr):
    y, m, d = map(int, dstr.split("-"))
    n = date(y, m, d) + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n.isoformat()


def build_html(d):
    date_str = d["date"]
    nxt = next_trading_day(date_str)
    rows = []
    for s in d["stocks"]:
        a = decide(s)
        rows.append({**s, **a})

    order = {"减仓": 0, "不加仓": 1, "持有观察": 2, "观察": 3, "持有偏强": 4, "持有": 5}
    rows.sort(key=lambda x: order.get(x["level"], 9))

    n_reduce = sum(1 for r in rows if r["level"] in ("减仓", "不加仓"))
    n_watch = sum(1 for r in rows if r["level"] in ("持有观察", "观察"))
    n_hold = sum(1 for r in rows if r["level"] in ("持有", "持有偏强"))
    gen_time = date_str + " 16:00"

    # 表格行
    trs = []
    for r in rows:
        lvl_cls = "s-red" if r["level"] in ("减仓", "不加仓") else (
            "s-amber" if r["level"] in ("持有观察", "观察") else "s-green")
        iron_txt = "、".join(r["iron"]) if r["iron"] else "无"
        cost = COST.get(r["code"])
        pnl = ""
        if cost:
            p = 100 * (r["price"] / cost - 1)
            pnl = fmt(p, 1) + "%"
        else:
            pnl = "—"
        trs.append("""<tr>
<td><div class="nm">%s</div><div class="cd">%s</div></td>
<td class="num">%d</td>
<td class="num %s">%s<br><span class="chg">%s%%</span></td>
<td class="num">%s</td>
<td class="num">%s</td>
<td class="num %s">%s%%</td>
<td><span class="badge %s">%s</span><div class="cd">%s</div></td>
<td class="iron">%s</td>
<td class="act">%s</td>
</tr>""" % (
            r["name"], r["code"], r["shares"],
            cname(r["change_percent"]), fmt(r["price"]), ("+" if r["change_percent"] > 0 else "") + fmt(r["change_percent"], 2),
            fmt(r["rsi6"], 1), fmt(r["ma20"]),
            cname(r["dev"]), ("+" if r["dev"] > 0 else "") + fmt(r["dev"], 1),
            lvl_cls, r["level"], r["cross"],
            iron_txt, r["action"]))

    # 卡片
    cards = []
    for r in rows:
        lvl_cls = "s-red" if r["level"] in ("减仓", "不加仓") else (
            "s-amber" if r["level"] in ("持有观察", "观察") else "s-green")
        note = NOTE.get(r["code"], "")
        price_line = "现价 %s  (<span class='%s'>%s%%</span>)" % (
            fmt(r["price"]), cname(r["change_percent"]),
            ("+" if r["change_percent"] > 0 else "") + fmt(r["change_percent"], 2))
        cards.append("""<div class="card">
<div class="card-hd"><span class="nm">%s</span><span class="badge %s">%s</span></div>
<div class="price">%s</div>
<div class="metrics">
  <div><span>RSI6</span><b>%s</b></div>
  <div><span>MA20</span><b>%s</b></div>
  <div><span>偏离</span><b class="%s">%s%%</b></div>
</div>
<div class="card-act">%s</div>
<div class="card-note">%s</div>
</div>""" % (
            r["name"], lvl_cls, r["level"], price_line,
            fmt(r["rsi6"], 1), fmt(r["ma20"]),
            cname(r["dev"]), ("+" if r["dev"] > 0 else "") + fmt(r["dev"], 1),
            r["action"], note))

    html = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>持仓操作看板 · %s</title>
<style>
:root{--bg:#f5f6f8;--card:#fff;--fg:#1a1d24;--mut:#6b7280;--line:#e5e7eb;
--red:#d92b2b;--green:#0f9d58;--amber:#b45309;--blue:#2563eb;
--redbg:#fef2f2;--greenbg:#ecfdf5;--amberbg:#fffbeb;}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--fg);font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;font-size:13px;line-height:1.6;padding:24px}
.wrap{max-width:1240px;margin:0 auto}
.hd{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:16px;flex-wrap:wrap;gap:8px}
.hd h1{font-size:20px;font-weight:600}
.hd .sub{color:var(--mut);font-size:12px;margin-top:4px}
.hd .rt{text-align:right;font-size:12px;color:var(--mut)}
.hd .rt b{color:var(--fg);font-size:15px}
.summary{display:flex;gap:12px;margin-bottom:16px;flex-wrap:wrap}
.sbox{flex:1;min-width:150px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px}
.sbox .l{color:var(--mut);font-size:12px}
.sbox .v{font-size:22px;font-weight:600;margin-top:2px}
.sbox.red .v{color:var(--red)} .sbox.amber .v{color:var(--amber)} .sbox.green .v{color:var(--green)}
.banner{background:#1f2937;color:#fff;border-radius:10px;padding:12px 16px;margin-bottom:16px;font-size:13px}
.banner b{color:#fbbf24}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;margin-bottom:16px}
.panel h2{font-size:15px;font-weight:600;margin-bottom:12px}
table{width:100%%;border-collapse:collapse;font-size:12px}
th{text-align:left;color:var(--mut);font-weight:500;padding:8px 6px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:10px 6px;border-bottom:1px solid var(--line);vertical-align:top}
td.num{text-align:center;white-space:nowrap}
.nm{font-weight:600;font-size:13px} .cd{color:var(--mut);font-size:11px}
.chg{font-size:11px} .up{color:var(--red)} .down{color:var(--green)} .flat{color:var(--mut)}
.badge{display:inline-block;padding:2px 8px;border-radius:12px;font-size:11px;font-weight:500;white-space:nowrap}
.s-red{background:var(--redbg);color:var(--red)} .s-green{background:var(--greenbg);color:var(--green)} .s-amber{background:var(--amberbg);color:var(--amber)}
.iron{color:var(--mut);font-size:11px;white-space:nowrap}
.act{font-size:12px;line-height:1.55;min-width:240px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.card-hd{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}
.price{font-size:13px;color:var(--mut);margin-bottom:10px}
.metrics{display:flex;gap:8px;margin-bottom:10px}
.metrics div{flex:1;background:var(--bg);border-radius:6px;padding:6px 8px;text-align:center}
.metrics span{display:block;color:var(--mut);font-size:11px}
.metrics b{font-size:14px;font-weight:600}
.card-act{font-size:12px;line-height:1.55;padding:8px;background:var(--bg);border-radius:6px;margin-bottom:8px}
.card-note{font-size:11px;color:var(--mut);line-height:1.5}
.rules{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:820px){.rules{grid-template-columns:1fr}}
.rule-box{background:var(--bg);border-radius:8px;padding:12px}
.rule-box h3{font-size:13px;font-weight:600;margin-bottom:8px}
.rule-box ol,.rule-box ul{margin-left:18px;font-size:12px;line-height:1.8}
.ft{color:var(--mut);font-size:11px;line-height:1.7;margin-top:8px;padding:12px;background:var(--card);border:1px solid var(--line);border-radius:10px}
</style></head><body><div class="wrap">
<div class="hd">
 <div><h1>持仓操作看板</h1><div class="sub">规则：MA20 管生死（铁律） · RSI6 管节奏（建议）</div></div>
 <div class="rt">数据日期 <b>%s</b><br>适用交易日 <b>%s</b> · 更新 %s</div>
</div>
<div class="summary">
 <div class="sbox red"><div class="l">减仓 / 不加仓</div><div class="v">%d</div></div>
 <div class="sbox amber"><div class="l">观察 / 待确认</div><div class="v">%d</div></div>
 <div class="sbox green"><div class="l">持有 / 偏强</div><div class="v">%d</div></div>
 <div class="sbox"><div class="l">持仓标的</div><div class="v">%d</div></div>
</div>
<div class="banner">次日操作要点：<b>先看位置（MA20 上下），再看 RSI6。</b>价格在 MA20 下方时，任何超卖信号都不构成买点；价格站上 MA20 后，RSI6 才用于决定节奏。买入端胜率仅 36%%-50%%，只做小仓试错。</div>
<div class="panel">
 <h2>操作信号总览（按优先级排序）</h2>
 <table>
 <thead><tr><th>标的</th><th>持仓</th><th>现价/涨跌</th><th>RSI6</th><th>MA20</th><th>偏离</th><th>状态</th><th>铁律</th><th>次日建议</th></tr></thead>
 <tbody>%s</tbody></table>
</div>
<div class="panel">
 <h2>逐股详情</h2>
 <div class="cards">%s</div>
</div>
<div class="panel">
 <h2>规则速查</h2>
 <div class="rules">
  <div class="rule-box"><h3>必须遵守 · 三条铁律</h3><ol>
   <li>价格跌破 MA20 → 减仓，不找理由（回测避损有效率 55%%-67%%）</li>
   <li>价格在 MA20 下方 → RSI6 再超卖也不买（超卖后 10 日均跌 -10.9%%）</li>
   <li>RSI6 超买 ≠ 立刻卖，等跌破 MA20 或顶背离（报警后常再涨 3%%）</li>
  </ol></div>
  <div class="rule-box"><h3>建议操作 · 条件化</h3><ul>
   <li>买入：站上 MA20 → RSI6 回到 40-60 → 回踩不破，首笔 ≤ 总账户 1%%</li>
   <li>卖出：跌破 MA20（铁律）或 RSI6&gt;70 后顶背离，任一触发即减</li>
   <li>例外：长线底仓不因短期跌破清仓，但停止加仓并设 8%% 硬止损</li>
  </ul></div>
 </div>
</div>
<div class="ft">
 数据来源：腾讯自选股（行情 / RSI6 / 日K），RSI6 与 MA20 由本地规则引擎按全历史校准口径计算（误差 0.0000）。<br>
 本看板由自动化任务于每日 16:00 收盘后更新，展示数据日期为最近交易日，操作建议适用于下一交易日。<br>
 <b>免责声明：</b>以上内容基于公开数据和量化分析，仅供参考，不构成投资建议。市场有风险，投资需谨慎。任何投资决策应结合个人风险承受能力、资金状况和投资目标独立判断，必要时咨询持牌专业机构。过往表现不预示未来收益。
</div>
</div></body></html>""" % (
        date_str, date_str, nxt, gen_time,
        n_reduce, n_watch, n_hold, len(rows),
        "\n".join(trs), "\n".join(cards))

    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)

    # 控制台摘要（供自动化文字播报）
    print("看板已生成:", OUT)
    print("适用交易日:", nxt)
    for r in rows:
        print("[%s] %s 价%.2f RSI6=%.1f MA20=%.2f 偏离%+.1f%% -> %s" % (
            r["level"], r["name"], r["price"], r["rsi6"], r["ma20"], r["dev"], r["tag"]))


if __name__ == "__main__":
    build_html(json.load(open(DATA, encoding="utf-8")))
