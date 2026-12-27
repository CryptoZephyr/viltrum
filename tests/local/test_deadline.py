#!/usr/bin/env python3
"""A vendor that trickles forever must not hold the reservation.

The socket timeout never fires while bytes keep arriving, which is how a demo call
can hang with the budget held. The proxy now also carries a wall-clock deadline;
this test stands up an upstream that writes one chunk every 300 ms and never stops.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PROXY = os.path.join(ROOT, "proxy.py")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Trickle(BaseHTTPRequestHandler):
    """Never finishes, never stalls long enough to trip a socket timeout."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        chunk = {"choices": [{"delta": {"content": "x"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}}
        try:
            for _ in range(600):
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
                self.wfile.flush()
                time.sleep(0.3)
        except (BrokenPipeError, ConnectionResetError):
            pass


class Deadline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.up_port = free_port()
        cls.up = ThreadingHTTPServer(("127.0.0.1", cls.up_port), Trickle)
        threading.Thread(target=cls.up.serve_forever, daemon=True).start()

        cls.port = free_port()
        cls.ledger = os.path.join(os.environ.get("TMPDIR", "/tmp"), "viltrum-deadline-%d" % cls.port)
        env = dict(os.environ, PORT=str(cls.port), CAP_TOKENS="1000", LEDGER_PATH=cls.ledger,
                   UPSTREAM="http://127.0.0.1:%d/v1/chat/completions" % cls.up_port,
                   UPSTREAM_TIMEOUT="1", LEDGER_FRESH="1")
        env.pop("STUB_DELAY", None)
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
            raise RuntimeError("proxy did not come up")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.up.shutdown()
        try:
            os.remove(cls.ledger)
        except OSError:
            pass

    def _call(self, stream):
        body = json.dumps({"model": "stub", "messages": [{"role": "user", "content": "hi"}],
                           "max_tokens": 500, "stream": stream}).encode()
        req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % self.port,
                                     data=body, headers={"content-type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read()
            code = 200
        except urllib.error.HTTPError as e:
            code = e.code
            e.close()
        took = time.time() - t0
        self.assertLess(took, 8, "the call was not cut at the deadline: %.1fs" % took)
        with urllib.request.urlopen("http://127.0.0.1:%d/state" % self.port, timeout=5) as r:
            state = json.loads(r.read())
        self.assertEqual(state["reserved"], 0, "the hold was not released: %r" % state)
        self.assertLessEqual(state["spent"], state["cap"])
        with open(self.ledger) as f:
            lines = [json.loads(l) for l in f if l.strip()]
        self.assertEqual(len(lines), 1, "a cut call still needs its ledger line")
        os.remove(self.ledger)
        return code, took, lines[0]

    def test_a_stream_is_cut_and_the_hold_released(self):
        code, took, line = self._call(True)
        self.assertEqual(code, 200)
        self.assertTrue(line.get("cut"), "the line should say the stream was cut: %r" % line)
        print("\n  stream cut after %.1fs, one ledger line, hold released" % took)

    def test_a_plain_call_is_cut_too(self):
        code, took, line = self._call(False)
        self.assertEqual(code, 502, "a plain call past the deadline should fail loudly")
        self.assertEqual(line.get("verdict"), "upstream_error")
        print("\n  plain call cut after %.1fs, 502, one ledger line" % took)


if __name__ == "__main__":
    unittest.main(verbosity=2)
