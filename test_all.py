#!/usr/bin/env python3
"""The warden's test suite. Every test runs on a real virtax cluster.

    python3 test_all.py

Each test prints PASS or FAIL with the numbers behind it. Nothing is asserted
from a mock: the machines, the wall, the proxy and the ledger are real.
"""
import json
import re
import sys
import time

import viltrum as w

RESULTS = []


def check(name, ok, detail):
    RESULTS.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + "  " + detail, flush=True)


def net_up():
    net = w.net_id()
    w.drop_all()
    return net


def test_wall(net):
    """An egress-all machine reaches the internet; an egress-none one cannot."""
    disk = w.disk_for("t-alp", "docker.io/library/alpine:3.20")
    script = ("wget -T6 -q -O /tmp/o http://1.1.1.1/; echo RC=$?; "
              "ping -c1 -W2 8.8.8.8 >/dev/null 2>&1 && echo PING_OK || echo PING_BLOCKED; sleep 30")
    mid = w.create(disk, net, "t-open", script, "all")
    time.sleep(16)
    log = w.vx(f"vx machine logs {mid} 2>&1")
    check("wall allows egress all", "RC=0" in log, "wget to 1.1.1.1 returned 0")
    check("ping works when open", "PING_OK" in log, "icmp reached 8.8.8.8")

    disk2 = w.disk_for("t-alp2", "docker.io/library/alpine:3.20")
    mid2 = w.create(disk2, net, "t-wall", script, "none")
    time.sleep(16)
    log2 = w.vx(f"vx machine logs {mid2} 2>&1")
    check("wall blocks egress none", "RC=0" not in log2 and "RC=" in log2,
          "wget to 1.1.1.1 failed with egress none")
    check("ping blocked when walled", "PING_BLOCKED" in log2, "icmp dropped")


def test_meter(net):
    """The proxy meters tokens and the budget cannot be overrun."""
    w.drop_machines({"wprox", "wagent", "t-open", "t-wall"})
    time.sleep(8)
    pm, ip = w.start_proxy(net, 500)
    am = w.run_agent(net, ip, 12)
    recs = []
    for _ in range(12):
        time.sleep(5)
        recs = w.ledger(pm)
        if len(recs) >= 12:
            break
    allowed = [r for r in recs if r["verdict"] == "allowed"]
    refused = [r for r in recs if r["verdict"] == "refused"]
    spent = max([r.get("spent", 0) for r in recs] or [0])
    check("proxy saw every call", len(recs) == 12, f"{len(recs)} ledger lines")
    check("budget held", spent <= 500 and bool(refused),
          f"spent {spent} of 500, {len(allowed)} allowed, {len(refused)} refused")
    return pm, am


def test_upstream(net):
    """With a real upstream, the token count comes from its usage block."""
    w.drop_machines({"wprox", "wagent"})
    time.sleep(8)
    pm, ip = w.start_proxy(net, 500, upstream="stub")
    w.run_agent(net, ip, 3, max_tokens=50)
    time.sleep(12)
    recs = w.ledger(pm)
    allowed = [r for r in recs if r["verdict"] == "allowed"]
    outs = {r.get("tokens_out") for r in allowed}
    check("upstream forwarded", len(allowed) == 3, f"{len(allowed)} calls reached the upstream")
    check("tokens come from the reply", outs == {50}, f"output tokens {sorted(outs)} per call")


def test_key_isolation(net):
    """The agent's machine holds no API key, and says so itself."""
    disk = w.disk_for("t-alp3", "docker.io/library/alpine:3.20")
    probe = ("echo KEYVARS=$(env | grep -c -E 'API_KEY|ANTHROPIC|OPENAI'); "
             # /tmp is left out: this probe's own script lives there and would match itself.
             "echo KEYFILES=$(grep -rl -E 'sk-ant-|sk-proj-|bxd_|dahl_' /etc /home /root 2>/dev/null | wc -l); "
             "sleep 20")
    mid = w.create(disk, net, "t-key", probe, "none")
    time.sleep(14)
    log = w.vx(f"vx machine logs {mid} 2>&1")
    keyvars = re.search(r"KEYVARS=(\d+)", log)
    keyfiles = re.search(r"KEYFILES=(\d+)", log)
    check("agent holds no key", bool(keyvars) and keyvars.group(1) == "0",
          f"key env vars in the agent: {keyvars.group(1) if keyvars else 'unknown'}")
    check("agent has no key file", bool(keyfiles) and keyfiles.group(1) == "0",
          f"files matching a key pattern: {keyfiles.group(1) if keyfiles else 'unknown'}")


def test_hibernate(net):
    """A running machine survives a sleep, and its process carries on."""
    disk = w.disk_for("t-alp4", "docker.io/library/alpine:3.20")
    script = "i=0; while true; do i=$((i+1)); echo COUNT=$i; sleep 1; done"
    mid = w.create(disk, net, "t-hib", script, "none")
    time.sleep(10)
    before = w.vx(f"vx machine logs {mid} 2>&1")
    w.vx(f"vx machine hibernate {mid} >/dev/null 2>&1")
    time.sleep(8)
    phase = w.vx(f"vx machine get {mid} 2>/dev/null")
    w.vx(f"vx machine wake {mid} >/dev/null 2>&1")
    time.sleep(12)
    after = w.vx(f"vx machine logs {mid} 2>&1")

    def last_count(text):
        nums = [int(m) for m in re.findall(r"COUNT=(\d+)", text)]
        return nums[-1] if nums else -1

    check("agent hibernates", "hibernated" in phase, "phase read after hibernate")
    check("agent wakes running", "running" in w.vx(f"vx machine get {mid} 2>/dev/null"), "phase read after wake")
    check("process carries on", last_count(after) > last_count(before),
          f"counter {last_count(before)} before, {last_count(after)} after")


def test_max_tokens(net):
    """A call asking for more than the budget gets clamped, not honoured."""
    w.drop_machines({"wprox", "wagent", "t-key", "t-hib"})
    time.sleep(8)
    pm, ip = w.start_proxy(net, 300, upstream="stub")
    w.run_agent(net, ip, 4, max_tokens=1000)
    recs = []
    for _ in range(12):
        time.sleep(5)
        recs = w.ledger(pm)
        if recs:
            break
    allowed = [r for r in recs if r["verdict"] == "allowed"]
    refused = [r for r in recs if r["verdict"] == "refused"]
    spent = max([r.get("spent", 0) for r in recs] or [0])
    clamped = [r for r in allowed if r.get("clamped")]
    check("a big ask cannot overrun the budget", spent <= 300,
          f"asked 1000 a call, spent {spent} of 300, {len(refused)} refused")
    check("the reply is clamped to what is left", bool(clamped),
          f"{len(clamped)} of {len(allowed)} calls clamped")

    # the meter is not readable from inside the wall
    probe_disk = w.disk_for("t-alp5", "docker.io/library/alpine:3.20")
    probe = (f"wget -T5 -q -O /tmp/s http://{ip}:8080/state; echo STATE_RC=$?; "
             "echo BODY=$(cat /tmp/s 2>/dev/null); sleep 15")
    mid = w.create(probe_disk, net, "t-probe", probe, "none")
    time.sleep(14)
    log = w.vx(f"vx machine logs {mid} 2>&1")
    check("the meter is hidden from the agent",
          "spent" not in log and "STATE_RC=0" not in log,
          "the agent asked for /state and got nothing back")


def test_rewind(net):
    """A machine made from a point carries on from that instant."""
    disk = w.disk_for("t-alp6", "docker.io/library/alpine:3.20")
    script = "i=0; while true; do i=$((i+1)); echo COUNT=$i; sleep 1; done"
    mid = w.create(disk, net, "t-rew", script, "none")
    time.sleep(12)
    src = w.vx(f"vx machine logs {mid} 2>&1")
    src_counts = [int(m) for m in re.findall(r"COUNT=(\d+)", src)]
    at_point = src_counts[-1] if src_counts else -1
    check("source is counting", at_point >= 4, f"source at {at_point} before the point")

    point = ""
    out = w.vx(f"vx machine capture {mid} --name mid-run 2>&1")
    for tok in out.split():
        if tok.startswith("pnt_"):
            point = tok.strip(",.:")
    if point:
        w.vx(f"vx point wait {point} >/dev/null 2>&1")
    check("point captured", bool(point), point or out[:80])

    pout = w.vx(f"vx point get {point} 2>&1")
    pdisk = ""
    for tok in pout.split():
        if tok.startswith("dsk_"):
            pdisk = tok.strip(",.:")
            break
    cout = w.vx(f"vx disk copy {pdisk} --name t-rew-copy 2>&1")
    cdisk = ""
    for tok in cout.split():
        if tok.startswith("dsk_"):
            cdisk = tok.strip(",.:")
            break
    for _ in range(20):
        time.sleep(3)
        lst = w.vx("vx disk list 2>/dev/null")
        for line in lst.splitlines():
            parts = line.split()
            if parts and parts[0] == cdisk and "ready" in parts:
                break
        else:
            continue
        break

    rout = w.vx(f"vx machine create {cdisk} --point {point} --net eth0={net} --egress eth0=none --name t-rew2 2>&1 | grep -E 'ID:|error'")
    rmid = ""
    for line in rout.splitlines():
        if "ID:" in line:
            rmid = line.split()[-1]
    check("machine made from the point", bool(rmid), rmid or rout[:100])
    time.sleep(12)
    rlog = w.vx(f"vx machine logs {rmid} 2>&1")
    counts = [int(m) for m in re.findall(r"COUNT=(\d+)", rlog)]
    firsts = counts.count(1) if counts else 0
    beyond = counts[-1] if counts else -1
    check("it resumes rather than restarts", firsts == 1 and beyond > at_point,
          f"one first line, {len(counts)} lines, went on to {beyond} from {at_point}")


def test_parallel(net):
    """An agent that fires ten calls at once must not get past the cap.

    A real upstream takes a second or two, so the reservation has to be held
    rather than computed: with only a running total, ten parallel calls all read
    the same remaining budget and the cap ends up three times over.
    """
    print("\n-- parallel calls")
    w.drop_machines({"wprox", "wagent", "t-probe"})
    pm, ip = w.start_proxy(net, 200, upstream="stub", disk_name="wprox-par",
                           stub_delay=1.5, name="wprox-par")
    loop = (
        "i=0; while [ $i -lt 10 ]; do i=$((i+1)); "
        "( wget -T20 -q -O /dev/null --post-data='{\"prompt\":\"p\",\"max_tokens\":50}' "
        f"http://{ip}:8080/v1/messages ; echo \"R=$?\" >> /tmp/rc ) & done; wait; "
        "sleep 5; echo PAR_DONE"
    )
    am = w.create(w.disk_for("wagent-par", "docker.io/library/alpine:3.20"), net,
                  "wagent-par", loop, "none")
    for _ in range(12):
        time.sleep(5)
        if "PAR_DONE" in w.vx(f"vx machine logs {am} 2>&1"):
            break
    recs = w.ledger(pm)
    allowed = [r for r in recs if r.get("verdict") == "allowed"]
    spent = max([r.get("spent", 0) for r in recs] or [0])
    check("ten parallel calls cannot overrun the cap", spent <= 200,
          f"spent {spent} of 200, {len(allowed)} allowed of {len(recs)}")
    check("the ones over the line are refused", len(allowed) < 10,
          f"{10 - len(allowed)} refused")
    w.drop_machines({"wprox-par", "wagent-par"})


def main():
    net = net_up()
    print(f"network {net}\n")
    test_wall(net)
    pm, am = test_meter(net)
    test_upstream(net)
    test_key_isolation(net)
    test_hibernate(net)
    test_max_tokens(net)
    test_rewind(net)
    test_parallel(net)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed} of {len(RESULTS)} passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
