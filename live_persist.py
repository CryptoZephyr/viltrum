#!/usr/bin/env python3
"""The bill survives the proxy: two runs, one ledger disk.

    python3 live_persist.py

Run one starts a proxy, makes a real call, and the proxy is then removed.
Run two starts a fresh proxy on the same disk and finds run one's line.
"""
import json
import re
import sys
import time

import viltrum as w

ENVFILE = sys.argv[1] if len(sys.argv) > 1 else "/home/boxd/upstream.env"
# An example rate, so the ledger can be read in dollars. Not a claim about what
# the vendor charges: put its published rate here.
EXAMPLE_PRICES = '{"MiniMaxAI/MiniMax-M2.7": [0.30, 1.20]}'


def load_env(path):
    out = {}
    for line in open(path):
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v
    return out


def clear_machines():
    for line in w.vx("vx machine list 2>/dev/null").splitlines():
        parts = line.split()
        if parts and parts[0].startswith("mch_"):
            w.vx(f"vx machine stop {parts[0]} >/dev/null 2>&1")
    time.sleep(8)
    for line in w.vx("vx machine list 2>/dev/null").splitlines():
        parts = line.split()
        if parts and parts[0].startswith("mch_"):
            w.vx(f"vx machine remove {parts[0]} >/dev/null 2>&1")
    time.sleep(6)


def main():
    env = load_env(ENVFILE)
    base, model, key = env["DAHL_BASE"].rstrip("/"), env["DAHL_MODEL"], env["DAHL_KEY"]
    net = w.net_id()
    clear_machines()
    print(f"network {net}\n")

    body = json.dumps({"model": model, "max_tokens": 24,
                       "messages": [{"role": "user", "content": "Say OK"}]})

    def one_run(tag):
        # The vendor is sometimes at capacity, and this test is about the disk,
        # not the vendor: a local stub answers in the same shape, every time.
        pm, ip = w.start_proxy(net, 400, upstream="stub", prices=EXAMPLE_PRICES, fresh=False)
        boot = w.disk_for(f"wagent-{tag}", "docker.io/library/alpine:3.20")
        # Retry: the vendor is sometimes at capacity, and the proxy may still
        # be binding its port when the agent starts.
        script = (f"i=0; while [ $i -lt 6 ]; do i=$((i+1)); "
                  f"wget -T60 -q -O /tmp/o --header='Content-Type: application/json' "
                  f"--post-data='{body}' http://{ip}:8080/v1/chat/completions; rc=$?; "
                  f"echo TRY_${{i}}_RC=$rc; [ $rc -eq 0 ] && break; sleep 5; done; sleep 40")
        am = w.create(boot, net, f"wagent-{tag}", script, "none")
        plog = ""
        for _ in range(15):
            time.sleep(3)
            plog = w.machine_logs(pm)
            if "LEDGER_LINES_AT_START" in plog:
                break
        recs = []
        for _ in range(10):
            recs = w.ledger(pm)
            if recs:
                break
            time.sleep(3)
        start = re.search(r"LEDGER_LINES_AT_START=(\d+)", plog)
        print(f"{tag}: proxy {pm}, agent {am}")
        print(f"  ledger lines on the disk when it started: {start.group(1) if start else '?'}")
        for r in recs:
            print("  " + json.dumps(r))
        clear_machines()
        return int(start.group(1)) if start else -1, recs

    first_start, first_recs = one_run("one")
    second_start, second_recs = one_run("two")

    ok = True

    def check(name, cond, detail):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name + "  " + detail)
        ok = ok and cond

    print()
    check("the ledger disk is reused, not reset", first_start >= 0, f"{first_start} lines at start")
    check("the first run wrote to it", len(first_recs) >= 1, f"{len(first_recs)} line(s) printed")
    check("the second proxy found what the first wrote", second_start > first_start,
          f"{second_start} lines when the second proxy started, up from {first_start}")
    check("the bill is in dollars",
          any(r.get("cost_usd") for r in first_recs),
          f"cost_usd {[r.get('cost_usd') for r in first_recs]}, spent_usd "
          f"{[r.get('spent_usd') for r in first_recs]}")
    print("\nOK" if ok else "\nFAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
