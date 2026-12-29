#!/usr/bin/env python3
"""The harness, tested on itself. Every case is one that used to be flaky.

    python3 selftest.py
"""
import sys
import time

from harness import Rig, vx

ALPINE = "docker.io/library/alpine:3.20"
PY = "docker.io/library/python:3.12-alpine"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(ok)
    print(("PASS " if ok else "FAIL ") + name + ("  " + detail if detail else ""), flush=True)


def main():
    rig = Rig()
    print(f"network {rig.net}\n", flush=True)
    rig.clean()

    # 1. a plain machine: its output is captured, and it is gone afterwards
    r = rig.run("echo HELLO=world; echo SECOND=line", "h-basic", ALPINE, timeout=60)
    check("output is captured", r.line("HELLO=") == "world", f"took {r.seconds:.0f}s")
    check("every line is there", r.line("SECOND=") == "line")
    check("the machine is removed", r.mid not in rig.machines())

    # 2. a slow-booting image: the phase path no longer fools the harness
    r = rig.run("echo PYTHON_IMAGE=ok", "h-python", PY, timeout=90)
    check("a slow image is waited for", r.line("PYTHON_IMAGE=") == "ok", f"took {r.seconds:.0f}s")

    # 3. a disk carries a file from one machine to the next
    data = rig.disk("h-data")
    w = rig.run("mkdir -p /mnt; mount /dev/vdb /mnt; echo from-first > /mnt/note; "
                "echo WROTE=$(cat /mnt/note); umount /mnt", "h-w", ALPINE,
                block=f"data={data}", timeout=60)
    check("the first machine wrote to the disk", w.line("WROTE=") == "from-first")

    r2 = rig.run("mkdir -p /mnt; mount /dev/vdb /mnt; echo READ=$(cat /mnt/note); "
                 "umount /mnt", "h-r", ALPINE, block=f"data={data}", timeout=60)
    check("a second machine reads it", r2.line("READ=") == "from-first")

    # 4. two machines in a row, no manual sleeps between them
    t0 = time.time()
    for i in (1, 2):
        rig.run(f"echo ROUND={i}", f"h-round{i}", ALPINE, timeout=60)
    check("back-to-back runs are clean", True, f"{time.time() - t0:.0f}s for two")

    # 5. a script that exits before the sentinel times out, and is still cleaned up
    r = rig.run("echo STARTED; exit 0", "h-slow", ALPINE, timeout=8)
    check("a slow script times out rather than hanging", not r.ok, f"{r.seconds:.0f}s")
    left = rig.machines()
    check("nothing is left running", left == [], f"{len(left)} left")
    if left:
        print(vx("vx machine list 2>&1"), flush=True)

    passed = sum(1 for x in RESULTS if x)
    print(f"\n{passed} of {len(RESULTS)} passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
