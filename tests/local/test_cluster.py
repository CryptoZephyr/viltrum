#!/usr/bin/env python3
"""The cluster driver against a small stand-in for `vx`, so it needs no cluster.

The stand-in keeps the three habits of virtax that broke a real run: a machine takes a
while to stop, it can't be removed until it has, and it holds its disks until it is gone.
"""
import contextlib
import io
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

import harness
import viltrum


class Cluster:
    STOPS_IN = 30      # seconds a stop takes, on the clock below

    def __init__(self):
        self.now, self.made, self.machines = 0.0, 0, {}

    def sleep(self, seconds):
        self.now += seconds

    def phase(self, m):
        if m["stop"] is None:
            return "running"
        return "stopped" if self.now >= m["stop"] + self.STOPS_IN else "running → stopped"

    def add(self, name, *disks):
        self.made += 1
        mid = "mch_%020x" % self.made
        self.machines[mid] = {"name": name, "disks": disks, "stop": None}
        return mid

    def names(self):
        return sorted(m["name"] for m in self.machines.values())

    def vx(self, script, timeout=300, tries=3):
        self.now += 0.1
        said = self.answer(script)
        return "" if ">/dev/null 2>&1" in script else said

    def answer(self, script):
        verb, rest = re.match(r"vx machine (\w+) ?(\S*)", script).groups()
        if verb == "list":
            return "ID NAME KIND PHASE\n" + "".join(
                "%s  %s  oci  %s\n" % (i, m["name"], self.phase(m)) for i, m in self.machines.items())
        if verb == "create":
            disks = [rest] + re.findall(r"--block data=(\S+)", script)
            if any(d in m["disks"] for m in self.machines.values() for d in disks):
                return "error: a machine has the disk as a block\n"
            return "ID: " + self.add(re.search(r"--name (\S+)", script).group(1), *disks) + "\n"
        m = self.machines.get(rest)
        if m is None:
            return "error: no such machine\n"
        if verb == "stop":
            m["stop"] = self.now if m["stop"] is None else m["stop"]
        if verb == "remove":
            if self.phase(m) != "stopped":
                return "error: the machine cannot do this in the phase it is in\n"
            del self.machines[rest]
        if verb == "get":
            return "ID: %s\nPhase: %s\nDevices: boot block %s\n" % (rest, self.phase(m), " ".join(m["disks"]))
        return "ok\n"


class TheDriver(unittest.TestCase):

    def setUp(self):
        self.c = c = Cluster()
        was = viltrum.vx, viltrum.time, harness.vx, harness.time
        clock = type("Clock", (), {"sleep": staticmethod(c.sleep), "time": staticmethod(lambda: c.now)})
        viltrum.vx = harness.vx = c.vx
        viltrum.time = harness.time = clock

        def restore():
            viltrum.vx, viltrum.time, harness.vx, harness.time = was
        self.addCleanup(restore)

    def test_a_dropped_machine_is_gone_when_the_call_returns(self):
        self.c.add("wprep", "dsk_a", "dsk_tools")
        self.c.add("wprox", "dsk_b")
        viltrum.drop_machines({"wprep"})
        self.assertEqual(self.c.names(), ["wprox"])

    def test_a_held_disk_costs_only_the_machine_that_holds_it(self):
        self.c.add("wprox", "dsk_b", "dsk_bill")
        self.c.add("wprep", "dsk_a", "dsk_tools")
        viltrum.create("dsk_c", "net_1", "wclaude", "true", "none", block="data=dsk_tools")
        self.assertEqual(self.c.names(), ["wclaude", "wprox"])
        self.assertEqual([self.c.phase(m) for m in self.c.machines.values()], ["running", "running"])

    def test_a_machine_that_will_not_go_is_named(self):
        self.c.STOPS_IN = 10 ** 6
        mid = self.c.add("wclaude", "dsk_a")
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            left = viltrum.remove_machines([mid], timeout=20)
        self.assertEqual(left, [mid])
        self.assertIn(mid, said.getvalue())
        self.assertIn("cannot do this in the phase", said.getvalue())

    def test_the_harness_leaves_nothing_behind(self):
        self.c.add("wclaude", "dsk_a")
        self.c.STOPS_IN = 90
        rig = harness.Rig.__new__(harness.Rig)
        real = self.c.answer
        self.c.answer = lambda s: real(s) if s.startswith("vx machine") else "none\n"
        rig.clean()
        self.assertEqual(rig.machines(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
