#!/bin/bash
# Put this checkout live on the demo machine, in one go.
#
#   bash demo-deploy.sh
#
# It tests first, keeps a copy of what was running, swaps the code, presses the
# real button, and puts the old version back if the button does not answer.
# It never prints the key, never touches virtax, and deletes nothing.
set -uo pipefail
HOME_DIR="${VILTRUM_HOME:-/home/boxd}"
LIVE="$HOME_DIR/vil"
URL="${PUBLIC_URL:-https://viltrum.fast-wave.boxd.sh}"
MODEL="${LOCAL_MODEL:-qwen2.5:1.5b}"
export PORT="${PORT:-8080}" DEMO_PORT="${DEMO_PORT:-8000}"
export PROXY_URL="http://127.0.0.1:$PORT"
NEW="$(cd "$(dirname "$0")" && pwd)"
BACKUP="$HOME_DIR/vil-before-$(date -u +%Y%m%dT%H%M%SZ)"
say() { echo; echo "== $*"; }

demo_pids() {   # only this demo's processes, known by their folder and their script
  for p in $(pgrep -f 'supervise\.sh|proxy\.py|demo\.py'); do
    [ "$(readlink "/proc/$p/cwd" 2>/dev/null)" = "$LIVE" ] && echo "$p"
  done
}
stop_demo() {
  local pids; pids=$(demo_pids); [ -n "$pids" ] || return 0
  ps -o pid,lstart,args -p "$(echo $pids | tr ' ' ',')"
  # The supervisor first, or it would start a new proxy behind us.
  for p in $pids; do grep -qa supervise "/proc/$p/cmdline" 2>/dev/null && kill "$p"; done
  sleep 1; for p in $(demo_pids); do kill "$p" 2>/dev/null; done
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -z "$(demo_pids)" ] && return 0; sleep 1; done
  echo "still running: $(demo_pids)"; return 1
}
start_demo() {
  cd "$LIVE" || return 1
  setsid nohup sh supervise.sh >> "$HOME_DIR/supervise.log" 2>&1 < /dev/null &
  setsid nohup python3 demo.py >> "$HOME_DIR/demo.log" 2>&1 < /dev/null &
  for _ in $(seq 1 15); do
    sleep 1; curl -sf -m 3 "http://127.0.0.1:$DEMO_PORT/api/state" > /dev/null && return 0
  done
  return 1
}
press() {       # one real press: status, seconds, whether there was an answer, and from which model
  local out; out=$(mktemp)
  CODE=$(curl -sN -m 150 -X POST -o "$out" -w '%{http_code}' "$URL/api/ask")
  ANSWERED=no; grep -aq '"answered": true' "$out" && ANSWERED=yes
  echo "press: HTTP $CODE in $((SECONDS - T))s, answered $ANSWERED, model $(grep -ao '"model": *"[^"]*"' "$out" | tail -1 | cut -d'"' -f4)"
  tail -1 "$HOME_DIR/demo-ledger.jsonl"
}

say "1. test the new code"
cd "$NEW" || exit 1
git rev-parse HEAD 2>/dev/null
[ -f "$HOME_DIR/upstream.env" ] && [ -d "$LIVE" ] || { echo "no demo in $HOME_DIR"; exit 1; }
python3 -W ignore -m unittest discover -s tests/local > "$HOME_DIR/deploy-tests.log" 2>&1 \
  || { tail -20 "$HOME_DIR/deploy-tests.log"; echo "tests failed, nothing changed"; exit 1; }
tail -3 "$HOME_DIR/deploy-tests.log"

if [ -z "${SKIP_MODEL:-}" ]; then
  say "2. the model on this machine"
  command -v ollama > /dev/null || curl -fsSL https://ollama.com/install.sh | sh || exit 1
  sudo mkdir -p /etc/systemd/system/ollama.service.d
  printf '[Service]\nEnvironment=OLLAMA_HOST=127.0.0.1:11434\nEnvironment=OLLAMA_KEEP_ALIVE=-1\n' \
    | sudo tee /etc/systemd/system/ollama.service.d/viltrum.conf > /dev/null
  sudo systemctl daemon-reload && sudo systemctl enable -q ollama && sudo systemctl restart ollama
  for _ in $(seq 1 20); do curl -sf -m 2 http://127.0.0.1:11434/ > /dev/null && break; sleep 1; done
  ollama pull "$MODEL" 2>&1 | tail -1
  sudo ss -ltnp | grep 11434
  T=$SECONDS
  curl -sf -m 90 http://127.0.0.1:11434/v1/chat/completions -H 'content-type: application/json' \
    -d '{"model":"'"$MODEL"'","max_tokens":100,"messages":[{"role":"user","content":"Say hello."}]}' \
    || { echo "the local model did not answer, nothing on the page changed"; exit 1; }
  echo; echo "answered in $((SECONDS - T))s"
fi

say "3. keep the old version in $BACKUP, put the new one in place"
cp -a "$LIVE" "$BACKUP" || exit 1
stop_demo || { echo "could not stop the old demo, code not changed"; exit 1; }
for f in $(cd "$NEW" && git ls-files); do
  mkdir -p "$LIVE/$(dirname "$f")" && cp "$NEW/$f" "$LIVE/$f"
done
cp "$NEW/demo-supervise.sh" "$LIVE/supervise.sh"

say "4. start it and press the real button"
ok=0
if start_demo; then
  ok=1
  for i in 1 2 3; do T=$SECONDS; press; [ "$CODE$ANSWERED" = 200yes ] || ok=0; sleep 3; done
fi
if [ "$ok" = 0 ]; then
  say "the button did not answer 3 times out of 3, so the old version goes back"
  tail -15 "$HOME_DIR/proxy.log"
  stop_demo
  (cd "$BACKUP" && find . -type f ! -path '*/__pycache__/*' -exec cp --parents {} "$LIVE" \;)
  start_demo && echo "old version is running" || echo "THE OLD VERSION DID NOT START"
  exit 1
fi

say "5. reach the line, then wait for the refill"
# Eleven more at most: with the three above and the one below, that is the fifteen a
# visitor gets. The proxy has to be the one that refuses, not the visitor limit.
for i in $(seq 1 11); do T=$SECONDS; press; [ "$CODE" = 429 ] && break; sleep 2; done
curl -s "http://127.0.0.1:$PORT/state" | grep -q '"refused": 0,' \
  && echo "WARNING: the line was not reached, a visitor would not see a refusal"
curl -s "http://127.0.0.1:$PORT/state"; echo
sleep "${REFILL_WAIT:-140}"; T=$SECONDS; press
curl -s "http://127.0.0.1:$PORT/state"; echo

say "6. what is listening, and which vendors were tried"
sudo -n ss -ltnp | grep -E ":($PORT|$DEMO_PORT) "
grep -a ROUTE "$HOME_DIR/proxy.log" | tail -12
say "deployed. The old version is in $BACKUP"
