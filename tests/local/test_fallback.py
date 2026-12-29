#!/usr/bin/env python3
"""A full vendor must not be the end of the call, and the cap must follow it.

    python3 -m unittest discover -s tests/local -p test_fallback.py -v
"""
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_proxy import Proxy, free_port  # noqa: E402


class Vendor(BaseHTTPRequestHandler):
    status, stall = 200, 0

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.seen.append((body["model"], self.headers.get("authorization"), body["max_tokens"]))
        time.sleep(self.stall)
        code = self.server.refuse.get(body["model"], self.status)
        out = min(2000, body["max_tokens"])
        reply = ({"choices": [{"finish_reason": "stop", "message": {"content": "hi"}}],
                  "usage": {"prompt_tokens": 10, "completion_tokens": out}}
                 if code == 200 else {"error": {"code": "model_concurrency"}})
        raw = json.dumps(reply).encode()
        try:
            self.send_response(code)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            pass


class Fallback(unittest.TestCase):

    def vendor(self, refuse=None, **traits):
        v = ThreadingHTTPServer(("127.0.0.1", free_port()), type("V", (Vendor,), traits))
        v.seen, v.refuse = [], refuse or {}
        v.url = "http://127.0.0.1:%d" % v.server_address[1]
        threading.Thread(target=v.serve_forever, daemon=True).start()
        self.addCleanup(v.server_close)
        self.addCleanup(v.shutdown)
        return v

    def proxy(self, first, fallbacks, cap=1000, **env):
        env = dict(env, FALLBACKS=json.dumps(fallbacks), API_KEY="first-key")
        p = Proxy(cap=cap, upstream=first.url, extra=env)
        self.addCleanup(p.stop)
        return p

    def test_a_full_vendor_hands_the_call_to_the_next(self):
        full, spare = self.vendor(refuse={"big": 429, "medium": 429}), self.vendor()
        p = self.proxy(full, [{"model": "medium"}, {"url": spare.url, "model": "small"}])
        code, _ = p.post({"model": "big", "messages": [], "max_tokens": 50})
        self.assertEqual(code, 200)
        line, = p.lines()
        self.assertEqual((line["model"], line["upstream_model"], line["passed_over"]), ("big", "small", 2))
        self.assertEqual(line["spent"], 60)
        self.assertEqual(p.state()["reserved"], 0)
        # The first vendor's key goes back to it for its other model, and nowhere else.
        self.assertEqual([k for _, k, _ in full.seen], ["Bearer first-key"] * 2)
        self.assertEqual(spare.seen, [("small", None, 50)])

    def test_the_cap_holds_on_the_spare(self):
        full, spare = self.vendor(status=429), self.vendor()
        p = self.proxy(full, [{"url": spare.url, "model": "small"}], cap=500)
        codes = [p.post({"model": "big", "messages": []})[0] for _ in range(5)]
        self.assertEqual(codes[0], 200)
        self.assertEqual(codes[-1], 429)
        self.assertLessEqual(p.state()["spent"], 500)

    def test_a_silent_vendor_is_charged_and_then_passed_over(self):
        silent, spare = self.vendor(stall=3), self.vendor()
        p = self.proxy(silent, [{"url": spare.url, "model": "small"}], FIRST_TIMEOUT="0.5")
        code, _ = p.post({"model": "big", "messages": [], "max_tokens": 100})
        self.assertEqual(code, 200)
        first, second = p.lines()
        self.assertEqual((first["verdict"], first["counted"]), ("upstream_error", "held"))
        self.assertEqual((second["verdict"], second["upstream_model"]), ("allowed", "small"))
        self.assertEqual(second["spent"], first["spent"] + 110)

    def test_a_bad_request_is_not_passed_around(self):
        first, spare = self.vendor(status=400), self.vendor()
        p = self.proxy(first, [{"url": spare.url, "model": "small"}])
        self.assertEqual(p.post({"model": "big", "messages": []})[0], 502)
        self.assertEqual(spare.seen, [])

    def test_everyone_down_is_one_free_line(self):
        a, b = self.vendor(status=429), self.vendor(status=503)
        p = self.proxy(a, [{"url": b.url, "model": "small"}])
        self.assertEqual(p.post({"model": "big", "messages": []})[0], 502)
        line, = p.lines()
        self.assertEqual((line["verdict"], line["spent"]), ("upstream_error", 0))

    def test_claude_code_is_told_not_to_retry_at_the_line(self):
        p = self.proxy(self.vendor(), [], cap=20)
        req = urllib.request.Request("http://127.0.0.1:%d/v1/messages?beta=true" % p.port,
                                     data=b'{"model":"m","max_tokens":5,"messages":[]}')
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(req, timeout=10)
        with caught.exception as e:
            self.assertEqual((e.code, e.headers["x-should-retry"]), (429, "false"))
            self.assertEqual(json.loads(e.read())["error"]["type"], "rate_limit_error")


if __name__ == "__main__":
    unittest.main(verbosity=2)
