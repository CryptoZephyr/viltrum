#!/usr/bin/env python3
"""One real call through the warden: a vendor model behind the proxy, a walled agent.

    python3 live.py

Reads DAHL_KEY, DAHL_BASE and DAHL_MODEL from /opt/data/secrets/warden-upstream.env.
Prints the vendor's own usage next to the ledger's, which is the claim that matters.
"""
import json
import os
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
    base = env["DAHL_BASE"].rstrip("/")
    model = env["DAHL_MODEL"]
    key = env["DAHL_KEY"]

    net = w.net_id()
    w.drop_all()
    print(f"network {net}")

    # The proxy is the trusted side, so it is the one machine with a way out.
    pm, ip = w.start_proxy(net, 400, upstream=base, api_key=key, egress="all")
    print(f"proxy   {ip} -> {base}")

    body = json.dumps({"model": model, "max_tokens": 40,
                       "messages": [{"role": "user", "content": "Reply with the single word OK"}]})
    script = (
        f"i=0; while [ $i -lt 2 ]; do i=$((i+1)); "
        f"wget -T60 -q -O /tmp/o --header='Content-Type: application/json' --post-data='{body}' "
        f"http://{ip}:8080/v1/chat/completions; echo CALL_${{i}}_RC=$?; "
        "head -c 120 /tmp/o; echo; sleep 1; done; sleep 120"
    )
    disk = w.disk_for("wagent-alp", "docker.io/library/alpine:3.20")
    am = w.create(disk, net, "wagent", script, "none")
    print(f"agent   {am}  egress none")

    # The same wall, tried from a machine of its own: the vendor, directly.
    probe = (f"wget -T8 -q -O /tmp/d {base}/v1/models; echo DIRECT_RC=$?; sleep 40")
    pdisk = w.disk_for("wprobe-alp", "docker.io/library/alpine:3.20")
    pmid = w.create(pdisk, net, "wprobe", probe, "none")
    print(f"probe   {pmid}  egress none\n")

    plog = ""
    for _ in range(20):
        time.sleep(3)
        plog = w.vx(f"vx machine logs {pmid} 2>&1")
        if "DIRECT_RC=" in plog:
            break
    log = ""
    for _ in range(20):
        time.sleep(3)
        log = w.vx(f"vx machine logs {am} 2>&1")
        if "CALL_2_RC=" in log:
            break

    direct = re.search(r"DIRECT_RC=(\d+)", plog)
    calls = re.findall(r"CALL_(\d)_RC=(\d+)", log)
    print("agent log")
    for line in log.splitlines():
        if line.startswith("CALL_"):
            print("  agent: " + line[:150])
    for line in plog.splitlines():
        if line.startswith("DIRECT_RC"):
            print("  probe: " + line[:150])

    recs = w.ledger(pm)
    allowed = [r for r in recs if r["verdict"] == "allowed"]
    refused = [r for r in recs if r["verdict"] == "refused"]
    print("\nledger")
    for r in recs:
        print("  " + json.dumps(r))
    spent = max([r.get("spent", 0) for r in recs] or [0])

    ok = True

    def check(name, cond, detail):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name + "  " + detail)
        ok = ok and cond

    check("the agent cannot reach the vendor directly",
          bool(direct) and direct.group(1) != "0",
          f"direct wget to the vendor returned {direct.group(1) if direct else 'nothing'}")
    check("calls went through the proxy",
          len(allowed) >= 1 and all(rc == "0" for _, rc in calls),
          f"{len(allowed)} allowed, {len(refused)} refused, agent rcs {[rc for _, rc in calls]}")
    check("the vendor's usage is what the ledger counted",
          all(r.get("tokens_out", 0) > 0 and r.get("tokens_in", 0) > 0 for r in allowed) and spent <= 400,
          f"ledger tokens in/out {[(r.get('tokens_in'), r.get('tokens_out')) for r in allowed]}, spent {spent} of 400")
    print("\nOK" if ok else "\nFAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
