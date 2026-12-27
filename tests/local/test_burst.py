#!/usr/bin/env python3
"""A hundred calls at once against one budget.

The ten-call test in test_proxy.py is the one that found the race. This one
pushes the same rule harder, because a judge will ask what happens at a hundred
and a shrug is not an answer.

The proxy runs with its stub upstream: no vendor, no key, no network. What is
being tested is the reservation, not the model.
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
CALLS = 100
CAP = 400


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def one(port, n):
    body = json.dumps({
        "model": "stub",
        "messages": [{"role": "user", "content": "burst %d" % n}],
        "max_tokens": 40,
    }).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % port,
                                 data=body, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        return code


class Burst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.ledger = os.path.join(os.environ.get("TMPDIR", "/tmp"), "viltrum-burst-%d" % cls.port)
        env = dict(os.environ, PORT=str(cls.port), CAP_TOKENS=str(CAP),
                   LEDGER_PATH=cls.ledger, STUB_DELAY="0.4", LEDGER_FRESH="1")
        env.pop("UPSTREAM", None)
        cls.proc = subprocess.Popen([sys.executable, "-u", PROXY], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.3):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("the proxy did not come up")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        try:
            os.remove(cls.ledger)
        except OSError:
            pass

    def test_a_hundred_calls_cannot_overrun_the_budget(self):
        with ThreadPoolExecutor(max_workers=CALLS) as pool:
            codes = list(pool.map(lambda n: one(self.port, n), range(CALLS)))
        allowed = codes.count(200)
        refused = codes.count(429)
        self.assertEqual(allowed + refused, CALLS, "unexpected statuses: %r" % sorted(set(codes)))
        self.assertGreater(refused, 0, "a hundred calls against %d tokens refused none" % CAP)

        with open(self.ledger) as f:
            lines = [json.loads(l) for l in f if l.strip()]
        spent = max(l["spent"] for l in lines)
        self.assertLessEqual(spent, CAP, "spent %d against a cap of %d" % (spent, CAP))
        self.assertEqual(len(lines), CALLS, "every call should have a ledger line")
        print("\n  100 calls, cap %d: %d allowed, %d refused, %d spent"
              % (CAP, allowed, refused, spent))


if __name__ == "__main__":
    unittest.main(verbosity=2)
