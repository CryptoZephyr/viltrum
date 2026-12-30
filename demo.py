#!/usr/bin/env python3
"""Serve the page and let a visitor spend real tokens through the real proxy.

    python3 demo.py            # page on :8000, proxy on 127.0.0.1:8080

This is not a simulation. A click posts to the proxy on the same machine, the
proxy reserves, forwards to the vendor, counts what came back, and writes a
ledger line. When the budget is gone the visitor sees the same 429 the agent
would see, because it is the same 429.

The proxy's key never leaves this machine: the browser talks to /api/ask here,
and this process talks to 127.0.0.1:8080.
"""

import json
import os
import time
import urllib.error
import urllib.request
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "site")
PAGES = {
    "/": os.path.join(SITE, "index.html"),
    "/index.html": os.path.join(SITE, "index.html"),
    "/terms.html": os.path.join(SITE, "terms.html"),
    "/privacy.html": os.path.join(SITE, "privacy.html"),
    "/docs.html": os.path.join(SITE, "docs.html"),
    "/ds/": os.path.join(SITE, "ds", "index.html"),
    "/ds/index.html": os.path.join(SITE, "ds", "index.html"),
    "/ds/tokens.css": os.path.join(SITE, "ds", "tokens.css"),
    "/ds/components.css": os.path.join(SITE, "ds", "components.css"),
    "/ds/palettes.html": os.path.join(SITE, "ds", "palettes.html"),
}
CSS_PATHS = {"/ds/tokens.css", "/ds/components.css"}

# demo throttle: fifteen calls per visitor per ten minutes, 240 an hour in total
RATE = {"_all": []}
RATE_LOCK = threading.Lock()
RATE_WINDOW = 600
RATE_PER_VISITOR = 15
RATE_PER_HOUR = 240
PROXY = os.environ.get("PROXY_URL", "http://127.0.0.1:8080").rstrip("/")
PORT = int(os.environ.get("DEMO_PORT", "8000"))
# How long one click may take, from the press to the last word. A model that is still
# sending bytes at this point is cut on the page. The proxy reads it to the end anyway,
# so the ledger has every token of it.
ANSWER_SECONDS = float(os.environ.get("ANSWER_SECONDS", "60"))
ASK_TOKENS = int(os.environ.get("ASK_TOKENS", "1200"))
# The fastest when timed on this prompt. demo-supervise.sh has the numbers.
MODEL = os.environ.get("MODEL", "deepseek-ai/DeepSeek-V4-Flash-0731")
# Long enough that the line is reached well inside the fifteen calls a visitor gets.
# A one-sentence answer from the small local model cost 89 tokens, and never got there.
PROMPT = os.environ.get(
    "PROMPT",
    "In about 150 words, in plain prose with no preamble, explain why an agent should "
    "not be trusted with an unlimited budget.")


class Answer:
    """The answer in a reply, without the thinking some models write before it.

    Thinking sits between <think> and </think>, and a tag can arrive in pieces, so
    anything that may be the start of one is kept back until the next piece settles it.
    """
    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.thinking, self.thought, self.shown, self.kept = False, 0, 0, ""

    def feed(self, text):
        """What a visitor may see of this piece, which is often nothing."""
        self.kept += text
        out = ""
        while True:
            tag = self.CLOSE if self.thinking else self.OPEN
            piece, found, after = self.kept.partition(tag)
            if not found:
                # the longest ending that could still grow into the tag; 0 always fits
                tail = next(n for n in range(len(tag) - 1, -1, -1) if piece.endswith(tag[:n]))
                piece, after = piece[:len(piece) - tail], piece[len(piece) - tail:]
            self.kept = after
            if self.thinking:
                self.thought += len(piece)
            else:
                out += piece
            if not found:
                break
            self.thinking = not self.thinking
        return self._show(out)

    def rest(self):
        """At the end of the reply: a kept piece that never became a tag is text."""
        out, self.kept = ("" if self.thinking else self.kept), ""
        return self._show(out)

    def _show(self, out):
        if not self.shown:
            out = out.lstrip()
        self.shown += len(out)
        return out


def for_the_page(lines, deadline):
    """The vendor's stream as events the page can show. The thinking is not in any of them.

    {"text": ...} is the answer, {"thinking": n} counts characters nobody is shown, and
    the last event says whether there was an answer and why the reply stopped.
    """
    answer, usage, model, stopped = Answer(), None, "", "broken"
    try:
        for raw in lines:
            if time.time() > deadline:
                stopped = "slow"
                break
            if not raw.startswith(b"data:"):
                continue
            data = raw[5:].strip()
            if data == b"[DONE]":
                stopped = "" if stopped == "broken" else stopped
                continue
            try:
                got = json.loads(data)
                choice = (got.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
            except (ValueError, AttributeError):
                continue
            usage, model = got.get("usage") or usage, got.get("model") or model
            if choice.get("finish_reason"):
                stopped = "length" if choice["finish_reason"] == "length" else ""
            before = answer.thought
            # some vendors send the thinking in a field of its own
            answer.thought += len(delta.get("reasoning_content") or delta.get("reasoning") or "")
            text = answer.feed(delta.get("content") or "")
            if text:
                yield {"text": text}
            elif answer.thought > before:
                yield {"thinking": answer.thought}
    except TimeoutError:
        stopped = "slow"
    except Exception:
        stopped = "broken"
    text = answer.rest()
    if text:
        yield {"text": text}
    yield {"answered": answer.shown > 0, "stopped": stopped, "thought": answer.thought,
           "usage": usage, "model": model}


class Handler(BaseHTTPRequestHandler):
    server_version = "viltrum-demo"
    protocol_version = "HTTP/1.0"
    # No keep-alive: the answer is a stream, and a closed connection is the
    # clean end of it for the browser.
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def _send_bytes(self, code, raw, ctype="application/octet-stream"):
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(raw)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except BrokenPipeError:
            pass

    def _send(self, code, body, ctype="application/json"):
        raw = body.encode()
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(raw)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except BrokenPipeError:
            pass

    def do_GET(self):
        path = self.path.split("?")[0]
        # static assets beside the pages: icons, the og image, the mark
        if path.endswith((".png", ".svg", ".ico")) and ".." not in path:
            asset = os.path.join(SITE, path.lstrip("/"))
            if os.path.isfile(asset):
                ctype = ("image/svg+xml" if path.endswith(".svg") else
                         "image/x-icon" if path.endswith(".ico") else "image/png")
                with open(asset, "rb") as f:
                    self._send_bytes(200, f.read(), ctype)
                return
        page = PAGES.get(path)
        if page:
            try:
                ctype = ("text/css; charset=utf-8" if path in CSS_PATHS
                         else "text/html; charset=utf-8")
                with open(page, "rb") as f:
                    self._send(200, f.read().decode(), ctype)
            except OSError:
                self._send(404, '{"error":"not found"}')
            return
        if self.path == "/api/state":
            try:
                with urllib.request.urlopen(PROXY + "/state", timeout=5) as r:
                    self._send(200, r.read().decode())
            except Exception as e:
                self._send(502, json.dumps({"error": str(e)}))
            return
        if self.path == "/api/who":
            self._send(200, json.dumps({"model": MODEL, "ask_tokens": ASK_TOKENS, "cap": self._cap()}))
            return
        self._send(404, '{"error":"not found"}')

    def _cap(self):
        """The limit the proxy is actually enforcing, so the copy cannot drift."""
        try:
            with urllib.request.urlopen(PROXY + "/state", timeout=5) as r:
                return json.loads(r.read())["cap"]
        except Exception:
            return None

    def _throttled(self):
        """Fifteen calls per visitor per ten minutes, and a ceiling for the hour.

        The demo spends real tokens, so an unlimited endpoint is a way to burn
        the budget a judge was going to use. In memory on purpose: a restart
        clears it, and a restart is also what gives the proxy a fresh budget.
        """
        now = time.time()
        # behind the ingress every request arrives from the proxy, so the visitor is
        # whoever the forwarded header names; without it everyone shares one bucket
        ip = (self.headers.get("x-forwarded-for") or "").split(",")[0].strip() \
            or self.client_address[0]
        with RATE_LOCK:
            hits = [t for t in RATE.get(ip, []) if now - t < RATE_WINDOW]
            hourly = [t for t in RATE["_all"] if now - t < 3600]
            RATE["_all"] = hourly
            if len(hits) >= RATE_PER_VISITOR or len(hourly) >= RATE_PER_HOUR:
                RATE[ip] = hits
                return True
            hits.append(now)
            RATE[ip] = hits
            hourly.append(now)
            RATE["_all"] = hourly
            return False

    def do_POST(self):
        if self.path != "/api/ask":
            self._send(404, '{"error":"not found"}')
            return
        if self._throttled():
            self.send_response(429)
            self.send_header("content-type", "application/json")
            self.send_header("retry-after", str(RATE_WINDOW))
            body = json.dumps({"error": "throttled",
                               "detail": "fifteen calls per visitor per ten minutes"}).encode()
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                pass
            return
        length = int(self.headers.get("content-length") or 0)
        if length:
            self.rfile.read(length)
        body = json.dumps({
            "model": MODEL,
            "messages": [{"role": "user", "content": PROMPT}],
            "max_tokens": ASK_TOKENS,
            "stream": True,
            "stream_options": {"include_usage": True},
        }).encode()
        deadline = time.time() + ANSWER_SECONDS
        req = urllib.request.Request(PROXY + "/v1/chat/completions", data=body,
                                     headers={"content-type": "application/json"})
        try:
            upstream = urllib.request.urlopen(req, timeout=max(1, deadline - time.time()))
        except urllib.error.HTTPError as e:
            body = e.read().decode() or "{}"
            if e.code in (429, 502, 503):
                time.sleep(2.0)
                try:
                    upstream = urllib.request.urlopen(req, timeout=max(1, deadline - time.time()))
                except urllib.error.HTTPError as again:
                    self._send(again.code, again.read().decode() or "{}")
                    return
                except Exception as again:
                    self._send(502, json.dumps({"error": str(again)}))
                    return
            else:
                self._send(e.code, body)
                return
        except Exception as e:
            self._send(502, json.dumps({"error": str(e)}))
            return

        # Relay the answer as it arrives, so the visitor watches it being paid for
        # instead of a spinner. The meter updates while this runs. Hanging up early does
        # not hide anything from the bill: the proxy reads the vendor's reply to its end.
        self.send_response(200)
        self.send_header("content-type", "text/event-stream; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("x-accel-buffering", "no")
        self.end_headers()
        try:
            for event in for_the_page(upstream, deadline):
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            upstream.close()


if __name__ == "__main__":
    print(f"page on :{PORT}, proxy {PROXY}, ask {ASK_TOKENS} tokens of {MODEL}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
