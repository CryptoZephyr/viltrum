"""A stream that loses its client must not lose the bill."""
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROXY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "proxy.py")
WORDS = 24


class Vendor(BaseHTTPRequestHandler):
    """Writes a word every 50 ms. Its usage comes at the very end, as a real one's does."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for i in range(WORDS):
                self.say({"choices": [{"delta": {"content": "word%d " % i}}]})
                time.sleep(0.05)
            self.say({"choices": [], "usage": {"prompt_tokens": 30, "completion_tokens": WORDS}})
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            pass

    def say(self, obj):
        self.wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n")
        self.wfile.flush()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Stream(unittest.TestCase):

    def setUp(self):
        vendor = ThreadingHTTPServer(("127.0.0.1", free_port()), Vendor)
        threading.Thread(target=vendor.serve_forever, daemon=True).start()
        self.addCleanup(vendor.server_close)
        self.addCleanup(vendor.shutdown)
        self.port = free_port()
        self.ledger = os.path.join(tempfile.mkdtemp(), "ledger")
        env = dict(os.environ, PORT=str(self.port), CAP_TOKENS="1000", LEDGER_PATH=self.ledger,
                   UPSTREAM="http://127.0.0.1:%d" % vendor.server_address[1])
        proxy = subprocess.Popen([sys.executable, PROXY], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(proxy.wait)
        self.addCleanup(proxy.kill)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
                break
            except OSError:
                time.sleep(0.05)
        self.body = json.dumps({"model": "m", "stream": True, "max_tokens": 100,
                                "messages": [{"role": "user", "content": "x"}]}).encode()

    def state(self):
        with urllib.request.urlopen("http://127.0.0.1:%d/state" % self.port, timeout=5) as r:
            return json.loads(r.read())

    def hang_up(self, rudely):
        """Ask for a stream, read its first word, then go away. A client that closes politely breaks
        a later write with BrokenPipeError. One that crashes breaks it with ConnectionResetError."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n"
                      % len(self.body) + self.body)
            got = b""
            while b"word0" not in got:
                more = s.recv(4096)
                self.assertTrue(more, "the stream ended before its first word")
                got += more
            if rudely:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            else:
                s.shutdown(socket.SHUT_WR)

    def line(self):
        """The first ledger line, or None when none comes in 3 seconds."""
        for _ in range(60):
            if os.path.exists(self.ledger) and os.path.getsize(self.ledger):
                with open(self.ledger) as f:
                    return json.loads(f.readline())
            time.sleep(0.05)
        return None

    def test_a_whole_stream_is_passed_on_and_counted(self):
        req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % self.port, self.body)
        with urllib.request.urlopen(req, timeout=20) as r:
            got = r.read()
        self.assertIn(b"[DONE]", got)
        line = self.line()
        self.assertEqual((line["tokens_in"], line["tokens_out"]), (30, WORDS))
        self.assertFalse(line.get("client_gone"), "this client stayed to the end")

    def check_line(self):
        line = self.line()
        self.assertIsNotNone(line, "a call the vendor billed for left no ledger line")
        self.assertEqual(line["verdict"], "allowed")
        self.assertGreater(line["tokens_out"], 0, "the line says the reply was free")
        self.assertTrue(line.get("client_gone"), "the line should say the client went away")

    def check_hold(self):
        state = self.state()
        self.assertEqual(state["reserved"], 0, "the hold was never given back")
        self.assertGreater(state["spent"], 0, "nothing was counted")

    def test_a_client_that_hangs_up_is_still_counted(self):
        self.hang_up(rudely=False)
        self.check_line()
        self.check_hold()

    def test_a_client_that_crashes_is_still_counted(self):
        self.hang_up(rudely=True)
        self.check_line()
        self.check_hold()


if __name__ == "__main__":
    unittest.main()
