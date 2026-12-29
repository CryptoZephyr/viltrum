#!/usr/bin/env python3
"""Warden: an open-source supervisor for agents you don't control.

One agent machine, walled off from the internet. One metering proxy on the same
network, holding the agent's only route out. A hard cap, enforced at the proxy
before the upstream is reached, and a ledger line for every call.

    python3 viltrum.py --cap 8 --calls 12

Everything is driven over SSH to a virtax cluster running on a nested VM.
"""
import argparse
import base64
import gzip
import json
import os
import re
import shlex
import subprocess
import time

LOCAL = os.environ.get("VIRTAX_LOCAL") == "1"
SSH = [] if LOCAL else ["ssh", "-o", "StrictHostKeyChecking=no", "-p", "2222", "ubuntu@127.0.0.1"]
API = os.environ.get("VIRTAX_API", "10.0.2.15")
KEY_FILE = os.environ.get("VIRTAX_KEY_FILE", "/home/ubuntu/virtax-one/.virtax-state/api-key")
ENV = (f'export PATH=$HOME/.local/bin:$PATH; export VIRTAX_API={API}; '
       f'export VIRTAX_API_KEY=$(cat {KEY_FILE}); ')
HERE = os.path.dirname(os.path.abspath(__file__))


def vx(script: str, timeout: int = 300) -> str:
    full = ENV + script
    argv = (["bash", "-lc", full] if LOCAL else SSH + ["bash -lc " + shlex.quote(full)])
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return (p.stdout or "") + (p.stderr or "")


def net_id() -> str:
    out = vx("vx network list 2>/dev/null")
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0].startswith("net_"):
            return parts[0]
    out = vx("vx network create --name warden 2>&1")
    for line in out.splitlines():
        for tok in line.split():
            if tok.startswith("net_"):
                return tok
    raise SystemExit("could not make a network: " + out)


def disk_for(name: str, image: str) -> str:
    made = False
    for _ in range(40):
        out = vx("vx disk list 2>/dev/null")
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[0].startswith("dsk_") and parts[1] == name and "ready" in parts:
                return parts[0]
        if not made:
            vx(f"vx disk from-image {image} --name {name} 2>&1")
            made = True
        time.sleep(3)
    raise SystemExit(f"disk {name} never became ready")


def list_machines() -> dict:
    """Every machine's name by its id."""
    return {l.split()[0]: l.split()[1] for l in vx("vx machine list 2>/dev/null").splitlines()
            if l.startswith("mch_")}


def remove_machines(ids, timeout: int = 150) -> list:
    """Stop machines and wait until they are gone. Returns any that would not go.

    A machine can't be removed while it is still stopping, and it holds its disks until
    it is gone, so a removal is asked for again until the machine leaves the list.
    """
    left, said = list(ids), ""
    for m in left:
        vx(f"vx machine stop {m} >/dev/null 2>&1")
    end = time.time() + timeout
    while left:
        for m in left:
            said = vx(f"vx machine remove {m} 2>&1").strip() or said
        time.sleep(2)
        there = list_machines()
        left = [m for m in left if m in there]
        if left and time.time() > end:
            print(f"still there after {timeout}s: {', '.join(left)}. The last answer: {said[-300:]}", flush=True)
            break
    if ids:
        time.sleep(4)  # the disks are let go a moment after the machine
    return left


def drop_machines(names) -> None:
    remove_machines([m for m, name in list_machines().items() if name in names])


def remove_all_machines() -> None:
    remove_machines(list(list_machines()))


def drop_all() -> None:
    """Clear the cluster: every machine, then every disk. A test run owns it."""
    remove_all_machines()
    out = vx("vx disk list 2>/dev/null")
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0].startswith("dsk_"):
            vx(f"vx disk remove {parts[0]} >/dev/null 2>&1")
    time.sleep(4)


def packed(script: str, path: str = "/tmp/run.sh") -> str:
    """A script as one command: compressed, base64, unpacked in the machine and run.

    Nothing in it is expanded by the shells it passes through on the way. It is
    compressed because a single argument stops at 128 KiB, and the proxy travels in it.
    """
    blob = base64.b64encode(gzip.compress(script.encode(), mtime=0)).decode()
    return (f"B={blob}; echo $B | base64 -d 2>/dev/null | gunzip > {path} 2>/dev/null || "
            f"B=$B python3 -c \"import base64,gzip,os;open('{path}','wb').write("
            f"gzip.decompress(base64.b64decode(os.environ['B'])))\"; /bin/sh {path}")


def create(disk: str, net: str, name: str, script: str, egress: str, mem: str = "256M",
           block: str = "") -> str:
    out = ""
    mid = ""
    runner = packed(script)
    extra = f"--block {block} " if block else ""
    for attempt in range(4):
        out = vx(
            f"vx machine create {disk} --kind oci --cpus 1 --memory {mem} "
            f"--net eth0={net} --egress eth0={egress} {extra}--name {name} "
            f"--command /bin/sh -- -c {shlex.quote(runner)} 2>&1 | grep -E 'ID:|error'"
        )
        for line in out.splitlines():
            if "ID:" in line:
                mid = line.split()[-1]
        if mid:
            break
        if "has the disk as a block" in out:
            # Only the machine that holds it goes. Clearing them all once took the proxy
            # out from under the agent that was about to use it.
            wanted = [disk] + ([block.split("=", 1)[1]] if block else [])
            remove_machines([m for m in list_machines()
                             if any(d in vx(f"vx machine get {m} 2>/dev/null") for d in wanted)])
            time.sleep(4)
            continue
        break
    if not mid:
        raise SystemExit(f"{name} did not start: {out}")
    for _ in range(40):
        info = vx(f"vx machine get {mid} 2>/dev/null")
        # The phase reads as a path, such as "stopped → running": the last
        # step is where the machine is now.
        m = re.search(r"Phase:\s*(.+)", info)
        phase = m.group(1).split("→")[-1].strip() if m else ""
        if phase == "running":
            time.sleep(2)
            return mid
        time.sleep(2)
    raise SystemExit(f"{name} never reached running")


def machine_logs(mid: str, tries: int = 6) -> str:
    """Read a machine's log, waiting out the moment its phase is unsettled."""
    out = ""
    for _ in range(tries):
        out = vx(f"vx machine logs {mid} 2>&1")
        if "cannot do this in the phase" not in out:
            return out
        time.sleep(3)
    return out


def machine_ip(mid: str) -> str:
    info = vx(f"vx machine get {mid} 2>/dev/null")
    m = re.search(r"10\.64\.\d+\.\d+", info)
    return m.group(0) if m else ""


STUB_UPSTREAM = r"""import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOT = {"in": 0, "out": 0}

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a):
        pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            asked = int(json.loads(raw).get("max_tokens") or 50)
        except Exception:
            asked = 50
        out = min(max(asked, 1), 5000)
        TOT["in"] += 10
        TOT["out"] += out
        print("USAGE in=%d out=%d" % (TOT["in"], TOT["out"]), flush=True)
        body = json.dumps({"id": "up", "content": "UPSTREAM_REPLY",
                           "usage": {"input_tokens": 10, "output_tokens": out}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

ThreadingHTTPServer(("127.0.0.1", 9090), H).serve_forever()
"""


# Everything proxy.py imports from this repo goes into its machine with it.
PROXY_FILES = ("meter.py", "anthropic_adapter.py", "proxy.py")


def ledger_disk(name: str = "wbill") -> str:
    """The disk the ledger lives on, so it outlives the proxy machine."""
    out = vx("vx disk list 2>/dev/null")
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].startswith("dsk_") and parts[1] == name and "ready" in parts:
            return parts[0]
    made = vx(f"vx disk create 1G --name {name} 2>&1")
    new_id = ""
    for tok in made.split():
        if tok.startswith("dsk_"):
            new_id = tok.strip(",.:")
    if not new_id:
        raise SystemExit("could not make the ledger disk: " + made)
    for _ in range(20):
        time.sleep(3)
        lst = vx("vx disk list 2>/dev/null")
        for line in lst.splitlines():
            parts = line.split()
            if parts and parts[0] == new_id and "ready" in parts:
                return new_id
    raise SystemExit(f"ledger disk {new_id} never became ready")


def start_proxy(net: str, cap: int, upstream: str = "", api_key: str = "", egress: str = "none",
                prices: str = "", disk_name: str = "wprox-py", fresh: bool = True,
                stub_delay: float = 0.0, name: str = "wprox", env: dict = None):
    disk = disk_for(disk_name, "docker.io/library/python:3.12-alpine")
    ldisk = ledger_disk()
    pre = ("mkdir -p /mnt; mount /dev/vdb /mnt 2>/dev/null; "
           "echo LEDGER_LINES_AT_START=$(wc -l < /mnt/ledger.jsonl 2>/dev/null || echo 0); ")
    if upstream == "stub":
        pre += ("cat > /tmp/up.py <<'UP'\n" + STUB_UPSTREAM + "UP\n"
                "python3 /tmp/up.py & sleep 1; ")
        upstream = "http://127.0.0.1:9090"
    script = (
        pre
        + "".join("cat > /tmp/%s <<'PROXY'\n%sPROXY\n" % (name, open(os.path.join(HERE, name)).read())
                  for name in PROXY_FILES)
        + "export CAP_TOKENS=" + str(cap) + "\n"
        + "export LEDGER_PATH=/mnt/ledger.jsonl\n"
        + ("export LEDGER_FRESH=1\n" if fresh else "")
        + ("export PRICES_JSON=" + shlex.quote(prices) + "\n" if prices else "")
        + ("export UPSTREAM=" + upstream + "\n" if upstream else "")
        + ("export API_KEY=" + api_key + "\n" if api_key else "")
        + ("export STUB_DELAY=" + str(stub_delay) + "\n" if stub_delay else "")
        + "".join("export %s=%s\n" % (k, shlex.quote(v)) for k, v in (env or {}).items())
        + "python3 /tmp/proxy.py\n"
    )
    mid = create(disk, net, name, script, egress, block=f"data={ldisk}")
    ip = ""
    for _ in range(10):
        ip = machine_ip(mid)
        if ip:
            break
        time.sleep(2)
    time.sleep(5)  # let the proxy bind its port before the agent starts
    return mid, ip


def run_agent(net: str, proxy_ip: str, calls: int, max_tokens: int = 0, model: str = "") -> str:
    disk = disk_for("wagent-alp", "docker.io/library/alpine:3.20")
    if model:
        # A real vendor expects the OpenAI chat shape; the stub answers to /v1/messages.
        body = json.dumps({"model": model, "max_tokens": max_tokens or 64,
                           "messages": [{"role": "user", "content": "step"}]})
        path = "/v1/chat/completions"
    else:
        body = '{"prompt":"step"' + (',"max_tokens":%d}' % max_tokens if max_tokens else '}')
        path = "/v1/messages"
    loop = (
        f"i=0; while [ $i -lt {calls} ]; do i=$((i+1)); "
        f"wget -T20 -q -O /tmp/out --post-data={shlex.quote(body)} "
        f"http://{proxy_ip}:8080{path} >/dev/null 2>&1; "
        f'echo "AGENT call=$i rc=$? body=$(cat /tmp/out 2>/dev/null)"; done; '
        "echo AGENT done; sleep 90"
    )
    return create(disk, net, "wagent", loop, "none")


def ledger(proxy_mid: str) -> list:
    out = vx(f"vx machine logs {proxy_mid} 2>&1")
    recs = []
    for line in out.splitlines():
        if "LEDGER " in line:
            try:
                recs.append(json.loads(line.split("LEDGER ", 1)[1]))
            except Exception:
                pass
    return recs


def load_env_file(path: str) -> dict:
    """KEY=VALUE lines, the same file the deploy guide tells you to write."""
    out = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Run one agent inside a wall, metered and capped.")
    ap.add_argument("--cap", type=int, default=500, help="token budget for this run")
    ap.add_argument("--calls", type=int, default=12, help="how many calls the agent makes")
    ap.add_argument("--upstream", default="", help="OpenAI-compatible base URL; empty answers from a local stub")
    ap.add_argument("--model", default="", help="the model the agent asks for")
    ap.add_argument("--max-tokens", type=int, default=0, help="what each call asks for; the cap clamps it")
    ap.add_argument("--api-key-file", default="", help="file with UPSTREAM, MODEL, API_KEY, PRICES_JSON")
    ap.add_argument("--prices", default="", help='JSON: {"model": [in_per_mtok, out_per_mtok]}')
    ap.add_argument("--keep-ledger", action="store_true",
                    help="append to the ledger already on the disk instead of starting a new one")
    args = ap.parse_args()

    env = load_env_file(args.api_key_file) if args.api_key_file else {}
    upstream = args.upstream or env.get("UPSTREAM", "")
    model = args.model or env.get("MODEL", "")
    key = env.get("API_KEY", "")
    prices = args.prices or env.get("PRICES_JSON", "")

    net = net_id()
    drop_machines({"wprox", "wagent", "wprox-py", "wagent-alp"})
    time.sleep(6)

    proxy_mid, proxy_ip = start_proxy(
        net, args.cap, upstream=upstream, api_key=key,
        egress="all" if upstream else "none",
        prices=prices, fresh=not args.keep_ledger)
    print(f"network {net}")
    print(f"proxy   {proxy_ip}  budget {args.cap} tokens  upstream {upstream or 'local stub'}")

    agent_mid = run_agent(net, proxy_ip, args.calls, args.max_tokens, model)
    print(f"agent   {agent_mid}  egress none  model {model or 'stub shape'}")

    time.sleep(10)
    recs = ledger(proxy_mid)
    allowed = [r for r in recs if r["verdict"] == "allowed"]
    refused = [r for r in recs if r["verdict"] == "refused"]
    spent = max([r.get("spent", 0) for r in recs] or [0])
    print("\nledger")
    print(f"  calls seen {len(recs)}, allowed {len(allowed)}, refused {len(refused)}")
    print(f"  tokens in {sum(r.get('tokens_in', 0) for r in allowed)}, "
          f"tokens out {sum(r.get('tokens_out', 0) for r in allowed)}, spent {spent} of {args.cap}")
    print(f"  cap held: {'yes' if spent <= args.cap and refused else 'no'}")


if __name__ == "__main__":
    main()
