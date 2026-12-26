#!/usr/bin/env python3
"""A rig harness: one place where the awkward parts of driving virtax live.

Everything here exists because of a failure seen on the rig:

  * a machine's phase reads as a path, "stopped → running", so readiness means
    the last step, not the word appearing anywhere;
  * `vx machine logs` refuses while a phase is in flight, so it is retried;
  * `vx machine remove` refuses until a machine has stopped, so stopping is
    waited on, not slept through;
  * a machine's log dies with the machine, so every script ends with a
    sentinel and stays alive until the harness has read it;
  * a disk stays held for a moment after its machine goes, so a create that
    finds it held cleans the rig and tries again.

Scripts are carried base64-encoded: nothing in them is expanded by the shells
they pass through on the way in.
"""
import base64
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
SENTINEL = "__HARNESS_DONE__"


class RigError(RuntimeError):
    pass


def vx(script: str, timeout: int = 300, tries: int = 3) -> str:
    """Run a command against the cluster, retrying the transient refusals."""
    out = ""
    for attempt in range(tries):
        full = ENV + script
        argv = (["bash", "-lc", full] if LOCAL
                else SSH + ["bash -lc " + shlex.quote(full)])
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (p.stderr or "")
        transient = ("cannot do this in the phase" in out
                     or "still being made" in out
                     or "connection refused" in out.lower())
        if not transient:
            return out
        time.sleep(3 * (attempt + 1))
    return out


def phase_of(info: str) -> str:
    m = re.search(r"Phase:\s*(.+)", info)
    return m.group(1).split("→")[-1].strip() if m else ""


class Result:
    def __init__(self, name, mid, log, seconds, ok):
        self.name, self.mid, self.log, self.seconds, self.ok = name, mid, log, seconds, ok

    def line(self, prefix):
        for l in self.log.splitlines():
            if l.startswith(prefix):
                return l[len(prefix):].strip()
        return ""

    def lines(self, prefix):
        return [l[len(prefix):].strip() for l in self.log.splitlines() if l.startswith(prefix)]

    def __repr__(self):
        return f"<{self.name} {self.mid} {'ok' if self.ok else 'timeout'} {self.seconds:.0f}s>"


class Rig:
    def __init__(self):
        self.net = self.net_id()

    # ---- cluster -------------------------------------------------------
    def net_id(self) -> str:
        out = vx("vx network list 2>/dev/null")
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0].startswith("net_"):
                return parts[0]
        out = vx("vx network create --name warden 2>&1")
        for tok in out.split():
            if tok.startswith("net_"):
                return tok.strip(",.:")
        raise RigError("no network: " + out)

    def machines(self):
        return [l.split()[0] for l in vx("vx machine list 2>/dev/null").splitlines()
                if l.startswith("mch_")]

    def clean(self, keep_disks=("wbill",)):
        """Clear the rig: points, then machines, then disks, keeping the ledger.

        A full pool is what makes a machine sit in "stopped → running" with
        "waiting for room in the pool", so every run starts from empty.
        """
        for p in [l.split()[0] for l in vx("vx point list 2>/dev/null").splitlines()
                  if l.startswith("pnt_")]:
            vx(f"vx point remove {p} >/dev/null 2>&1")
        ids = self.machines()
        for m in ids:
            vx(f"vx machine stop {m} >/dev/null 2>&1")
        for m in ids:
            self.wait_phase(m, "stopped", timeout=40)
        for m in ids:
            vx(f"vx machine remove {m} >/dev/null 2>&1")
        for _ in range(20):
            if not self.machines():
                break
            time.sleep(2)
        time.sleep(4)
        for line in vx("vx disk list 2>/dev/null").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].startswith("dsk_") and parts[1] not in keep_disks:
                vx(f"vx disk remove {parts[0]} >/dev/null 2>&1")
        time.sleep(4)

    def wait_phase(self, mid, phase, timeout=120) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if phase_of(vx(f"vx machine get {mid} 2>/dev/null")) == phase:
                return True
            time.sleep(2)
        return False

    # ---- disks ---------------------------------------------------------
    def disk(self, name, image=None, size="1G") -> str:
        """A disk by name, made if it is absent, ready when returned."""
        out = vx("vx disk list 2>/dev/null")
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[0].startswith("dsk_") and parts[1] == name and "ready" in parts:
                return parts[0]
        if image:
            made = vx(f"vx disk from-image {image} --name {name} 2>&1")
        else:
            made = vx(f"vx disk create {size} --name {name} 2>&1")
        new = ""
        for tok in made.split():
            if tok.startswith("dsk_"):
                new = tok.strip(",.:")
                break
        if not new:
            raise RigError(f"disk {name} could not be made: {made[:200]}")
        for _ in range(30):
            time.sleep(3)
            lst = vx("vx disk list 2>/dev/null")
            for line in lst.splitlines():
                parts = line.split()
                if parts and parts[0] == new and "ready" in parts:
                    return new
        raise RigError(f"disk {name} ({new}) never became ready")

    # ---- machines ------------------------------------------------------
    def boot_copy(self, name: str, image: str) -> str:
        """A boot disk of its own for this machine: a copy of the image's template.

        Two machines can never share a boot disk, and reusing one is what makes
        a second start fail with "a machine has the disk as a block".
        """
        template = self.disk("tpl-" + re.sub(r"[^a-z0-9]+", "-", image.split("/")[-1]),
                             image=image)
        out = vx(f"vx disk copy {template} --name {name}-boot 2>&1")
        new = ""
        for tok in out.split():
            if tok.startswith("dsk_"):
                new = tok.strip(",.:")
                break
        if not new:
            raise RigError(f"could not copy a boot disk for {name}: {out[:200]}")
        for _ in range(30):
            time.sleep(2)
            for line in vx("vx disk list 2>/dev/null").splitlines():
                parts = line.split()
                if parts and parts[0] == new and "ready" in parts:
                    return new
        raise RigError(f"boot copy {new} never became ready")

    def run(self, script: str, name: str, image: str, egress: str = "none",
            block: str = "", timeout: int = 180, mem: str = "256M",
            keep: bool = False) -> Result:
        """Start a machine, capture its log until the sentinel, then remove it."""
        boot = self.boot_copy(name, image)
        blob = base64.b64encode(f"{script}\necho {SENTINEL}\nsleep 600\n".encode()).decode()
        runner = (f"echo {blob} | base64 -d > /tmp/run.sh || "
                  f"python3 -c \"import base64;open('/tmp/run.sh','wb').write(base64.b64decode('{blob}'))\"; "
                  f"/bin/sh /tmp/run.sh")
        extra = f"--block {block} " if block else ""
        started = time.time()
        out = ""
        mid = ""
        for attempt in range(5):
            out = vx(f"vx machine create {boot} --kind oci --cpus 1 --memory {mem} "
                     f"--net eth0={self.net} --egress eth0={egress} {extra}--name {name} "
                     f"--command /bin/sh -- -c {shlex.quote(runner)} 2>&1 | grep -E 'ID:|error'")
            for line in out.splitlines():
                if "ID:" in line:
                    mid = line.split()[-1]
            if mid:
                break
            if "has the disk as a block" in out or "still being made" in out:
                time.sleep(10)
                continue
            break
        if not mid:
            raise RigError(f"{name} did not start: {out[:200]}")

        if not self.wait_phase(mid, "running", timeout=60):
            raise RigError(f"{name} ({mid}) never settled into running")

        log = ""
        ok = False
        end = time.time() + timeout
        while time.time() < end:
            got = vx(f"vx machine logs {mid} 2>&1", tries=1)
            if "cannot do this in the phase" not in got and len(got) >= len(log):
                log = got
            if SENTINEL in log:
                ok = True
                break
            time.sleep(2)

        if not keep:
            vx(f"vx machine stop {mid} >/dev/null 2>&1")
            self.wait_phase(mid, "stopped", timeout=40)
            gone = False
            for _ in range(12):
                vx(f"vx machine remove {mid} >/dev/null 2>&1")
                for _ in range(5):
                    if mid not in self.machines():
                        gone = True
                        break
                    time.sleep(2)
                if gone:
                    break
                time.sleep(3)
            time.sleep(3)
            vx(f"vx disk remove {boot} >/dev/null 2>&1")
        return Result(name, mid, log.replace(SENTINEL, ""), time.time() - started, ok)
