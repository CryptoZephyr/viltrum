"""Claude Code inside the wall.

The adapter is what makes "any client" true: a Messages request goes out as a chat
request, the reply comes back as a Message, and a stream comes back as Messages
events. These tests run with no cluster: a fake OpenAI-shaped vendor, the proxy,
and a client that speaks Anthropic.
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
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import anthropic_adapter as adapter  # noqa: E402
from test_proxy import Proxy, free_port  # noqa: E402


# --------------------------------------------------------------------------
# The fake vendor: OpenAI shaped, both reply modes, with a tool call in each.
# --------------------------------------------------------------------------
class FakeOpenAI(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        self.last = body
        if body.get("stream"):
            self._stream(body)
        else:
            self._reply(body)

    def _reply(self, body):
        out = {
            "id": "chatcmpl-1", "object": "chat.completion", "model": body.get("model", ""),
            "choices": [{
                "index": 0, "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant", "content": "running the tests",
                    "tool_calls": [{
                        "id": "call_abc", "type": "function",
                        "function": {"name": "Bash", "arguments": json.dumps({"command": "pytest -q"})},
                    }],
                },
            }],
            "usage": {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165},
        }
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _stream(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def frame(obj):
            raw = ("data: " + json.dumps(obj) + "\n\n").encode()
            self.wfile.write(b"%x\r\n" % len(raw) + raw + b"\r\n")
            self.wfile.flush()

        frame({"choices": [{"index": 0, "delta": {"role": "assistant", "content": "checking "}}]})
        frame({"choices": [{"index": 0, "delta": {"content": "the test"}}]})
        frame({"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "id": "call_xyz", "type": "function",
             "function": {"name": "Bash", "arguments": ""}}]}}]})
        frame({"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": '{"command":'}}]}}]})
        frame({"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": '"pytest -q"}'}}]}}]})
        frame({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
        frame({"choices": [], "usage": {"prompt_tokens": 90, "completion_tokens": 30}})
        raw = b"data: [DONE]\n\n"
        self.wfile.write(b"%x\r\n" % len(raw) + raw + b"\r\n")
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()


class TheTranslation(unittest.TestCase):
    """The request and the reply, as objects."""

    def test_a_messages_request_becomes_a_chat_request(self):
        body = {
            "model": "claude-sonnet-4-5", "max_tokens": 1024,
            "system": [{"type": "text", "text": "You are a coding agent."}],
            "tools": [{"name": "Bash", "description": "run a command",
                       "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}}}],
            "messages": [
                {"role": "user", "content": "fix the failing test"},
                {"role": "assistant", "content": [
                    {"type": "text", "text": "I will run it."},
                    {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "pytest"}},
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "toolu_1", "content": "1 failed"},
                ]},
            ],
        }
        out = adapter.to_openai(body, {"claude-sonnet-4-5": "vendor/model"})
        self.assertEqual(out["model"], "vendor/model")
        self.assertEqual(out["messages"][0], {"role": "system", "content": "You are a coding agent."})
        assistant = [m for m in out["messages"] if m["role"] == "assistant"][0]
        self.assertEqual(assistant["tool_calls"][0]["function"]["name"], "Bash")
        self.assertEqual(json.loads(assistant["tool_calls"][0]["function"]["arguments"]),
                         {"command": "pytest"})
        tool = [m for m in out["messages"] if m["role"] == "tool"][0]
        self.assertEqual(tool["tool_call_id"], "toolu_1")
        self.assertEqual(tool["content"], "1 failed")
        self.assertEqual(out["tools"][0]["function"]["parameters"]["type"], "object")

    def test_a_chat_reply_becomes_a_message(self):
        payload = {
            "id": "chatcmpl-1", "model": "vendor/model",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": "running",
                "tool_calls": [{"id": "call_1", "type": "function",
                                "function": {"name": "Bash", "arguments": '{"command":"ls"}'}}]}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }
        msg = adapter.to_anthropic(payload)
        self.assertEqual(msg["type"], "message")
        self.assertEqual(msg["role"], "assistant")
        self.assertEqual(msg["stop_reason"], "tool_use")
        self.assertEqual(msg["content"][0], {"type": "text", "text": "running"})
        tool = msg["content"][1]
        self.assertEqual(tool["type"], "tool_use")
        self.assertEqual(tool["name"], "Bash")
        self.assertEqual(tool["input"], {"command": "ls"})
        self.assertEqual(msg["usage"], {"input_tokens": 10, "output_tokens": 5})

    def test_a_plain_reply_ends_the_turn(self):
        msg = adapter.to_anthropic({"choices": [{"finish_reason": "stop",
                                                 "message": {"content": "done"}}]})
        self.assertEqual(msg["stop_reason"], "end_turn")
        self.assertEqual(msg["content"], [{"type": "text", "text": "done"}])

    def test_a_cut_reply_says_max_tokens(self):
        msg = adapter.to_anthropic({"choices": [{"finish_reason": "length",
                                                 "message": {"content": "half a sen"}}]})
        self.assertEqual(msg["stop_reason"], "max_tokens")


class TheStreamTranslation(unittest.TestCase):

    def _run(self, frames):
        stream = adapter.Stream("msg_1", "vendor/model", 12)
        out = stream.start()
        for frame in frames:
            out += stream.feed(frame)
        out += stream.finish()
        return out, stream

    def _parse(self, out):
        events = []
        for frame in out:
            name = frame.split("\n")[0].replace("event: ", "")
            data = json.loads(frame.split("data: ", 1)[1])
            events.append((name, data))
        return events

    def test_text_then_a_tool_call_opens_two_blocks_in_order(self):
        out, stream = self._run([
            {"choices": [{"delta": {"content": "checking "}}]},
            {"choices": [{"delta": {"content": "the test"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                                    "function": {"name": "Bash", "arguments": ""}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '{"command":'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"ls"}'}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
            {"choices": [], "usage": {"prompt_tokens": 90, "completion_tokens": 30}},
        ])
        events = self._parse(out)
        names = [n for n, _ in events]
        self.assertEqual(names[0], "message_start")
        self.assertEqual(names[-1], "message_stop")
        starts = [d for n, d in events if n == "content_block_start"]
        self.assertEqual([s["content_block"]["type"] for s in starts], ["text", "tool_use"])
        self.assertEqual([s["index"] for s in starts], [0, 1])
        # the tool arguments arrive as fragments and add up to valid json
        pieces = [d["delta"]["partial_json"] for n, d in events
                  if n == "content_block_delta" and d["delta"]["type"] == "input_json_delta"]
        self.assertEqual(json.loads("".join(pieces)), {"command": "ls"})
        text = "".join(d["delta"]["text"] for n, d in events
                       if n == "content_block_delta" and d["delta"]["type"] == "text_delta")
        self.assertEqual(text, "checking the test")
        delta = [d for n, d in events if n == "message_delta"][0]
        self.assertEqual(delta["delta"]["stop_reason"], "tool_use")
        self.assertEqual(delta["usage"]["output_tokens"], 30)
        self.assertEqual(stream.input_tokens, 90)


class ThroughTheProxy(unittest.TestCase):
    """A client that speaks Anthropic, a vendor that does not."""

    def setUp(self):
        self.vendor_port = free_port()
        self.vendor = ThreadingHTTPServer(("127.0.0.1", self.vendor_port), FakeOpenAI)
        threading.Thread(target=self.vendor.serve_forever, daemon=True).start()
        self.addCleanup(self.vendor.shutdown)
        os.environ["MODEL_MAP"] = json.dumps({"claude-sonnet-4-5": "vendor/model"})
        os.environ["DEFAULT_MODEL"] = "vendor/model"
        self.p = Proxy(cap=5000, upstream="http://127.0.0.1:%d" % self.vendor_port)
        self.addCleanup(self.p.stop)

    def _messages(self, stream=False, timeout=20):
        body = {"model": "claude-sonnet-4-5", "max_tokens": 256, "stream": stream,
                "system": "you are a coding agent",
                "tools": [{"name": "Bash", "description": "run",
                           "input_schema": {"type": "object", "properties": {}}}],
                "messages": [{"role": "user", "content": "fix the test"}]}
        req = urllib.request.Request("http://127.0.0.1:%d/v1/messages" % self.p.port,
                                     data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json",
                                              "x-api-key": "not-a-real-key"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode()

    def test_a_messages_call_comes_back_as_a_message(self):
        code, text = self._messages()
        self.assertEqual(code, 200)
        msg = json.loads(text)
        self.assertEqual(msg["type"], "message")
        self.assertEqual(msg["stop_reason"], "tool_use")
        self.assertEqual(msg["content"][1]["name"], "Bash")
        self.assertEqual(msg["content"][1]["input"], {"command": "pytest -q"})
        self.assertEqual(msg["usage"], {"input_tokens": 120, "output_tokens": 45})

    def test_the_meter_counts_it_like_any_other_call(self):
        self._messages()
        time.sleep(0.4)
        st = self.p.state()
        self.assertEqual(st["allowed"], 1)
        self.assertEqual(st["spent"], 165)      # 120 in, 45 out, from the vendor
        line = self.p.lines()[-1]
        self.assertEqual(line["model"], "claude-sonnet-4-5")
        self.assertEqual(line["upstream_model"], "vendor/model")
        # no rate was configured for vendor/model, so the line is unpriced rather
        # than priced at zero
        self.assertIn("cost_usd", line)
        self.assertIsNone(line["cost_usd"])

    def test_a_streamed_messages_call_is_anthropic_events_all_the_way(self):
        code, text = self._messages(stream=True, timeout=30)
        self.assertEqual(code, 200)
        events = [line[7:] for line in text.splitlines() if line.startswith("event: ")]
        self.assertEqual(events[0], "message_start")
        self.assertIn("content_block_start", events)
        self.assertIn("content_block_delta", events)
        self.assertEqual(events[-1], "message_stop")
        self.assertNotIn("choices", text, "an OpenAI frame leaked through to the client")
        payloads = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
        kinds = [p.get("type") for p in payloads]
        self.assertEqual(kinds[0], "message_start")
        self.assertEqual(kinds[-1], "message_stop")
        time.sleep(0.6)
        st = self.p.state()
        self.assertEqual(st["reserved"], 0, "the reservation was never released")
        self.assertGreaterEqual(st["spent"], 90)


if __name__ == "__main__":
    unittest.main(verbosity=2)
