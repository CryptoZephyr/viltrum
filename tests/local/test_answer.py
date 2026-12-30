#!/usr/bin/env python3
"""The page shows the answer, never the thinking, and the ledger still counts both.

A real press was answered by a model that thought for two minutes, ran out of tokens, and
had its thinking printed on the page. Each test here sends a reply through the real proxy
and the real demo server, and reads what a browser would get.

    python3 -m unittest discover -s tests/local -p test_answer.py -v
"""
import json
import os
import re
import sys
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
from test_proxy import Proxy, free_port  # noqa: E402
import demo  # noqa: E402

SECRET = "the user wants 150 words so let me count"


class Vendor(BaseHTTPRequestHandler):
    """Streams the pieces it was given, then the bill."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        s = self.server

        def event(**e):
            self.wfile.write(b"data: " + json.dumps(dict(e, model="m")).encode() + b"\n\n")
            self.wfile.flush()
        for piece in s.pieces:
            time.sleep(s.pause)
            event(choices=[{"delta": piece if isinstance(piece, dict) else {"content": piece}}])
        event(choices=[{"delta": {}, "finish_reason": s.finish}])
        event(choices=[], usage={"prompt_tokens": 64, "completion_tokens": s.tokens})
        self.wfile.write(b"data: [DONE]\n\n")


class ThePage(unittest.TestCase):

    def press(self, pieces, finish="stop", tokens=300, pause=0, seconds=60):
        """One press of the button: the raw reply, its events, the proxy, and how long it took."""
        def serve(handler):
            srv = ThreadingHTTPServer(("127.0.0.1", free_port()), handler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            return srv, "http://127.0.0.1:%d" % srv.server_address[1]
        vendor, vendor_url = serve(Vendor)
        vendor.pieces, vendor.finish, vendor.tokens, vendor.pause = pieces, finish, tokens, pause
        p = Proxy(cap=5000, upstream=vendor_url)
        self.addCleanup(p.stop)
        was = demo.PROXY, demo.ANSWER_SECONDS
        self.addCleanup(lambda: (setattr(demo, "PROXY", was[0]), setattr(demo, "ANSWER_SECONDS", was[1])))
        demo.PROXY, demo.ANSWER_SECONDS = "http://127.0.0.1:%d" % p.port, seconds
        demo.RATE.clear()
        demo.RATE["_all"] = []
        _, url = serve(demo.Handler)
        started = time.time()
        with urllib.request.urlopen(urllib.request.Request(url + "/api/ask", b""), timeout=20) as r:
            raw = r.read().decode()
        took = time.time() - started
        return raw, [json.loads(l[5:]) for l in raw.splitlines() if l.startswith("data:")], p, took

    def ledger(self, p):
        """The one line of the call, once the proxy has read the vendor to the end."""
        end = time.time() + 10
        while time.time() < end and not p.lines():
            time.sleep(0.05)
        line, = p.lines()
        self.assertEqual(p.state()["reserved"], 0)
        return line

    def test_a_reply_that_ends_while_thinking_shows_none_of_it(self):
        raw, events, p, _ = self.press(["<think>", SECRET, " " + SECRET], finish="length", tokens=1200)
        self.assertNotIn("the user wants", raw)
        self.assertNotIn("think>", raw)
        self.assertFalse([e for e in events if "text" in e])
        self.assertEqual((events[-1]["answered"], events[-1]["stopped"]), (False, "length"))
        line = self.ledger(p)
        self.assertEqual((line["tokens_in"], line["tokens_out"], line["counted"], line["spent"]),
                         (64, 1200, "vendor", 1264))

    def test_a_model_that_never_stops_thinking_is_cut_and_still_billed_in_full(self):
        raw, events, p, took = self.press(["<think>"] + [SECRET] * 25, pause=0.1, seconds=1, tokens=900)
        self.assertLess(took, 2)
        self.assertNotIn("the user wants", raw)
        self.assertEqual((events[-1]["answered"], events[-1]["stopped"]), (False, "slow"))
        line = self.ledger(p)
        self.assertEqual((line["tokens_in"], line["tokens_out"], line["counted"]), (64, 900, "vendor"))

    def test_the_answer_after_the_thinking_is_shown_whole(self):
        reply = "<think>" + SECRET + "</think>\n\nA budget is a limit, and 1 < 2."
        for pieces in ([reply], list(reply), [reply[i:i + 5] for i in range(0, len(reply), 5)]):
            raw, events, p, _ = self.press(pieces)
            self.assertNotIn("the user wants", raw)
            self.assertEqual("".join(e.get("text", "") for e in events), "A budget is a limit, and 1 < 2.")
            self.assertEqual((events[-1]["answered"], events[-1]["stopped"]), (True, ""))
            self.assertEqual(self.ledger(p)["tokens_out"], 300)

    def test_thinking_in_a_field_of_its_own_is_not_shown(self):
        for field in ("reasoning_content", "reasoning"):
            raw, events, p, _ = self.press([{field: SECRET}, {"content": "Spend less"}, {"content": " <"}])
            self.assertNotIn("the user wants", raw)
            self.assertEqual("".join(e.get("text", "") for e in events), "Spend less <")
            self.assertEqual(self.ledger(p)["tokens_out"], 300)

    def test_the_page_has_words_for_every_way_a_reply_stops(self):
        with open(os.path.join(ROOT, "site", "index.html"), encoding="utf-8") as f:
            page = f.read()
        for name in ("NOTHING", "CUT"):
            table = re.search(r"const %s = \{(.*?)\};" % name, page, re.S).group(1)
            self.assertEqual(set(re.findall(r"(\w+): \"", table)), {"slow", "length", "broken"})

    def test_the_button_and_the_proxy_agree_on_the_first_model(self):
        with open(os.path.join(ROOT, "demo-supervise.sh"), encoding="utf-8") as f:
            script = f.read()
        self.assertEqual(re.search(r'FIRST_MODEL="\$\{FIRST_MODEL:-(.*?)\}"', script).group(1), demo.MODEL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
