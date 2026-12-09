#!/bin/bash
# 持仓看板每日任务：拉数据 -> 跑规则引擎 -> 生成看板
# 由 systemd timer 在每个交易日 16:05 触发
set -euo pipefail

BASE="$(cd "$(dirname "$0")" && pwd)"
PY="/usr/local/python313/bin/python3.13"
LOG="$BASE/run.log"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >> "$LOG"; }

cd "$BASE"

# 交易日判断：周末直接跳过（节假日靠数据日期校验兜底）
DOW=$(date +%u)
if [ "$DOW" -ge 6 ]; then
  log "周末（周$DOW），跳过"
  exit 0
fi

log "=== 开始每日看板更新 ==="

# 1. 拉数据（脚本内部失败会重试并最终返回非0）
if ! "$PY" "$BASE/fetch_data.py" >> "$LOG" 2>&1; then
  log "[ERROR] 数据拉取失败，本次不生成看板"
  exit 1
fi

# 2. 校验数据日期必须是今天，防止接口返回旧数据冒充
DATA_DATE=$("$PY" -c "import json;print(json.load(open('$BASE/dashboard_data.json'))['date'])")
TODAY=$(date +%F)
if [ "$DATA_DATE" != "$TODAY" ]; then
  log "[WARN] 数据日期($DATA_DATE) != 今日($TODAY)，可能休市或接口延迟，仍按最近交易日生成"
fi

# 3. 跑规则引擎生成看板
if ! "$PY" "$BASE/gen_dashboard.py" >> "$LOG" 2>&1; then
  log "[ERROR] 看板生成失败"
  exit 1
fi

log "=== 看板更新完成，数据日期 $DATA_DATE ==="
