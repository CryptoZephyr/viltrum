#!/usr/bin/env python3
"""Every way the cap was found to leak, each held against the vendor's own bill.

The ledger cannot be the witness here: in most of these leaks it was the ledger
that was wrong. So the fake vendor keeps its own count of what it generated and
would charge for, and every test compares the cap with that number.

The vendor behaves the way a real one does. It writes 2,000 tokens unless the
request limits it, it honours whichever limit field is the larger, it writes `n`
replies when asked for `n`, it reports usage in a chat stream only when
`include_usage` is true, and it goes on generating after a client hangs up.

    python3 -m unittest tests.local.test_leaks -v
"""

import json
import os
import socket
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from test_proxy import Proxy, free_port  # noqa: E402

CAP = 500
TALKATIVE = 2000        # what the vendor writes when nothing limits it
PROMPT_TOKENS = 4


class Bill:
    """What the vendor would charge, and what it was sent."""

    def __init__(self):
        self.lock = threading.Lock()
        self.tokens = 0
        self.seen = []

    def add(self, n):
        with self.lock:
            self.tokens += n


class Vendor(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    gap = 0.0           # seconds between stream frames
    mute = False        # never reports usage, whatever it is asked
    deaf = False        # ignores every output limit
    stall = 0.0         # seconds of silence before a plain reply
    wraps = 0           # input tokens the vendor adds to every prompt

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        bill = self.server.bill
        with bill.lock:
            bill.seen.append((self.path, body))
        limits = [int(body[k]) for k in ("max_tokens", "max_completion_tokens", "max_output_tokens")
                  if body.get(k)]
        each = TALKATIVE if (self.deaf or not limits) else min(TALKATIVE, max(limits))
        out = each * int(body.get("n") or 1)
        tin = PROMPT_TOKENS + self.wraps
        bill.add(tin)
        if body.get("stream"):
            self._stream(body, out, tin)
            return
        bill.add(out)
        time.sleep(self.stall)
        if self.path.endswith("/responses"):
            reply = {"id": "resp_1", "object": "response", "status": "completed", "output": [],
                     "usage": {"input_tokens": tin, "output_tokens": out}}
        else:
            reply = {"id": "c1", "choices": [{"index": 0, "finish_reason": "stop",
                                              "message": {"role": "assistant", "content": "tok " * out}}],
                     "usage": {"prompt_tokens": tin, "completion_tokens": out}}
        if self.mute:
            reply.pop("usage")
        raw = json.dumps(reply).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            pass

    def _stream(self, body, out, tin):
        responses = self.path.endswith("/responses")
        self.gone = False
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        for _ in range(out):
            self.server.bill.add(1)
            if responses:
                self._frame({"type": "response.output_text.delta", "delta": "tok "})
            else:
                self._frame({"choices": [{"index": 0, "delta": {"content": "tok "}}]})
            if self.gap:
                time.sleep(self.gap)
        if responses:
            done = {"id": "resp_1", "status": "completed"}
            if not self.mute:
                done["usage"] = {"input_tokens": tin, "output_tokens": out}
            self._frame({"type": "response.completed", "response": done})
            return
        self._frame({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        if not self.mute and (body.get("stream_options") or {}).get("include_usage"):
            self._frame({"choices": [], "usage": {"prompt_tokens": tin,
                                                  "completion_tokens": out}})
        self._raw(b"data: [DONE]\n\n")

    def _frame(self, obj):
        self._raw(("data: " + json.dumps(obj) + "\n\n").encode())

    def _raw(self, raw):
        # A vendor that has started a reply bills for it, listener or not.
        if self.gone:
            return
        try:
            self.wfile.write(raw)
            self.wfile.flush()
        except OSError:
            self.gone = True


class LeakTest(unittest.TestCase):
    """One vendor and one proxy per test, with a cap of 500."""

    def start(self, timeout=None, **traits):
        handler = type("V", (Vendor,), traits)
        self.vendor = ThreadingHTTPServer(("127.0.0.1", free_port()), handler)
        self.vendor.daemon_threads = True
        self.bill = self.vendor.bill = Bill()
        threading.Thread(target=self.vendor.serve_forever, daemon=True).start()
        self.addCleanup(self.vendor.server_close)
        self.addCleanup(self.vendor.shutdown)
        if timeout:
            os.environ["UPSTREAM_TIMEOUT"] = str(timeout)
            self.addCleanup(os.environ.pop, "UPSTREAM_TIMEOUT", None)
        self.p = Proxy(cap=CAP, upstream="http://127.0.0.1:%d" % self.vendor.server_address[1])
        self.addCleanup(self.p.stop)

    def post(self, body, path="/v1/chat/completions"):
        full = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
        if path.endswith("/responses"):
            full = {"model": "m", "input": "hi"}
        full.update(body)
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.p.port, path),
                                     data=json.dumps(full).encode(),
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def settle(self, seconds=15):
        """Wait until nothing is held, then return the proxy's state."""
        end = time.time() + seconds
        while time.time() < end:
            st = self.p.state()
            if st["reserved"] == 0:
                return st
            time.sleep(0.05)
        self.fail("a reservation was never released: %r" % self.p.state())

    def held(self, label):
        """The vendor's bill is inside the cap, and the ledger is not short of it."""
        st = self.settle()
        time.sleep(0.1)
        billed = self.bill.tokens
        print("\n  %s: vendor billed %d, ledger counted %d, cap %d"
              % (label, billed, st["spent"], CAP), flush=True)
        self.assertLessEqual(billed, CAP, "the vendor billed past the cap")
        self.assertGreaterEqual(st["spent"], billed, "the ledger is short of the vendor's bill")
        self.assertLessEqual(st["spent"], CAP, "the ledger passed the cap")
        return st


class TheSixLeaks(LeakTest):

    def test_1_no_limit_in_the_request(self):
        self.start()
        self.post({})
        self.held("no max_tokens")

    def test_2_two_limits_that_disagree(self):
        self.start()
        self.post({"max_tokens": 1, "max_completion_tokens": 5000})
        self.held("max_tokens 1, max_completion_tokens 5000")

    def test_3_many_replies_for_one_ask(self):
        self.start()
        code, body = self.post({"n": 10, "max_tokens": 100})
        self.held("n=10, max_tokens 100")
        self.assertEqual(code, 400)
        self.assertIn("n", json.loads(body)["detail"])
        self.assertEqual(self.bill.seen, [], "a refused call still reached the vendor")

    def test_4_a_stream_told_not_to_report_usage(self):
        self.start()
        for _ in range(10):
            self.post({"stream": True, "stream_options": {"include_usage": False}, "max_tokens": 100})
        self.held("include_usage false, 10 calls")

    def test_5_a_client_that_hangs_up_before_the_usage(self):
        self.start(gap=0.002)
        for _ in range(8):
            body = json.dumps({"model": "m", "stream": True, "max_tokens": 200,
                               "messages": [{"role": "user", "content": "hi"}]}).encode()
            with socket.create_connection(("127.0.0.1", self.p.port), timeout=10) as s:
                s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Type: application/json"
                          b"\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                s.recv(256)
            self.settle()
            time.sleep(0.6)     # let the vendor finish what it had started
        self.held("client hangs up, 8 calls")

    def test_6_a_responses_stream(self):
        self.start()
        for _ in range(10):
            self.post({"stream": True}, "/v1/responses")
        self.held("/v1/responses stream, 10 calls")


class WhatElseCouldLeak(LeakTest):
    """Found while fixing the six."""

    def test_the_input_a_vendor_adds_is_held_too(self):
        # A real DeepSeek call: 91 prompt tokens for a one-line prompt.
        self.start(wraps=87)
        self.post({})
        self.held("vendor adds 87 input tokens")

    def test_a_vendor_that_adds_more_is_learned(self):
        self.start(wraps=200)
        self.post({"max_tokens": 10})
        self.post({"max_tokens": 5000})
        self.held("vendor adds 200, second call")

    def test_a_plain_call_that_times_out_is_charged(self):
        self.start(timeout=1, stall=3)
        for _ in range(4):
            self.post({"max_tokens": 200})
        st = self.held("4 plain calls, each timed out")
        self.assertGreater(st["refused"], 0)
        self.assertEqual(self.p.lines()[0]["verdict"], "upstream_error")

    def test_a_vendor_that_never_reports_usage(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                self.start(mute=True)
                for _ in range(10):
                    self.post({"stream": stream, "max_tokens": 100})
                billed = self.bill.tokens
                st = self.settle()
                self.assertLessEqual(billed, CAP)
                # The input stays our estimate; the reply is counted as it passes.
                self.assertGreaterEqual(st["tokens_out"], billed - 10 * PROMPT_TOKENS)

    def test_a_vendor_that_ignores_the_limit_is_cut(self):
        self.start(deaf=True, gap=0.001)
        self.post({"stream": True, "max_tokens": 100})
        self.settle()
        line = self.p.lines()[-1]
        self.assertTrue(line["cut"])
        self.assertLessEqual(line["tokens_out"], 102)

    def test_only_metered_paths_are_forwarded(self):
        self.start()
        for path in ("/v1/completions", "/v1/embeddings", "/v1/images/generations",
                     "/v1/responses/compact", "/v1/chat/completions/../completions"):
            self.assertEqual(self.post({}, path)[0], 404, path)
        self.assertEqual(self.bill.seen, [])
        self.assertEqual({l["verdict"] for l in self.p.lines()}, {"refused"})

    def test_counting_tokens_is_free(self):
        self.start()
        code, body = self.post({}, "/v1/messages/count_tokens")
        self.assertEqual(code, 200)
        self.assertGreater(json.loads(body)["input_tokens"], 0)
        self.assertEqual(self.bill.seen, [])

    def test_the_vendor_sees_one_limit_and_only_known_fields(self):
        self.start()
        self.post({"max_tokens": 9, "max_output_tokens": 7000, "max_completion_tokens": 8000,
                   "best_of": 1, "use_beam_search": True, "web_search_options": {},
                   "tools": [{"type": "web_search"},
                             {"type": "function", "function": {"name": "ls", "parameters": {}}}]})
        path, sent = self.bill.seen[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(set(sent), {"model", "messages", "tools", "max_tokens"})
        self.assertEqual(sent["max_tokens"], 9)
        self.assertEqual([t["type"] for t in sent["tools"]], ["function"])
        self.assertEqual(self.p.lines()[-1]["dropped"], 3)

    def test_input_the_proxy_cannot_see_is_refused(self):
        self.start()
        for extra in ({"previous_response_id": "resp_0"}, {"conversation": "c"},
                      {"prompt": {"id": "p"}}, {"background": True},
                      {"input": [{"type": "item_reference", "id": "x"}]}):
            self.assertEqual(self.post(extra, "/v1/responses")[0], 400, extra)
        self.assertEqual(self.bill.seen, [])

    def test_an_image_is_left_out_and_named(self):
        self.start()
        self.post({"max_tokens": 5, "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "https://example.com/huge.png"}}]}]})
        self.assertEqual(self.bill.seen[0][1]["messages"][0]["content"],
                         [{"type": "text", "text": "[image_url omitted by the proxy]"}])


class TheMachine(unittest.TestCase):

    def test_every_module_the_proxy_imports_is_shipped_with_it(self):
        import shutil
        import subprocess
        import tempfile
        import viltrum
        root = os.path.dirname(os.path.dirname(HERE))
        with tempfile.TemporaryDirectory() as d:
            for name in viltrum.PROXY_FILES:
                shutil.copy(os.path.join(root, name), d)
            run = subprocess.run([sys.executable, "-c", "import proxy"], cwd=d,
                                 capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_the_proxy_fits_in_the_command_that_starts_it(self):
        import subprocess
        import tempfile
        import viltrum
        root = os.path.dirname(os.path.dirname(HERE))
        whole = "".join(open(os.path.join(root, n)).read() for n in viltrum.PROXY_FILES)
        # one argument stops at 131072 bytes; uncompressed, this one was at 93% of it
        self.assertLess(len(viltrum.packed(whole)), 65536)
        with tempfile.TemporaryDirectory() as d:
            run = subprocess.run(["/bin/sh", "-c", viltrum.packed("echo \"it's $((6*7))\"\n", d + "/run.sh")],
                                 capture_output=True, text=True)
        self.assertEqual(run.stdout, "it's 42\n", run.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
