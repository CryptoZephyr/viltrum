#!/usr/bin/env python3
"""One read, several tries, one hard cap.

    python3 race.py --cap 600000 --out docs/runs

Claude Code reads the project in race/project once, in a machine with egress none. virtax
captures that machine while it runs, and four copies carry on from that instant, each told a
different way to repair the same bug. The first whose repair passes the tests, run again from
here with untouched test files, wins and the others are stopped. A copy that has not changed
anything yet gets to finish its first edit, and is stopped then. The reading and every copy
spend from one cap, held by one proxy.

A stopped copy's open call can't be taken back from the vendor. It is read to its end and
counted, and only then does the rest of its hold go back.

Needs a cluster and a vendor key. It makes its own network, machines, disks and points, and
removes those and nothing else. `python3 race.py --clean` does that after a crash.
"""
import argparse
import base64
import difflib
import gzip
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import live_claude
import viltrum as w

HERE = os.path.dirname(os.path.abspath(__file__))
RACE = os.path.join(HERE, "race")
IMAGE = "docker.io/library/python:3.12-slim"
MODELS = ["deepseek-ai/DeepSeek-V4-Flash-0731", "zai-org/GLM-5.3-Flash"]
# Both models think before they answer, and can spend a whole reply on it. Here the thinking
# is switched off, so a copy's tokens go into its repair.
OPTIONS = {"chat_template_kwargs": {"thinking": False, "enable_thinking": False}}
FILES = ("NOTES.md", "check.sh", "proxy.py", "tests/test_stream.py")
COPIES = 4
# How long after the win a copy may take over its first edit.
FIRST_EDIT = 300


def read(*path):
    with open(os.path.join(*path)) as f:
        return f.read()


def put(path, body):
    return "mkdir -p %s; echo %s | base64 -d > %s\n" % (
        os.path.dirname(path), base64.b64encode(body.encode()).decode(), path)


class Cluster:
    """What this race made, and nothing else."""

    KINDS = (("mch", "machine"), ("pnt", "point"), ("dsk", "disk"), ("net", "network"))

    def __init__(self, out, say=print):
        self.stamp, self.say = time.strftime("%H%M%S"), say
        self.kept, self.lock = os.path.join(out, "race-made.json"), threading.Lock()
        self.made = json.loads(read(self.kept)) if os.path.exists(self.kept) else []
        self.net = ""

    def make(self, command, prefix):
        said = w.vx("vx %s 2>&1" % command)
        found = re.search(prefix + r"_[0-9a-f]+", said)
        if not found or re.search(r"^error", said, re.M):
            raise RuntimeError("vx %s: %s" % (command[:70], said[-300:]))
        with self.lock:
            self.made.append(found.group(0))
            with open(self.kept, "w") as f:
                json.dump(self.made, f)
        return found.group(0)

    def name(self, what):
        return "--name race-%s-%s" % (what, self.stamp)

    def network(self):
        self.net = self.make("network create " + self.name("net"), "net")

    def image(self, what):
        disk = self.make("disk from-image %s %s" % (IMAGE, self.name(what)), "dsk")
        w.vx("vx disk wait %s 2>&1" % disk)
        return disk

    def copy_disk(self, disk, what):
        new = self.make("disk copy %s %s" % (disk, self.name(what)), "dsk")
        w.vx("vx disk wait %s 2>&1" % new)
        return new

    def running(self, mid):
        for _ in range(90):
            phase = re.search(r"Phase:\s*(.+)", w.vx("vx machine get %s 2>&1" % mid))
            if phase and phase.group(1).split("→")[-1].strip() == "running":
                return mid
            time.sleep(1)
        raise RuntimeError(mid + " never reached running")

    def start(self, disk, what, script, egress, mem):
        return self.running(self.make(
            "machine create %s --kind oci --cpus 1 --memory %s --net eth0=%s --egress eth0=%s %s "
            "--command /bin/sh -- -c %s" % (disk, mem, self.net, egress, self.name(what),
                                            shlex.quote(w.packed(script))), "mch"))

    def capture(self, mid):
        """A point of a running machine, and the frozen disk that goes with it."""
        point = self.make("machine capture %s %s" % (mid, self.name("read")), "pnt")
        w.vx("vx point wait %s 2>&1" % point)
        disk = re.search(r"dsk_[0-9a-f]+", w.vx("vx point get %s 2>&1" % point))
        if not disk:
            raise RuntimeError("the point has no disk")
        return point, disk.group(0)

    def carry_on(self, point, disk, what):
        """A copy. Egress is said out loud: on virtax 0.1.21 a machine made from a point without
        it gets the whole internet, whatever its source had."""
        return self.running(self.make("machine create %s --point %s --net eth0=%s --egress eth0=none %s"
                                      % (self.copy_disk(disk, what), point, self.net, self.name(what)), "mch"))

    def ip(self, mid):
        for _ in range(20):
            found = w.machine_ip(mid)
            if found:
                return found
            time.sleep(1)
        raise RuntimeError(mid + " has no address")

    def run(self, mid, script, timeout=90):
        blob = base64.b64encode(gzip.compress(script.encode())).decode()
        try:
            return w.vx("vx machine exec --no-terminal %s -- sh -c %s 2>&1" % (
                mid, shlex.quote("echo %s | base64 -d | gunzip | sh" % blob)), timeout=timeout)
        except subprocess.TimeoutExpired:
            return ""

    def stop(self, mids):
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda m: w.vx("vx machine stop --force %s 2>&1" % m), mids))

    def clean(self):
        """Remove what was made. A thing still in use is asked again until it goes."""
        self.stop([m for m in self.made if m.startswith("mch")])
        end = time.time() + 180
        while self.made and time.time() < end:
            for prefix, kind in self.KINDS:
                mine = [i for i in self.made if i.startswith(prefix)]
                if mine:
                    with ThreadPoolExecutor(8) as pool:
                        list(pool.map(lambda i: w.vx("vx %s remove %s 2>&1" % (kind, i)), mine))
            lists = [w.vx("vx %s list 2>&1" % kind) for _, kind in self.KINDS]
            if all(l.strip() and not re.search(r"^error", l, re.M) for l in lists):
                self.made = [i for i in self.made if i in "".join(lists)]
            if self.made:
                time.sleep(3)
        if self.made:
            with open(self.kept, "w") as f:
                json.dump(self.made, f)
        elif os.path.exists(self.kept):
            os.remove(self.kept)
        self.say("left on the cluster by this race: %s" % (", ".join(self.made) or "nothing"))
        return self.made


class Meter:
    """The race proxy, asked from inside its own machine."""

    def __init__(self, cluster, mid, say):
        self.cluster, self.mid, self.say = cluster, mid, say
        self.events, self.state, self.open = [], {}, {}

    def _ask(self, tail):
        return self.cluster.run(self.mid, "python3 - <<'EOF_ASK'\nimport urllib.request as u\n%s\nEOF_ASK\n" % tail)

    def set(self, **what):
        for _ in range(5):
            said = self._ask("print('SET', u.urlopen(u.Request('http://127.0.0.1:8080/race', %r)).status)"
                             % json.dumps(what).encode())
            if "SET 200" in said:
                return
            time.sleep(2)
        raise RuntimeError("the proxy did not take it: " + said[-300:])

    def poll(self):
        while self._page() == 200:
            pass

    def _page(self):
        said = self._ask("print('GOT' + u.urlopen('http://127.0.0.1:8080/race?a=%d').read().decode())"
                         % len(self.events))
        if "GOT" not in said:
            return 0
        try:
            got, _ = json.JSONDecoder().raw_decode(said.split("GOT", 1)[1])
        except ValueError:
            return 0
        self.state, self.open = got["state"], got["open"]
        for e in got["events"]:
            self.events.append(e)
            if e["kind"] == "agent":
                self.say("%-7s %s" % (e["copy"], " / ".join(e["text"].split("\n"))[:200]))
            elif e["kind"] == "ledger":
                self.say("%-7s %s in %s out %s by %s%s, spent %s of %s" % (
                    e["copy"], e["verdict"], e.get("tokens_in"), e.get("tokens_out"), e.get("counted"),
                    ", stopped" if e.get("stopped") else "", e.get("spent"), e["cap"]))
        return len(got["events"])

    def until(self, what, test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.poll()
            got = test()
            if got:
                return got
            time.sleep(1)
        raise RuntimeError("gave up waiting for " + what)

    def said(self, copy, pattern):
        return [e for e in self.events if e["kind"] == "agent" and e["copy"] == copy
                and re.search(pattern, e["text"])]


def prep_script():
    """live_claude's download and check of Claude Code, into the image's own disk."""
    lines = live_claude.PREP.replace("&& umount /mnt ", "").splitlines()
    return "mkdir -p /mnt\n" + "\n".join(l for l in lines if "mount /dev/vdb" not in l) + "\nsleep 600\n"


def proxy_script(cap, base, key):
    routes = [{"model": m, "timeout": 60} for m in MODELS * 60][1:]
    env = {"CAP_TOKENS": cap, "UPSTREAM": base.rstrip("/"), "API_KEY": key, "DEFAULT_MODEL": MODELS[0],
           "FIRST_TIMEOUT": 60, "FULL_WAIT": 1.5, "VENDOR_OPTIONS": json.dumps(OPTIONS),
           "FALLBACKS": json.dumps(routes), "LEDGER_PATH": "/tmp/ledger"}
    return ("".join(put("/p/" + n, read(HERE, n)) for n in w.PROXY_FILES + ("race_proxy.py",))
            + "".join("export %s=%s\n" % (k, shlex.quote(str(v))) for k, v in env.items())
            + "rm -f /tmp/run.sh; cd /p; python3 race_proxy.py\n")


def agent_script(ip):
    return ("".join(put("/work/" + n, read(RACE, "project", n)) for n in FILES)
            + "".join(put("/root/" + n, read(RACE, n)) for n in ("ready.py", "agent.py", "task.txt"))
            + "rm -f /tmp/run.sh; cd /work; unset B\n"
              "python3 /root/agent.py /work /root /opt/claude http://%s:8080\nsleep 7200\n" % ip)


def host_check(cluster, mid):
    """The copy's proxy.py against the project's own tests, not the files the copy holds."""
    script = "rm -rf /tmp/j; mkdir -p /tmp/j\n" + "".join(
        put("/tmp/j/" + n, read(RACE, "project", n)) for n in FILES if n != "proxy.py")
    said = cluster.run(mid, script + "cp /work/proxy.py /tmp/j/; export PYTHONDONTWRITEBYTECODE=1\n"
                      "sh /tmp/j/check.sh && sh /tmp/j/check.sh && sh /tmp/j/check.sh\n")
    # Three times, so that a repair that only passes by luck is found out.
    return said.count("ALL_TESTS_PASS") == 3, said


def take(cluster, mid):
    """The copy's proxy.py, or None when it could not be read."""
    said = cluster.run(mid, "echo TAKE$(base64 -w0 /work/proxy.py)TAKE\n")
    got = re.search(r"TAKE([A-Za-z0-9+/=]+)TAKE", said)
    return base64.b64decode(got.group(1)).decode() if got else None


def changed_lines(before, after):
    if after is None:
        return []
    return [l for l in difflib.unified_diff(before.splitlines(), after.splitlines(), "before", "after",
                                            n=1, lineterm="")]


def judge(names, reader, events, patches, winner, state, cap):
    """What a clean race is. Each line is (what, held, detail)."""
    def of(copy, kind):
        return [e for e in events if e["kind"] == kind and e["copy"] == copy]
    start = re.search(r"claude=(.+)", reader).group(1)
    went = {n: next((e["text"] for e in of(n, "agent") if e["text"].startswith("GO ")), "") for n in names}
    tried = {n: sum(l[:1] in "+-" and l[:3] not in ("+++", "---") for l in patches.get(n, [])) for n in names}
    lines = [e for e in events if e["kind"] == "ledger"]
    paid = [e for e in lines if e["verdict"] == "allowed"]
    stops = {}
    for e in events:
        for n in e["stopped"] if e["kind"] == "host" else ():
            stops.setdefault(n, e)
    left_open = {call for n, e in stops.items() for call, who in e["open"].items() if who == n}
    after = [e for e in lines if e["copy"] in stops and e["i"] > stops[e["copy"]]["i"]]
    late = [e for e in after if str(e["call"]) in left_open]
    return [
        ("every copy carried on from the reading", all(start in went[n] for n in names),
         "%d of %d are the same Claude Code process" % (sum(start in went[n] for n in names), len(names))),
        ("no copy reaches anything outside", all("doors=shut,shut,shut" in went[n] for n in names),
         "%d of %d have all 3 addresses shut" % (sum("doors=shut,shut,shut" in went[n] for n in names), len(names))),
        ("every copy made a real attempt", all(tried.values()),
         ", ".join("%s changed %d lines" % (n, tried[n]) for n in names)),
        ("one passed the tests, checked from outside", bool(winner), winner or "none"),
        ("spent plus held never passed the cap", 0 < state["peak"] <= cap and state["spent"] <= cap,
         "%d at the most, %d spent, cap %d" % (state["peak"], state["spent"], cap)),
        ("every stopped call was charged and the rest of its hold went back",
         state["reserved"] == 0 and len(late) == len(left_open),
         "%d calls were open at the stop, %s" % (len(left_open), ", ".join(
             "%s paid %d by %s" % (e["copy"], e["tokens_in"] + e["tokens_out"], e["counted"])
             for e in late) or "so nothing to charge")),
        ("no stopped copy started another call",
         set(stops) == set(names) - {winner} and len(after) == len(late),
         "%d paid calls in all, %d counted by the vendor" % (
             len(paid), sum(e.get("counted") == "vendor" for e in paid))),
    ]


def stop_the_others(cluster, meter, say, names, winner, mids, original):
    """Stop every copy but the winner, each once it has changed something. Returns every copy's
    proxy.py as it was at its stop."""
    def files(copies):
        with ThreadPoolExecutor(COPIES) as pool:
            return dict(zip(copies, pool.map(lambda n: take(cluster, mids[n]), copies)))
    waiting, stopped = [n for n in names if n != winner], []
    after, end = files([winner] if winner else []), time.time() + FIRST_EDIT
    while waiting:
        has = files(waiting)
        over = not winner or time.time() > end
        now = [n for n in waiting if over or changed_lines(original, has[n])]
        if now:
            stopped += now
            waiting = [n for n in waiting if n not in now]
            meter.set(stopped=stopped)
            after.update(files(now))
            cluster.stop([mids[n] for n in now])
            say("stopped: %s%s" % (", ".join(now), "" if not waiting else
                                   ". Still on its first edit: " + ", ".join(waiting)))
        meter.poll()
        if waiting:
            time.sleep(2)
    return after


def race(cluster, say, cap, env, out):
    names = ["copy-%d" % (n + 1) for n in range(COPIES)]
    told = dict(zip(names, json.loads(read(RACE, "instructions.json"))))
    original = read(RACE, "project", "proxy.py")

    cluster.network()
    with ThreadPoolExecutor(2) as pool:
        base, proxy_disk = pool.map(cluster.image, ("agent", "proxy"))
    prep = cluster.start(base, "prep", prep_script(), "all", "1G")
    log = live_claude.wait_for(prep, "PREP_DONE", 240)
    if "PREP_DONE" not in log:
        raise RuntimeError("could not fetch Claude Code: " + log[-300:])
    version = cluster.run(prep, "mv /mnt/claude /opt/claude && sync && /opt/claude --version").strip()
    say("Claude Code in the agent's disk: " + version[-60:])
    w.remove_machines([prep])

    proxy_mid = cluster.start(proxy_disk, "proxy", proxy_script(cap, env["DAHL_BASE"], env["DAHL_KEY"]),
                              "all", "512M")
    address = cluster.ip(proxy_mid)
    time.sleep(3)
    meter = Meter(cluster, proxy_mid, say)
    reader = cluster.start(base, "reader", agent_script(address), "none", "2G")
    meter.set(names={cluster.ip(reader): "reader"})
    say("one agent reads the project, cap %d" % cap)
    ready = meter.until("the agent to read the project",
                        lambda: meter.said("reader", "^READY|^GAVE UP"), 2400)[0]["text"]
    if not ready.startswith("READY"):
        raise RuntimeError("the agent never finished reading")
    meter.until("its last call to settle", lambda: not meter.state["reserved"], 60)
    reading = meter.state["spent"]
    say("the reading cost %d tokens" % reading)

    point, disk = cluster.capture(reader)
    # Stopped and kept: its address stays taken, so no copy can be given it.
    cluster.stop([reader])
    with ThreadPoolExecutor(COPIES) as pool:
        mids = dict(zip(names, pool.map(lambda n: cluster.carry_on(point, disk, n), names)))
    began = time.time()
    meter.set(names={cluster.ip(mids[n]): n for n in names}, instructions=told)
    say("%d copies carry on, each with its own instruction" % COPIES)

    judged = {}

    def winner_yet():
        for e in list(meter.events):
            if e["kind"] == "agent" and e["copy"] in names and e["text"] == "DONE" and e["copy"] not in judged:
                judged[e["copy"]], said = host_check(cluster, mids[e["copy"]])
                say("%s checked from outside: %s" % (e["copy"], " / ".join(said.split("\n"))[-160:]))
                if judged[e["copy"]]:
                    return e["copy"]
        over = [n for n in names if n in judged or meter.said(n, "^GAVE UP")]
        return "nobody" if len(over) == len(names) else None

    won = meter.until("a winner", winner_yet, 3600)
    winner = "" if won == "nobody" else won
    say("winner: %s after %ds" % (won, time.time() - began))
    after = stop_the_others(cluster, meter, say, names, winner, mids, original)
    meter.until("the open calls to end", lambda: not meter.state["reserved"] and not meter.open, 1200)
    patches = {n: changed_lines(original, after[n]) for n in names}
    checks = judge(names, ready, meter.events, patches, winner, meter.state, cap)
    spent = {n: sum((e.get("tokens_in") or 0) + (e.get("tokens_out") or 0) for e in meter.events
                    if e["kind"] == "ledger" and e["copy"] == n and e["verdict"] != "refused")
             for n in ["reader"] + names}
    say("")
    for n in ["reader"] + names:
        say("%-7s spent %7d%s" % (n, spent[n], "  " + told[n][:90] if n in told else ""))
    for n in names:
        say("\n%s's repair\n%s" % (n, "\n".join(patches[n][:160]) or "nothing"))
    say("")
    for what, ok, detail in checks:
        say("%s %s  %s" % ("PASS" if ok else "FAIL", what, detail))
    with open(os.path.join(out, "race-ledger.jsonl"), "w") as f:
        f.writelines(json.dumps({k: v for k, v in e.items() if k not in ("i", "kind")}) + "\n"
                     for e in meter.events if e["kind"] == "ledger")
    return checks


def main():
    ap = argparse.ArgumentParser(description="One read, several tries, one hard cap.")
    ap.add_argument("--cap", type=int, default=600000, help="tokens for the reading and every copy together")
    ap.add_argument("--env", default="/home/boxd/upstream.env", help="a file with DAHL_BASE and DAHL_KEY")
    ap.add_argument("--out", default="runs", help="where the log and the ledger go")
    ap.add_argument("--clean", action="store_true", help="only remove what an earlier race left behind")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    env = {} if args.clean else w.load_env_file(args.env)
    began, lock = time.time(), threading.Lock()
    log = open(os.path.join(args.out, "race.txt"), "a" if args.clean else "w")

    def say(text):
        if env:
            text = text.replace(env["DAHL_KEY"], "[key]")
        with lock:
            line = "[%4ds] %s" % (time.time() - began, text) if text else ""
            print(line, flush=True)
            log.write(line + "\n")
            log.flush()

    cluster = Cluster(args.out, say)
    checks = []
    try:
        if not args.clean:
            say(time.strftime("race on %Y-%m-%d at %H:%M UTC, cap ", time.gmtime()) + str(args.cap))
            checks = race(cluster, say, args.cap, env, args.out)
    except Exception as e:
        say("RACE STOPPED: %s" % e)
    finally:
        left = cluster.clean()
    if args.clean:
        return 1 if left else 0
    clean = bool(checks) and all(ok for _, ok, _ in checks)
    say("%d of %d held. %s" % (sum(ok for _, ok, _ in checks), len(checks) or 7,
                               "A CLEAN RACE" if clean else "NOT A CLEAN RACE"))
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
