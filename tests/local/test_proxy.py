"""The promise, tested without a cluster.

These run in about three seconds on any machine with Python 3.9 or later: no
virtax, no KVM, no vendor key, no network. They cover the part of Viltrum that
holds the budget, because that is the part a stranger can check for themselves.

    python3 -m unittest discover -s tests/local -v
"""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PROXY = os.path.join(ROOT, "proxy.py")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Proxy:
    """A proxy process with its own port and ledger."""

    def __init__(self, cap=500, ledger=None, delay=0.0, fresh=True, upstream=None, extra=None):
        self.port = free_port()
        self.ledger = ledger or os.path.join(
            os.environ.get("TMPDIR", "/tmp"), "viltrum-ledger-%d" % self.port)
        env = dict(os.environ, PORT=str(self.port), CAP_TOKENS=str(cap),
                   LEDGER_PATH=self.ledger, STUB_DELAY=str(delay))
        env.update(extra or {})
        if fresh:
            env["LEDGER_FRESH"] = "1"
        if upstream:
            env["UPSTREAM"] = upstream
        else:
            env.pop("UPSTREAM", None)
        self.proc = subprocess.Popen([sys.executable, "-u", PROXY], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.wait_up()

    def wait_up(self, seconds=10):
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.3):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("the proxy did not come up on port %d" % self.port)

    def post(self, body, timeout=30):
        req = urllib.request.Request(
            "http://127.0.0.1:%d/v1/chat/completions" % self.port,
            data=json.dumps(body).encode(),
            headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def state(self):
        with urllib.request.urlopen("http://127.0.0.1:%d/state" % self.port, timeout=5) as r:
            return json.loads(r.read().decode())

    def lines(self):
        if not os.path.exists(self.ledger):
            return []
        out = []
        with open(self.ledger) as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
        return out

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class TheCap(unittest.TestCase):
    """A budget the caller cannot exceed."""

    def setUp(self):
        self.p = Proxy(cap=200)
        self.addCleanup(self.p.stop)

    def test_a_call_under_the_cap_is_allowed(self):
        code, body = self.p.post({"prompt": "x", "max_tokens": 50})
        self.assertEqual(code, 200)
        self.assertIn("usage", body)

    def test_an_oversized_ask_is_clamped_not_refused(self):
        code, _ = self.p.post({"prompt": "x", "max_tokens": 100000})
        self.assertEqual(code, 200)
        line = self.p.lines()[-1]
        # asked stays as the caller wrote it; clamped says we rewrote it
        self.assertEqual(line["asked"], 100000)
        self.assertTrue(line["clamped"], "a million-token ask was not clamped")
        self.assertLessEqual(line["spent"], 200)

    def test_the_cap_holds_under_a_flood(self):
        for _ in range(40):
            self.p.post({"prompt": "x", "max_tokens": 50})
        st = self.p.state()
        self.assertLessEqual(st["spent"], 200)
        self.assertGreater(st["refused"], 0)

    def test_parallel_calls_cannot_spend_the_same_budget(self):
        # The stub is told to take its time, which is what a real vendor does.
        p = Proxy(cap=200, delay=0.6)
        self.addCleanup(p.stop)
        with ThreadPoolExecutor(max_workers=10) as ex:
            list(ex.map(lambda _: p.post({"prompt": "x", "max_tokens": 50}), range(10)))
        st = p.state()
        self.assertLessEqual(st["spent"], 200, "the cap was overrun by parallel calls")
        self.assertGreaterEqual(st["refused"], 1)
        self.assertEqual(st["reserved"], 0, "a reservation was never released")


class TheLedger(unittest.TestCase):

    def setUp(self):
        self.p = Proxy(cap=500)
        self.addCleanup(self.p.stop)

    def test_one_line_per_call_with_the_fields_a_bill_needs(self):
        self.p.post({"prompt": "x", "max_tokens": 10})
        self.p.post({"prompt": "x", "max_tokens": 10})
        lines = self.p.lines()
        self.assertEqual(len(lines), 2)
        for key in ("call", "verdict", "tokens_in", "tokens_out", "asked",
                    "clamped", "spent", "spent_usd", "cap"):
            self.assertIn(key, lines[0])

    def test_no_prompt_text_is_stored(self):
        secret = "the-agent-was-told-to-do-something-private"
        self.p.post({"prompt": secret, "max_tokens": 10})
        with open(self.p.ledger) as f:
            raw = f.read()
        self.assertNotIn(secret, raw)

    def test_a_second_proxy_continues_the_bill(self):
        self.p.post({"prompt": "x", "max_tokens": 10})
        first = self.p.lines()[-1]["spent_usd"]
        self.p.stop()
        p2 = Proxy(cap=500, ledger=self.p.ledger, fresh=False)
        self.addCleanup(p2.stop)
        self.assertEqual(p2.state()["spent_usd"], first,
                         "the second proxy did not seed its dollars from the disk")
        self.assertEqual(p2.state()["spent"], 0,
                         "the budget should be fresh for a new run")


if __name__ == "__main__":
    unittest.main(verbosity=2)
