#!/bin/sh
# The demo proxy. A small budget on purpose, so a visitor can reach the line in a
# few clicks. It restarts two minutes after someone reaches it, and on the hour, so
# the next visitor finds a fresh budget. It also restarts within seconds if the
# process dies, so a judge never meets a dead port.
#
# The order comes from timing the button's own prompt on 30 December. DeepSeek gave ten
# whole answers out of ten, eight in 4 to 12 seconds and two in 42 and 51, with words on
# the page within about 6. The vendor turns free accounts away when a model is full, so the
# next route is a small model on this machine, which is never full. Its other two models
# are left out. MiniMax-M2.7 was still thinking when cut at 45 and 100 seconds. GLM-5.3
# got in once and sent nothing for 40, and a silent call is charged its whole hold.
#
# A vendor that starts and then writes nothing for 15 seconds is cut, so a visitor is not
# left looking at half an answer. A reply that is still being written may take 180.
HOME_DIR="${VILTRUM_HOME:-/home/boxd}"
CODE_DIR="${VILTRUM_CODE:-$HOME_DIR/vil}"
REFILL="${REFILL:-120}"
TICK="${TICK:-5}"
PORT="${PORT:-8080}"
set -a
. "$HOME_DIR/upstream.env"
set +a
cd "$CODE_DIR" || exit 1
echo $$ > "$HOME_DIR/supervise.pid"

FIRST_MODEL="${FIRST_MODEL:-deepseek-ai/DeepSeek-V4-Flash-0731}"
LOCAL_MODEL="${LOCAL_MODEL:-qwen2.5:1.5b}"
LOCAL_URL="${LOCAL_URL:-http://127.0.0.1:11434}"

while true; do
  CAP_TOKENS=2500 \
  LEDGER_PATH="$HOME_DIR/demo-ledger.jsonl" \
  PORT="$PORT" \
  HOST_ADDR=127.0.0.1 \
  UPSTREAM="$DAHL_BASE" \
  API_KEY="$DAHL_KEY" \
  DEFAULT_MODEL="$FIRST_MODEL" \
  FIRST_TIMEOUT=15 \
  UPSTREAM_TIMEOUT=15 \
  REPLY_TIMEOUT=180 \
  FALLBACKS='[{"url":"'"$LOCAL_URL"'","model":"'"$LOCAL_MODEL"'","timeout":90}]' \
  PRICES_JSON='{"MiniMaxAI/MiniMax-M2.7":[0.30,1.20]}' \
  MODEL_MAP='{"claude-sonnet-4-5":"'"$FIRST_MODEL"'","claude-3-5-sonnet-20241022":"'"$FIRST_MODEL"'"}' \
  python3 proxy.py >> "$HOME_DIR/proxy.log" 2>&1 &
  PID=$!

  up=0; line=0
  while [ "$up" -lt 3600 ]; do
    sleep "$TICK"
    kill -0 "$PID" 2>/dev/null || break
    up=$((up + TICK))
    if [ "$line" -gt 0 ]; then
      line=$((line + TICK))
      [ "$line" -gt "$REFILL" ] && break
    elif ! curl -s -m 3 "http://127.0.0.1:$PORT/state" | grep -q '"refused": 0,'; then
      line=1
    fi
  done

  kill "$PID" 2>/dev/null
  wait "$PID" 2>/dev/null
  echo "restart at $(date -u +%FT%TZ): fresh budget, ledger kept" >> "$HOME_DIR/proxy.log"
done
