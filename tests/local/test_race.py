"""The race without a cluster: one cap between copies, a stop that keeps the bill, and the rules
that decide whether a race was clean. Each copy is an address on this machine's loopback."""
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import race  # noqa: E402
import viltrum  # noqa: E402
from test_proxy import free_port  # noqa: E402

COPIES = {"127.0.0.%d" % (n + 1): "copy-%d" % n for n in range(1, 5)}


def many_loopbacks():
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.2", 0))
        return True
    except OSError:
        return False


class Vendor(BaseHTTPRequestHandler):
    """Writes 20 words over a second, whoever is listening, and bills 10 in and 20 out."""
    words, gap, full = 20, 0.05, False

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.server.calls += 1
        if self.full:
            self.send_response(429)
            self.send_header("content-length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        frames = [{"choices": [{"delta": {"content": "w "}}]}] * self.words + [
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": self.words}}]
        for f in frames:
            time.sleep(self.gap)
            try:
                self.wfile.write(b"data: " + json.dumps(f).encode() + b"\n\n")
                self.wfile.flush()
            except OSError:
                pass


@unittest.skipUnless(many_loopbacks(), "this system has one loopback address")
class OneCap(unittest.TestCase):

    def start(self, cap=100000, env=None, **traits):
        self.vendor = v = ThreadingHTTPServer(("127.0.0.1", free_port()), type("V", (Vendor,), traits))
        v.calls, v.daemon_threads = 0, True
        threading.Thread(target=v.serve_forever, daemon=True).start()
        self.addCleanup(v.server_close)
        self.addCleanup(v.shutdown)
        self.port = free_port()
        self.ledger = os.path.join(tempfile.mkdtemp(), "ledger")
        env = dict(os.environ, PORT=str(self.port), CAP_TOKENS=str(cap), LEDGER_PATH=self.ledger,
                   UPSTREAM="http://127.0.0.1:%d" % v.server_address[1], **(env or {}))
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "race_proxy.py")], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for _ in range(100):
            try:
                self.http("127.0.0.1", "GET", "/state")
                break
            except OSError:
                time.sleep(0.05)
        self.host(names=COPIES)

    def http(self, ip, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20, source_address=(ip, 0))
        try:
            c.request(method, path, json.dumps(body) if body is not None else None)
            r = c.getresponse()
            return r.status, r.read().decode()
        except http.client.RemoteDisconnected:
            return 0, ""
        finally:
            c.close()

    def host(self, **what):
        self.assertEqual(self.http("127.0.0.1", "POST", "/race", what)[0], 200)

    def look(self):
        return json.loads(self.http("127.0.0.1", "GET", "/race?a=0")[1])

    def call(self, n, limit=100):
        return self.http("127.0.0.%d" % (n + 1), "POST", "/v1/messages",
                         {"model": "m", "stream": True, "max_tokens": limit, "messages": []})

    def until(self, test, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            got = test()
            if got:
                return got
            time.sleep(0.05)
        self.fail("it never happened")

    def test_each_copy_is_told_its_own_thing_and_only_once_it_is_named(self):
        self.start()
        self.host(instructions={"copy-1": "one way", "copy-2": "another"})
        self.assertIn("one way", self.http("127.0.0.2", "GET", "/go")[1])
        self.assertIn("another", self.http("127.0.0.3", "GET", "/go")[1])
        self.assertIn("wait", self.http("127.0.0.9", "GET", "/go")[1])

    def test_the_copies_can_not_steer_or_read_the_race(self):
        self.start()
        self.assertEqual(self.http("127.0.0.2", "GET", "/race?a=0")[0], 404)
        self.assertEqual(self.http("127.0.0.2", "GET", "/state")[0], 404)
        self.http("127.0.0.2", "POST", "/race", {"stopped": ["copy-2"]})
        self.assertEqual(self.call(2)[0], 200)

    def test_a_machine_with_no_name_can_not_spend(self):
        self.start()
        self.assertEqual(self.call(8)[0], 0)
        self.assertEqual(self.vendor.calls, 0)

    def test_four_copies_share_one_cap(self):
        self.start(cap=900)
        with ThreadPoolExecutor(12) as pool:
            codes = [c for c, _ in pool.map(lambda i: self.call(i % 4 + 1), range(12))]
        state = self.until(lambda: (lambda s: s if not s["reserved"] else None)(self.look()["state"]))
        self.assertGreater(codes.count(429), 0, "nothing was refused, so the cap was not tested")
        self.assertGreater(codes.count(200), 1)
        self.assertLessEqual(state["peak"], 900)
        self.assertGreater(state["peak"], state["spent"])
        self.assertEqual(state["spent"], 30 * codes.count(200))

    def test_a_stopped_copys_open_call_is_charged_what_the_vendor_bills(self):
        self.start()
        with ThreadPoolExecutor(1) as pool:
            pool.submit(self.call, 1, 5000)
            held = self.until(lambda: self.look()["state"]["reserved"])
            self.assertGreater(held, 5000)
            self.host(stopped=["copy-1"])
            # Nothing goes back while the vendor is still writing.
            self.assertEqual(self.look()["state"]["reserved"], held)
            state = self.until(lambda: (lambda s: s if not s["reserved"] else None)(self.look()["state"]))
        self.assertEqual(state["spent"], 30)
        line = json.loads(race.read(self.ledger))
        self.assertEqual((line["copy"], line["stopped"], line["counted"], line["tokens_in"], line["tokens_out"]),
                         ("copy-1", True, "vendor", 10, 20))

    def test_a_stopped_copy_starts_nothing_new(self):
        self.start()
        self.host(stopped=["copy-1"])
        self.assertEqual(self.call(1)[0], 0)
        self.assertEqual(self.call(2)[0], 200)
        self.assertEqual(self.vendor.calls, 1)

    def test_a_copy_stopped_in_the_queue_for_a_full_vendor_pays_nothing(self):
        self.start(env={"FALLBACKS": json.dumps([{"model": "m"}] * 50), "FULL_WAIT": "0.3"}, full=True)
        with ThreadPoolExecutor(1) as pool:
            pool.submit(self.call, 1)
            self.until(lambda: self.vendor.calls)
            self.host(stopped=["copy-1"])
            state = self.until(lambda: (lambda s: s if not s["reserved"] else None)(self.look()["state"]), 3)
        self.assertEqual(state["spent"], 0)
        self.assertLess(self.vendor.calls, 6)


class TheRules(unittest.TestCase):
    """judge() on a made-up race, clean first and then with one thing wrong at a time."""

    def setUp(self):
        self.names = ["copy-1", "copy-2"]
        go = "GO claude=pid 3 started 20 doors=shut,shut,shut"
        self.events = [dict(e, i=i) for i, e in enumerate([
            {"kind": "host", "stopped": [], "open": {}, "held": 0},
            {"kind": "agent", "copy": "copy-1", "text": go},
            {"kind": "agent", "copy": "copy-2", "text": go},
            {"kind": "ledger", "copy": "copy-1", "call": 1, "verdict": "allowed", "tokens_in": 5,
             "tokens_out": 5, "counted": "vendor"},
            {"kind": "host", "stopped": ["copy-2"], "open": {"2": "copy-2"}, "held": 40},
            {"kind": "ledger", "copy": "copy-2", "call": 2, "verdict": "allowed", "tokens_in": 5,
             "tokens_out": 9, "counted": "vendor", "stopped": True}])]
        self.patches = {n: ["--- before", "+++ after", "+x"] for n in self.names}
        self.state = {"peak": 90, "spent": 24, "reserved": 0}
        self.winner = "copy-1"

    def failed(self):
        return [what for what, ok, _ in race.judge(self.names, "READY claude=pid 3 started 20", self.events,
                                                   self.patches, self.winner, self.state, 100) if not ok]

    def test_a_clean_race(self):
        self.assertEqual(self.failed(), [])

    def test_a_copy_that_changed_nothing_is_not_an_attempt(self):
        self.patches["copy-2"] = []
        self.assertEqual(self.failed(), ["every copy made a real attempt"])

    def test_a_peak_over_the_cap_fails_though_the_end_is_under_it(self):
        self.state["peak"] = 101
        self.assertEqual(self.failed(), ["spent plus held never passed the cap"])

    def test_an_open_call_with_no_line_fails(self):
        self.events.pop()
        self.assertIn("every stopped call was charged and the rest of its hold went back", self.failed())

    def test_a_call_begun_after_the_stop_fails(self):
        self.events.append(dict(self.events[-1], i=6, call=3))
        self.assertEqual(self.failed(), ["no stopped copy started another call"])

    def test_a_copy_stopped_later_is_held_to_its_own_stop(self):
        line = {"kind": "ledger", "verdict": "allowed", "tokens_in": 5, "tokens_out": 5, "counted": "vendor"}
        self.names.append("copy-3")
        self.patches["copy-3"] = ["+x"]
        self.events.insert(3, dict(self.events[2], copy="copy-3"))
        self.events += [dict(line, copy="copy-3", call=3),      # its first edit, after the others stopped
                        {"kind": "host", "stopped": ["copy-2", "copy-3"], "open": {"4": "copy-3"}, "held": 9},
                        dict(line, copy="copy-3", call=4)]
        self.events = [dict(e, i=i) for i, e in enumerate(self.events)]
        self.assertEqual(self.failed(), [])
        self.events.append(dict(line, copy="copy-3", call=5, i=99))
        self.assertEqual(self.failed(), ["no stopped copy started another call"])

    def test_a_copy_that_was_never_stopped_fails(self):
        self.events[4]["stopped"] = []
        self.assertIn("no stopped copy started another call", self.failed())

    def test_an_open_door_or_a_restarted_agent_fails(self):
        self.events[2]["text"] = "GO claude=pid 4 started 99 doors=shut,OPEN,shut"
        self.assertEqual(self.failed(), ["every copy carried on from the reading",
                                         "no copy reaches anything outside"])

    def test_no_winner_fails(self):
        self.winner = ""
        self.assertIn("one passed the tests, checked from outside", self.failed())


class TheDriver(unittest.TestCase):

    def setUp(self):
        self.asked, self.left = [], {}
        real = viltrum.vx
        viltrum.vx = self.vx
        self.addCleanup(setattr, viltrum, "vx", real)
        self.cluster = race.Cluster(tempfile.mkdtemp(), say=lambda text: None)

    def vx(self, script, timeout=300):
        self.asked.append(script)
        verb = re.match(r"vx (machine|disk|point|network) (\S+) ?(\S*)", script).groups()
        if verb[1] in ("create", "copy", "from-image", "capture"):
            kind = "pnt" if verb[1] == "capture" else {"machine": "mch", "disk": "dsk", "network": "net"}[verb[0]]
            new = "%s_%04x" % (kind, len(self.asked))
            self.left[new] = 1              # how often a removal is refused first
            return "ID: " + new
        if verb[1] == "get":
            return "Phase: running\ndsk_ffff"
        if verb[1] == "remove":
            if self.left.get(verb[2], 0) > 0:
                self.left[verb[2]] -= 1
                return "error: in use"
            self.left.pop(verb[2], None)
        if verb[1] == "list":
            return "ID NAME\nmch_other other\n" + "\n".join(self.left)
        return "ok"

    def test_every_copy_is_made_with_egress_none(self):
        self.cluster.network()
        point, disk = self.cluster.capture("mch_1")
        for n in range(4):
            self.cluster.carry_on(point, disk, "copy-%d" % n)
        made = [a for a in self.asked if "--point" in a]
        self.assertEqual(len(made), 4)
        for command in made:
            self.assertIn("--egress eth0=none", command)
        self.assertEqual(len({re.search(r"create (\S+)", c).group(1) for c in made}), 4, "a disk was shared")

    def test_cleaning_removes_what_it_made_and_nothing_else(self):
        self.cluster.network()
        point, disk = self.cluster.capture("mch_1")
        self.cluster.carry_on(point, disk, "copy")
        made = list(self.cluster.made)
        race.time, was = type("T", (), {"sleep": lambda s: None, "time": time.time}), race.time
        try:
            self.assertEqual(self.cluster.clean(), [])
        finally:
            race.time = was
        removed = {a.split()[3] for a in self.asked if " remove " in a}
        self.assertEqual(removed, set(made))
        self.assertEqual(self.left, {})

    def test_the_prepared_project_is_broken_and_each_copy_has_its_own_repair(self):
        told = json.loads(race.read(race.RACE, "instructions.json"))
        self.assertEqual(len(set(told)), race.COPIES)
        with tempfile.TemporaryDirectory() as d:
            for name in race.FILES:
                os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
                with open(os.path.join(d, name), "w") as f:
                    f.write(race.read(race.RACE, "project", name))
            said = subprocess.run(["sh", os.path.join(d, "check.sh")], capture_output=True, text=True).stdout
        self.assertIn("FAILED (failures=2)", said)
        self.assertTrue(said.strip().endswith("SOME_TESTS_FAIL"))

    def others(self, edits_after, winner="copy-1", patience=300):
        """Who was stopped, in which order, when each copy's first edit lands at the nth look."""
        looks, stops = {}, []

        def run(mid, script):
            looks[mid] = looks.get(mid, 0) + 1
            text = "new" if looks[mid] > edits_after[mid] else "old"
            return "TAKE%sTAKE" % race.base64.b64encode(text.encode()).decode()
        clock = [0]
        real = race.time, race.FIRST_EDIT
        self.addCleanup(lambda: [setattr(race, "time", real[0]), setattr(race, "FIRST_EDIT", real[1])])
        race.time = type("T", (), {"time": lambda: clock[0],
                                   "sleep": lambda s: clock.__setitem__(0, clock[0] + s)})
        race.FIRST_EDIT = patience
        self.cluster.run, self.cluster.stop = run, lambda mids: None
        meter = type("M", (), {"set": lambda s, stopped: stops.append(list(stopped)), "poll": lambda s: None})()
        names = sorted(edits_after)
        after = race.stop_the_others(self.cluster, meter, lambda text: None, names, winner,
                                     {n: n for n in names}, "old")
        return stops, after

    def test_the_others_stop_at_once_but_a_copy_may_finish_its_first_edit(self):
        stops, after = self.others({"copy-1": 0, "copy-2": 0, "copy-3": 4})
        self.assertEqual(stops, [["copy-2"], ["copy-2", "copy-3"]])
        self.assertEqual(after, {"copy-1": "new", "copy-2": "new", "copy-3": "new"})

    def test_a_copy_that_never_edits_is_stopped_in_the_end(self):
        stops, after = self.others({"copy-1": 0, "copy-2": 10 ** 6}, patience=20)
        self.assertEqual((stops, after["copy-2"]), ([["copy-2"]], "old"))

    def test_without_a_winner_everyone_stops_at_once(self):
        stops, _ = self.others({"copy-1": 0, "copy-2": 10 ** 6}, winner="")
        self.assertEqual(stops, [["copy-1", "copy-2"]])

    def test_a_repair_that_passes_by_luck_does_not_win(self):
        once = "ALL_TESTS_PASS\n"
        for said, wins in ((once * 3, True), (once + "SOME_TESTS_FAIL\n", False), (once, False)):
            self.cluster.run = lambda mid, script: said
            self.assertEqual(race.host_check(self.cluster, "mch_1")[0], wins)

    def test_the_scripts_fit_in_the_command_that_starts_a_machine(self):
        for script in (race.agent_script("10.64.0.2"), race.proxy_script(1, "https://v", "k"), race.prep_script()):
            self.assertLess(len(viltrum.packed(script)), 131072)
            self.assertEqual(subprocess.run(["sh", "-n"], input=script, text=True).returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
