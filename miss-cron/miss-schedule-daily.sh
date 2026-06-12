#!/usr/bin/env bash
# 每天 10:00 由 cron 触发：在 10:00–22:00 之间随机两个时刻调用想念接口
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="${SCRIPT_DIR}/miss-cron.log"

# 12 小时窗口 = 43200 秒（10:00 起算，最晚 22:00）
MAX_OFFSET=$((12 * 60 * 60))

pick_offset() {
  echo $((RANDOM % (MAX_OFFSET + 1)))
}

format_offset() {
  local offset=$1
  local h=$((offset / 3600))
  local m=$(((offset % 3600) / 60))
  local s=$((offset % 60))
  local fire
  fire=$(date -d "+${offset} seconds" '+%H:%M:%S' 2>/dev/null || echo 'later')
  echo "${h}h ${m}m ${s}s (~${fire})"
}

OFFSET1=$(pick_offset)
OFFSET2=$(pick_offset)
TRIES=0
while [[ "$OFFSET1" -eq "$OFFSET2" ]] && [[ $TRIES -lt 50 ]]; do
  OFFSET2=$(pick_offset)
  TRIES=$((TRIES + 1))
done

echo "$(date '+%F %T') [SCHEDULE] #1 $(format_offset "$OFFSET1")" >> "$LOG_FILE"
echo "$(date '+%F %T') [SCHEDULE] #2 $(format_offset "$OFFSET2")" >> "$LOG_FILE"

nohup bash -c "sleep ${OFFSET1} && exec '${SCRIPT_DIR}/miss-click.sh'" >> "$LOG_FILE" 2>&1 &
nohup bash -c "sleep ${OFFSET2} && exec '${SCRIPT_DIR}/miss-click.sh'" >> "$LOG_FILE" 2>&1 &
