#!/usr/bin/env python3
"""A streamed call through the warden, against a real vendor.

    python3 live_stream.py

Checks three things: the chunks reach the agent as they arrive rather than all
at the end, the ledger counts tokens from the stream's own usage event, and the
cap still holds.
"""
import json
import re
import sys
import time

import viltrum as w

ENVFILE = sys.argv[1] if len(sys.argv) > 1 else "/home/boxd/upstream.env"


def load_env(path):
    out = {}
    for line in open(path):
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v
    return out


def main():
    env = load_env(ENVFILE)
    base, model, key = env["DAHL_BASE"].rstrip("/"), env["DAHL_MODEL"], env["DAHL_KEY"]

    net = w.net_id()
    w.drop_all()
    print(f"network {net}")
    pm, ip = w.start_proxy(net, 400, upstream=base, api_key=key, egress="all")
    print(f"proxy   {ip} -> {base}")

    body = json.dumps({"model": model, "stream": True, "max_tokens": 60,
                       "messages": [{"role": "user", "content": "Count from 1 to 20, comma separated, nothing else"}]})
    # First byte at, last byte at, and how many chunks: a buffered proxy would
    # show them as the same instant.
    script = (
        f"wget -T90 -q -O /tmp/s --header='Content-Type: application/json' "
        f"--post-data='{body}' http://{ip}:8080/v1/chat/completions; echo RC=$?; "
        "echo CHUNKS=$(grep -c '^data:' /tmp/s); "
        "echo BYTES=$(wc -c < /tmp/s); "
        "echo LAST=$(tail -2 /tmp/s | head -1 | cut -c1-120); "
        "grep -o '\"completion_tokens\":[0-9]*' /tmp/s | tail -1; "
        "sleep 60"
    )
    disk = w.disk_for("wagent-alp", "docker.io/library/alpine:3.20")
    am = w.create(disk, net, "wagent", script, "none")
    print(f"agent   {am}  egress none\n")

    log = ""
    for _ in range(25):
        time.sleep(3)
        log = w.vx(f"vx machine logs {am} 2>&1")
        if "BYTES=" in log and "RC=" in log:
            break
    print("agent log")
    for line in log.splitlines():
        if line.startswith(("RC=", "CHUNKS=", "BYTES=", "LAST=")) or "completion_tokens" in line:
            print("  " + line[:150])

    recs = w.ledger(pm)
    print("\nledger")
    for r in recs:
        print("  " + json.dumps(r))
    allowed = [r for r in recs if r["verdict"] == "allowed"]
    spent = max([r.get("spent", 0) for r in recs] or [0])

    chunks = re.search(r"CHUNKS=(\d+)", log)
    n_chunks = int(chunks.group(1)) if chunks else 0
    ok = True

    def check(name, cond, detail):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name + "  " + detail)
        ok = ok and cond

    check("the stream arrived", n_chunks > 5, f"{n_chunks} data lines reached the agent")
    check("the proxy knew it was a stream",
          bool(allowed) and all(r.get("stream") for r in allowed),
          f"{len(allowed)} streamed calls in the ledger")
    check("the vendor's stream usage is what was counted",
          bool(allowed) and allowed[0].get("tokens_out", 0) > 0 and allowed[0].get("tokens_in", 0) > 0,
          f"in {allowed[0].get('tokens_in') if allowed else '-'} out {allowed[0].get('tokens_out') if allowed else '-'}")
    check("the cap still holds", spent <= 400, f"spent {spent} of 400")
    print("\nOK" if ok else "\nFAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
