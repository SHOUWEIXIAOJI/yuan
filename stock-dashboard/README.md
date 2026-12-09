# 持仓操作看板（服务器端定时任务）

每交易日 16:05 由 systemd timer 自动运行，拉取行情 → 跑规则引擎 → 生成次日操作建议看板。

## 规则（已回测固化）

- **铁律1**：价格跌破 MA20 → 减仓，不找理由（回测避损有效率 55%-67%）
- **铁律2**：价格在 MA20 下方 → RSI6 再超卖也不买
- **铁律3**：RSI6 超买 ≠ 立刻卖，等跌破 MA20 或顶背离
- 建议买入：站上 MA20 + RSI6 在 40-60 + 回踩不破，首笔 ≤ 总账户 1%
- 建议卖出：跌破 MA20 或 RSI6>70 后顶背离

一句话：**MA20 管生死（铁律），RSI6 管节奏（建议）**。

## 数据源与口径

- 接口：腾讯财经 `web.ifzq.gtimg.cn`（与原自选股 MCP 同源）
  - 东方财富 `push2his` 在云服务器 IP 段被限流，故不用
- 复权：股票用前复权 `qfq`，ETF 用不复权；与原 MCP 口径一致
- RSI6：Wilder 平滑，取 120 根历史收敛（2026-12-09  five 只标的与原 MCP 值逐位一致）
- closes：最近 21 个交易日，最新在前，供规则引擎算 MA20 / 昨日 MA20

## 文件说明

| 文件 | 作用 |
|---|---|
| `fetch_data.py` | 拉行情与日K，算 RSI6，写 `dashboard_data.json`（失败重试，不用旧数据冒充） |
| `gen_dashboard.py` | 规则引擎，读 JSON 生成 `持仓操作看板.html` |
| `run_daily.sh` | 一键串联：交易日判断 → 拉数据 → 校验日期 → 生成看板；日志写 `run.log` |
| `stock-dashboard.service` | systemd oneshot 单元 |
| `stock-dashboard.timer` | 每交易日 16:05（Asia/Shanghai）触发 |

`dashboard_data.json`、生成的 HTML、`run.log` 为运行时产物，不入库。

## 服务器部署

```bash
# 目录与属主
sudo mkdir -p /www/wwwroot/stock-dashboard
sudo cp *.py *.sh /www/wwwroot/stock-dashboard/
sudo chown -R www:www /www/wwwroot/stock-dashboard
sudo chmod +x /www/wwwroot/stock-dashboard/run_daily.sh

# 注册定时任务
sudo cp stock-dashboard.service stock-dashboard.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now stock-dashboard.timer

# 手动验证
sudo -u www bash /www/wwwroot/stock-dashboard/run_daily.sh
tail -f /www/wwwroot/stock-dashboard/run.log
```

## 平台接入

门户 `/stock/` 路由读取 `/www/wwwroot/stock-dashboard/持仓操作看板.html`，
通过环境变量 `PORTAL_STOCK_BOARD` 可改路径；该路由已纳入全局登录鉴权。

> 免责声明：以上规则基于历史数据回测，仅供参考，不构成投资建议。市场有风险，投资需谨慎。
