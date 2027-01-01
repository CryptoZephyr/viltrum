"""How long a reply may take, and what a client is told when one breaks off.

A reply used to be cut 180 seconds after it began, however well it was going, and a Messages
client was then told the turn had ended. Claude Code took that for the end of its work. Now it
is silence that is limited, and a reply that breaks off says so.
"""
import json
import os
import socket
import sys
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_proxy import Proxy, free_port  # noqa: E402


class Vendor(BaseHTTPRequestHandler):
    """Plays one script: a list of (seconds to wait, frame). A str frame is sent as it is."""
    script, refuse = (), 0

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.server.seen.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
        if len(self.server.seen) <= self.refuse:
            self.send_response(429)
            self.send_header("content-length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        try:
            for wait, frame in self.script:
                time.sleep(wait)
                self.wfile.write(frame.encode() if isinstance(frame, str)
                                 else b"data: " + json.dumps(frame).encode() + b"\n\n")
                self.wfile.flush()
        except OSError:
            pass
        self.server.ended.set()


def text(t, **more):
    return {"choices": [dict({"delta": {"content": t}}, **more)]}


def thought(t):
    return {"choices": [{"delta": {"reasoning": t}}]}


STOP = {"choices": [{"delta": {}, "finish_reason": "stop"}]}


def usage(tin, tout):
    return {"choices": [], "usage": {"prompt_tokens": tin, "completion_tokens": tout}}


class Reply(unittest.TestCase):

    def play(self, script, refuse=0, cap=5000, **env):
        self.vendor = v = ThreadingHTTPServer(
            ("127.0.0.1", free_port()), type("V", (Vendor,), {"script": script, "refuse": refuse}))
        v.seen, v.ended, v.daemon_threads = [], threading.Event(), True
        threading.Thread(target=v.serve_forever, daemon=True).start()
        self.addCleanup(v.server_close)
        self.addCleanup(v.shutdown)
        self.p = Proxy(cap=cap, upstream="http://127.0.0.1:%d" % v.server_address[1],
                       extra=dict({"UPSTREAM_TIMEOUT": "1"}, **env))
        self.addCleanup(self.p.stop)

    def ask(self, path="/v1/messages", **more):
        body = dict({"model": "m", "stream": True, "max_tokens": 100,
                     "messages": [{"role": "user", "content": "hi"}]}, **more)
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.p.port, path), json.dumps(body).encode())
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read().decode()

    def line(self):
        end = time.time() + 15
        while time.time() < end:
            if self.p.lines():
                return self.p.lines()[-1]
            time.sleep(0.05)
        self.fail("no ledger line")

    def test_a_reply_longer_than_the_silence_limit_is_finished(self):
        self.play([(0.3, text("w ")) for _ in range(10)] + [(0, STOP), (0, usage(7, 10)), (0, "data: [DONE]\n\n")])
        said = self.ask()
        self.assertIn('"end_turn"', said)
        line = self.line()
        self.assertEqual((line["cut"], line["counted"], line["tokens_in"], line["tokens_out"]),
                         (False, "vendor", 7, 10))

    def test_a_vendor_that_goes_quiet_is_cut_and_the_client_is_told(self):
        self.play([(0, text("half ")), (4, text("late"))])
        said = self.ask()
        self.assertIn("event: error", said)
        self.assertNotIn("message_stop", said)
        line = self.line()
        self.assertEqual((line["cut"], line["why"], line["counted"], line["tokens_out"]),
                         (True, "silent", "held", 100))
        self.assertEqual(self.p.state()["reserved"], 0)

    def test_signs_of_life_without_text_do_not_count_as_writing(self):
        for name, beat in (("comments", ": still here\n\n"), ("half lines", "data: ")):
            with self.subTest(name):
                self.play([(0.2, beat) for _ in range(40)])
                began = time.time()
                self.assertIn("event: error", self.ask())
                self.assertLess(time.time() - began, 4)
                self.assertEqual(self.line()["why"], "silent")

    def test_a_vendor_that_drips_for_ever_meets_the_whole_limit(self):
        self.play([(0.1, text("x")) for _ in range(90)], REPLY_TIMEOUT="2")
        began = time.time()
        self.assertIn("event: error", self.ask())
        self.assertLess(time.time() - began, 5)
        self.assertEqual(self.line()["why"], "too long")

    def test_a_reply_that_just_closes_is_not_an_ending(self):
        self.play([(0, thought("hmm "))])
        self.assertIn("event: error", self.ask())
        self.assertEqual((self.line()["why"], self.line()["tokens_out"]), ("broken", 100))

    def test_a_whole_reply_on_a_line_that_stays_open_keeps_its_count(self):
        self.play([(0, text("done")), (0, STOP), (0, usage(7, 1)), (4, "")])
        self.assertIn('"end_turn"', self.ask())
        line = self.line()
        self.assertEqual((line["cut"], line["counted"], line["tokens_out"]), (False, "vendor", 1))

    def test_the_client_hears_something_while_the_model_thinks(self):
        self.play([(0.2, thought("hmm ")) for _ in range(6)] + [(0, text("ok")), (0, STOP), (0, usage(7, 9))],
                  PING_EVERY="0.5")
        self.assertIn("event: ping", self.ask())

    def test_a_client_that_stops_reading_does_not_hold_up_the_count(self):
        # A stopped machine never says goodbye: its side of the line just fills up.
        self.play([(0, text("x" * 60000)) for _ in range(150)] + [(0, STOP), (0, usage(7, 60)), (0, "data: [DONE]\n\n")],
                  cap=10 ** 8, CLIENT_TIMEOUT="1", UPSTREAM_TIMEOUT="5")
        body = json.dumps({"model": "m", "stream": True, "max_tokens": 10 ** 7, "messages": []}).encode()
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            s.connect(("127.0.0.1", self.p.port))
            s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            line = self.line()
        self.assertTrue(line["client_gone"])
        self.assertEqual((line["counted"], line["tokens_out"]), ("vendor", 60))

    def test_nobody_is_called_for_a_client_that_left(self):
        routes = json.dumps([{"model": "next"}] * 5)
        self.play([(0, text("ok")), (0, STOP), (0, usage(7, 1))], refuse=1, FALLBACKS=routes, FULL_WAIT="1")
        body = json.dumps({"model": "m", "stream": True, "max_tokens": 50, "messages": []}).encode()
        with socket.create_connection(("127.0.0.1", self.p.port)) as s:
            s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            time.sleep(0.3)
        line = self.line()
        self.assertEqual((line["verdict"], line["spent"], len(self.vendor.seen)), ("upstream_error", 0, 1))
        self.assertEqual(self.p.state()["reserved"], 0)

    def test_a_vendor_switch_is_sent_but_cannot_raise_the_limit(self):
        self.play([(0, text("ok")), (0, STOP), (0, usage(7, 1))],
                  VENDOR_OPTIONS=json.dumps({"chat_template_kwargs": {"thinking": False}, "max_tokens": 9000, "n": 5}))
        self.ask()
        sent, = self.vendor.seen
        self.assertEqual((sent["chat_template_kwargs"], sent["max_tokens"], "n" in sent),
                         ({"thinking": False}, 100, False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
