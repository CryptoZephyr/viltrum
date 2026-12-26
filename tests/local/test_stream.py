"""A stream that loses its client must not lose the bill.

The proxy calls the vendor, so the vendor bills for the call even if the client
hangs up half way. The reservation has to be released and the line has to be
written anyway, or a run leaks budget and the bill is short.
"""

import json
import os
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from test_proxy import Proxy, free_port  # noqa: E402


class FakeVendor(BaseHTTPRequestHandler):
    """Streams slowly, the way a reasoning model does."""

    protocol_version = "HTTP/1.1"
    chunks = 24
    gap = 0.12

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            for i in range(self.chunks):
                frame = {"choices": [{"delta": {"content": "tok%d " % i}}]}
                self._chunk("data: " + json.dumps(frame) + "\n\n")
                time.sleep(self.gap)
            usage = {"choices": [], "usage": {"prompt_tokens": 30, "completion_tokens": self.chunks}}
            self._chunk("data: " + json.dumps(usage) + "\n\n")
            self._chunk("data: [DONE]\n\n")
            self._chunk("")
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _chunk(self, text):
        raw = text.encode()
        self.wfile.write(b"%x\r\n" % len(raw) + raw + b"\r\n")
        self.wfile.flush()


class TheStream(unittest.TestCase):

    def setUp(self):
        self.vendor_port = free_port()
        self.vendor = ThreadingHTTPServer(("127.0.0.1", self.vendor_port), FakeVendor)
        threading.Thread(target=self.vendor.serve_forever, daemon=True).start()
        self.addCleanup(self.vendor.shutdown)
        self.p = Proxy(cap=500, upstream="http://127.0.0.1:%d" % self.vendor_port)
        self.addCleanup(self.p.stop)

    def _open_stream_then_hang_up(self, after=1):
        body = json.dumps({"model": "test/model", "stream": True,
                           "messages": [{"role": "user", "content": "x"}],
                           "max_tokens": 100}).encode()
        head = (b"POST /v1/chat/completions HTTP/1.1\r\nHost: localhost\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n")
        s = socket.create_connection(("127.0.0.1", self.p.port), timeout=10)
        s.sendall(head + body)
        got = 0
        while got < after:
            piece = s.recv(256)
            if not piece:
                break
            got += 1
        s.close()

    def test_a_lost_client_still_gets_billed(self):
        self._open_stream_then_hang_up(after=1)
        deadline = time.time() + 12
        line = None
        while time.time() < deadline:
            lines = self.p.lines()
            if lines:
                line = lines[-1]
                break
            time.sleep(0.2)
        self.assertIsNotNone(line, "a call the vendor billed for left no ledger line")
        self.assertEqual(line["verdict"], "allowed")
        self.assertTrue(line.get("client_gone"), "the line should say the client went away")

    def test_a_lost_client_does_not_leak_the_reservation(self):
        self._open_stream_then_hang_up(after=1)
        deadline = time.time() + 12
        while time.time() < deadline:
            if self.p.state()["reserved"] == 0:
                break
            time.sleep(0.2)
        st = self.p.state()
        self.assertEqual(st["reserved"], 0, "the reservation leaked after the client left")
        self.assertGreater(st["spent"], 0, "the call spent nothing, so nothing was counted")


if __name__ == "__main__":
    unittest.main(verbosity=2)
