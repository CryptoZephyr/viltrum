#!/bin/sh
# The demo proxy. A small budget on purpose, so a visitor can reach the line in a
# few clicks. It restarts on the hour so the budget refills, and it
# restarts within a second if the process dies, so a judge never meets a dead port.
set -a
. /home/boxd/upstream.env
set +a
cd /home/boxd/vil || exit 1
echo $$ > /home/boxd/supervise.pid

while true; do
  CAP_TOKENS=2500 \
  LEDGER_PATH=/home/boxd/demo-ledger.jsonl \
  PORT=8080 \
  UPSTREAM="$DAHL_BASE" \
  API_KEY="$DAHL_KEY" \
  DEFAULT_MODEL="$DAHL_MODEL" \
  PRICES_JSON='{"MiniMaxAI/MiniMax-M2.7":[0.30,1.20]}' \
  MODEL_MAP='{"claude-sonnet-4-5":"MiniMaxAI/MiniMax-M2.7","claude-3-5-sonnet-20241022":"MiniMaxAI/MiniMax-M2.7"}' \
  python3 proxy.py >> /home/boxd/proxy.log 2>&1 &
  PID=$!

  # sleep up to an hour, but come back early if the proxy exits
  i=0
  while [ "$i" -lt 3600 ]; do
    sleep 1
    kill -0 "$PID" 2>/dev/null || break
    i=$((i + 1))
  done

  kill "$PID" 2>/dev/null
  wait "$PID" 2>/dev/null
  echo "restart at $(date -u +%FT%TZ): fresh budget, ledger kept" >> /home/boxd/proxy.log
done
