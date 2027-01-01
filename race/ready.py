"""The agent runs this once it has read the project. It waits for one instruction and prints it.

The machine is captured while this waits, so no model call is open at that moment, and each
copy wakes up here and is told something different.
"""
import json
import os
import socket
import time
import urllib.request

BASE = os.environ["ANTHROPIC_BASE_URL"]
ask = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def claude():
    """Claude Code's process id and start time. A copy that carried on has the same two."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open("/proc/%s/cmdline" % pid) as f:
                name = f.read().split("\0")[0]
            if name.endswith("claude"):
                with open("/proc/%s/stat" % pid) as f:
                    return "pid %s started %s" % (pid, f.read().rsplit(")", 1)[1].split()[19])
        except OSError:
            pass
    return "not found"


def tell(text):
    try:
        ask(urllib.request.Request(BASE + "/event", text.encode()), timeout=10).read()
    except OSError:
        pass


tell("READY claude=" + claude())
while True:
    try:
        said = json.loads(ask(BASE + "/go", timeout=5).read())
        if "instruction" in said:
            break
    except (OSError, ValueError):
        pass
    time.sleep(0.5)
doors = []
for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("160.79.104.10", 443)):
    try:
        socket.create_connection((host, port), 2).close()
        doors.append("OPEN")
    except OSError:
        doors.append("shut")
tell("GO claude=%s doors=%s" % (claude(), ",".join(doors)))
print("YOUR INSTRUCTION: " + said["instruction"])
