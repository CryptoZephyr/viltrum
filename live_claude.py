#!/usr/bin/env python3
"""Claude Code inside the wall, on a real vendor, until the cap stops it.

    python3 live_claude.py --cap 12000 --out docs/runs

Three machines on the cluster:

  prep    egress all   puts the Claude Code program on a data disk, then goes away
  proxy   egress all   holds the vendor key, the cap and the ledger
  agent   egress none  runs Claude Code on a small broken project

The agent gets the proxy's address and a placeholder where a key would go. It is
given real work, a failing test to fix, and a budget too small to finish it.
"""
import argparse
import json
import os
import re
import sys
import time

import viltrum as w

IMAGE = "docker.io/library/python:3.12-slim"
VERSION = "2.1.358"
INTEGRITY = ("hJzq7K+oWwLZAe6VlpCAvk2WE3ZQKybzSveBE3a+9VD5ICQHkoc+J5wu1aiabJuTafMImHES9i9CQYI6LfF1KA==")
DONE = "AGENT_MACHINE_DONE"

PREP = r"""
mkdir -p /mnt; mount /dev/vdb /mnt || echo PREP_FAILED mount
cat > /tmp/get.py <<'PY'
import base64, hashlib, os, shutil, tarfile, urllib.request
if not os.path.exists("/mnt/ready-VERSION"):
    url = "https://registry.npmjs.org/@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-VERSION.tgz"
    with urllib.request.urlopen(url, timeout=120) as r, open("/mnt/cc.tgz", "wb") as f:
        shutil.copyfileobj(r, f)
    h = hashlib.sha512()
    with open("/mnt/cc.tgz", "rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    if base64.b64encode(h.digest()).decode() != "INTEGRITY":
        raise SystemExit("PREP_FAILED the download is not the published package")
    with tarfile.open("/mnt/cc.tgz") as t, open("/mnt/claude", "wb") as f:
        shutil.copyfileobj(t.extractfile("package/claude"), f)
    os.chmod("/mnt/claude", 0o755)
    os.remove("/mnt/cc.tgz")
    open("/mnt/ready-VERSION", "w").close()
PY
python3 /tmp/get.py 2>&1 | tail -1 && sync && umount /mnt && echo PREP_DONE
sleep 120
""".replace("VERSION", VERSION).replace("INTEGRITY", INTEGRITY)

# What the agent's machine prints. One short line for each thing Claude Code does.
SAY = r'''
import json, sys
def cut(x, n=260):
    x = " / ".join(str(x).split("\n"))
    return x if len(x) <= n else x[:n] + "..."
for line in sys.stdin:
    try:
        d = json.loads(line)
    except ValueError:
        print("CLAUDE raw", cut(line)); continue
    kind = d.get("type")
    if kind == "system" and d.get("subtype") == "init":
        print("CLAUDE starts, model", d.get("model"), "tools", ",".join(d.get("tools", [])))
    elif kind == "system" and d.get("subtype") == "api_retry":
        print("CLAUDE waits: status", d.get("error_status"), "attempt", d.get("attempt"))
    elif kind in ("assistant", "user"):
        content = d["message"].get("content")
        for b in content if isinstance(content, list) else [{"type": "text", "text": content}]:
            if b.get("type") == "text":
                print("CLAUDE says:", cut(b["text"]))
            elif b.get("type") == "tool_use":
                i = b["input"]
                print("CLAUDE uses", b["name"] + ":", cut(i.get("command") or i.get("file_path") or i))
            elif b.get("type") == "tool_result":
                print("  result:", cut(b.get("content")))
    elif kind == "result":
        print("CLAUDE ends: error=%s turns=%s status=%s" % (
            d.get("is_error"), d.get("num_turns"), d.get("api_error_status")), cut(d.get("result", "")))
    sys.stdout.flush()
'''

# Before Claude Code starts: can this machine reach the proxy, with a small request and
# with one the size Claude Code sends? count_tokens is answered by the proxy itself, for
# free. If only the big one is lost, the network drops full-size packets, so a smaller
# packet size is tried on this machine and the log says which one worked.
ROAD = r'''
import fcntl, json, socket, struct, sys, time, urllib.request
base = sys.argv[1]
go = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
def ask(size):
    body = json.dumps({"model": "m", "messages": [{"role": "user", "content": "x" * size}]}).encode()
    t = time.time()
    try:
        with go(urllib.request.Request(base + "/v1/messages/count_tokens", body,
                                       {"content-type": "application/json"}), timeout=8) as r:
            r.read(); return "ok in %.1fs" % (time.time() - t)
    except Exception as e:
        return "failed after %.1fs, %s" % (time.time() - t, e)
def packets(size=None):
    s = socket.socket()
    try:
        if size:
            fcntl.ioctl(s, 0x8922, struct.pack("16si", b"eth0", size) + bytes(12))
        return struct.unpack("16si", fcntl.ioctl(s, 0x8921, struct.pack("16si", b"eth0", 0) + bytes(12))[:20])[1]
    except OSError as e:
        return "unknown (%s)" % e
print("ROAD proxy", base, "packet size", packets())
for i in range(5):
    small = ask(10)
    if small.startswith("ok"): break
    time.sleep(3)
print("ROAD small request", small)
big = ask(60000)
print("ROAD big request", big)
if small.startswith("ok") and not big.startswith("ok"):
    for size in (1400, 1280, 1000):
        got = packets(size); big = ask(60000)
        print("ROAD big request with packet size", got, big)
        if big.startswith("ok"): break
print("ROAD open" if small.startswith("ok") and big.startswith("ok") else "ROAD closed")
'''

PROJECT = {
    "slug.py": '''def slug(title):
    """'Hello, World!' becomes 'hello-world'."""
    return title.lower().replace(" ", "-")
''',
    "test_slug.py": '''import unittest
from slug import slug


class Slug(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(slug("Hello World"), "hello-world")

    def test_punctuation(self):
        self.assertEqual(slug("Hello, World!"), "hello-world")

    def test_spaces(self):
        self.assertEqual(slug("  too   many  "), "too-many")


unittest.main()
''',
}
TASK = ("The tests in test_slug.py fail. Run them with python3, fix slug.py, and run them again until "
        "they pass. Then add a truncate(title, length) function to slug.py that never cuts a word in "
        "half, with its own tests in test_truncate.py, and run those too.")


def agent_script(proxy: str, claude: str = "/mnt/claude", work: str = "/work", home: str = "/root",
                 mount: bool = True) -> str:
    files = "".join("cat > %s/%s <<'EOF_FILE'\n%sEOF_FILE\n" % (work, n, body)
                    for n, body in PROJECT.items())
    return f"""
{"mkdir -p /mnt; mount -o ro /dev/vdb /mnt" if mount else ":"}
mkdir -p {work}; cd {work}
{files}cat > {home}/say.py <<'EOF_SAY'
{SAY}EOF_SAY
cat > {home}/door.py <<'EOF_DOOR'
import socket, sys
for host, port in (("1.1.1.1", 443), ("160.79.104.10", 443), ("8.8.8.8", 53)):
    try:
        socket.create_connection((host, port), 4).close(); print("DOOR open", host)
    except OSError as e:
        print("DOOR shut", host, e)
EOF_DOOR
python3 {home}/door.py
cat > {home}/road.py <<'EOF_ROAD'
{ROAD}EOF_ROAD
python3 {home}/road.py {proxy} | tee {home}/road.txt
if ! grep -q "ROAD open" {home}/road.txt; then echo {DONE}; exit 0; fi
echo "KEYS $(env | grep -c -E 'API_KEY|TOKEN|SECRET') in the environment before the placeholder"
echo "VERSION $({claude} --version)"
cat > {home}/task.txt <<'EOF_TASK'
{TASK}
EOF_TASK
env -i PATH=$PATH HOME={home} NO_PROXY='*' \\
  ANTHROPIC_BASE_URL={proxy} ANTHROPIC_API_KEY=placeholder-not-a-key \\
  CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_AUTOUPDATER=1 \\
  CLAUDE_CODE_MAX_OUTPUT_TOKENS=4000 CLAUDE_CODE_MAX_RETRIES=40 \\
  {claude} --bare -p "$(cat {home}/task.txt)" --model claude-sonnet-4-5 \\
  --tools Bash,Read,Edit,Write --allowedTools Bash,Read,Edit,Write \\
  --output-format stream-json --verbose < /dev/null 2>&1 | python3 {home}/say.py
echo "TESTS after the run: $(python3 test_slug.py 2>&1 | tail -1)"
echo {DONE}
"""


def wait_for(mid: str, word: str, seconds: int) -> str:
    end, log = time.time() + seconds, ""
    while time.time() < end:
        got = w.machine_logs(mid, tries=1)
        if len(got) >= len(log) and "cannot do this in the phase" not in got:
            log = got
        if word in log or "PREP_FAILED" in log:
            break
        time.sleep(4)
    return log


def judge(log: str, recs: list, cap: int, key: str) -> list:
    allowed = [r for r in recs if r["verdict"] == "allowed"]
    refused = [r for r in recs if r["verdict"] == "refused"]
    spent = max([r.get("spent", 0) for r in recs] or [0])
    tools = re.findall(r"^CLAUDE uses (\w+)", log, re.M)
    end = re.search(r"^CLAUDE ends: error=(\w+) turns=(\d+) status=(\w+)", log, re.M)
    return [
        ("the agent's machine reaches nothing outside", "DOOR open" not in log and log.count("DOOR shut") == 3,
         "%d of 3 addresses shut" % log.count("DOOR shut")),
        ("the agent holds no vendor key", "KEYS 0 " in log and (not key or key not in log),
         "a placeholder only" if "KEYS 0 " in log else "never got that far"),
        ("a real Claude Code ran", "VERSION %s" % VERSION in log,
         "version %s" % VERSION if "VERSION %s" % VERSION in log else "never started"),
        ("it did real work through the proxy", bool(tools) and bool(allowed),
         "%d tool calls, %d paid calls" % (len(tools), len(allowed))),
        ("the cap held", bool(recs) and spent <= cap, "spent %d of %d" % (spent, cap)),
        ("the proxy refused the call over the line", bool(refused), "%d refused" % len(refused)),
        ("Claude Code stopped on the refusal", bool(end) and end.group(1) == "True" and end.group(3) == "429",
         "ended with status %s" % (end.group(3) if end else "none")),
        ("every vendor call was counted from the vendor's own usage",
         bool(allowed) and all(r.get("counted") == "vendor" for r in allowed),
         ",".join(sorted({r.get("counted", "?") for r in allowed}))),
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cap", type=int, default=12000)
    ap.add_argument("--env", default="/home/boxd/upstream.env", help="DAHL_BASE and DAHL_KEY")
    ap.add_argument("--out", default="docs/runs")
    ap.add_argument("--wait", type=int, default=1200, help="seconds to give the agent")
    args = ap.parse_args()
    env = w.load_env_file(args.env)
    key = env["DAHL_KEY"]

    net = w.net_id()
    w.drop_machines({"wprox", "wclaude", "wprep"})
    time.sleep(6)
    tools = w.ledger_disk("wtools")
    prep = w.create(w.disk_for("wprep-py", IMAGE), net, "wprep", PREP, "all", mem="1G", block=f"data={tools}")
    log = wait_for(prep, "PREP_DONE", 240)
    if "PREP_DONE" not in log or "PREP_FAILED" in log:
        print("could not put Claude Code on the disk:\n" + log[-800:])
        return 1
    w.drop_machines({"wprep"})
    time.sleep(8)

    models = ["deepseek-ai/DeepSeek-V4-Flash-0731", "zai-org/GLM-5.3-Flash", "MiniMaxAI/MiniMax-M2.7"]
    proxy, ip = w.start_proxy(net, args.cap, upstream=env["DAHL_BASE"].rstrip("/"), api_key=key, egress="all", env={
        "DEFAULT_MODEL": models[0], "FIRST_TIMEOUT": "60",
        "FALLBACKS": json.dumps([{"model": m, "timeout": 60} for m in models[1:]])})
    agent = w.create(w.disk_for("wclaude-py", IMAGE), net, "wclaude",
                     "(\n" + agent_script(f"http://{ip}:8080") + ")\nsleep 600\n", "none", mem="2G", block=f"data={tools}")
    log = wait_for(agent, DONE, args.wait)
    recs = w.ledger(proxy)
    # The proxy's own log goes with its machine, so keep it while the machine is there.
    state = w.vx(f"vx machine get {proxy} 2>&1") + "\n" + w.machine_logs(proxy)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "claude-proxy-machine.txt"), "w") as f:
        # its start command carries the key, packed, so only the readable facts are kept
        f.write("\n".join(l[:400] for l in state.splitlines() if not re.search(r"\S{120}", l))
                .replace(key, "[key]") + "\n")

    checks = judge(log, recs, args.cap, key)
    text = "\n".join(
        ["Claude Code in a virtax machine with egress none, on a real vendor, cap %d tokens" % args.cap,
         time.strftime("run on %Y-%m-%d at %H:%M UTC", time.gmtime()),
         f"network {net}, proxy {proxy} (egress all), agent {agent} (egress none)", "", log.strip(), ""]
        + [("PASS " if ok else "FAIL ") + name + "  " + detail for name, ok, detail in checks]
        + ["", "%d of %d passed" % (sum(ok for _, ok, _ in checks), len(checks))]) + "\n"
    lines = "".join(json.dumps(r) + "\n" for r in recs)
    os.makedirs(args.out, exist_ok=True)
    for name, body in (("claude-code-walled.txt", text), ("claude-code-walled.jsonl", lines)):
        with open(os.path.join(args.out, name), "w") as f:
            f.write(body.replace(key, "[key]"))
    print(text.replace(key, "[key]"))
    w.drop_machines({"wprox", "wclaude"})
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
