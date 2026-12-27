#!/usr/bin/env python3
"""The warden's metering proxy.

The agent's API base URL points here, so every call passes through. The proxy:

  * counts tokens from the upstream's own usage block, both directions,
  * reserves the reply a call asks for, clamped to what is left of the budget,
    so one call cannot overrun it,
  * refuses a call that would pass the budget before the upstream is reached,
  * writes one ledger line per call, with no prompt or completion text in it,
  * keeps the API key. The agent's machine never holds one,
  * answers /state only to itself, so the meter is not readable from inside.

Two upstreams. With UPSTREAM set, calls are forwarded there and the reply's
usage block is what gets counted. With UPSTREAM unset, a local stub answers in
OpenAI's shape, so the meter, the cap and the ledger can be tested for nothing.

    CAP_TOKENS=500 UPSTREAM=https://api.example.com API_KEY=... python3 proxy.py
"""
import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import anthropic_adapter as adapter

CAP = int(os.environ.get("CAP_TOKENS", "500"))
UPSTREAM = os.environ.get("UPSTREAM", "").rstrip("/")
API_KEY = os.environ.get("API_KEY", "")
RESERVE = int(os.environ.get("RESERVE", "64"))
STUB_DELAY = float(os.environ.get("STUB_DELAY", "0"))
# A reasoning model can take a minute on a cold shard. A proxy that gives up early
# records an upstream error and spends nothing, which is honest but useless.
UPSTREAM_TIMEOUT = float(os.environ.get("UPSTREAM_TIMEOUT", "180"))
PORT = int(os.environ.get("PORT", "8080"))
# The ledger lives on a disk that outlives this machine when one is attached.
LEDGER = os.environ.get("LEDGER_PATH", "/tmp/ledger")
# Model prices, in dollars per million tokens, as {"model": [in, out]}.
try:
    PRICES = json.loads(os.environ.get("PRICES_JSON", "{}"))
except Exception:
    PRICES = {}

# A client that speaks /v1/messages asks for a Claude model. The vendor behind
# this proxy may not serve one, so a map names what to ask for instead.
try:
    MODEL_MAP = json.loads(os.environ.get("MODEL_MAP", "{}"))
except Exception:
    MODEL_MAP = {}
DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "")


LOCK = threading.Lock()
STATE = {"calls": 0, "allowed": 0, "refused": 0, "tokens_in": 0, "tokens_out": 0,
         "spent": 0, "reserved": 0, "spent_usd": 0.0, "cap": 0}


def cost_of(model, tin, tout):
    """Dollars for this call, when the model has a price. None when it has not."""
    price = PRICES.get(model or "")
    if not price:
        return None
    return round(tin / 1e6 * float(price[0]) + tout / 1e6 * float(price[1]), 8)


def rough_tokens(text: str) -> int:
    """A stand-in until a call's real input count comes back from the reply."""
    return max(1, len(text) // 4)


def note(rec: dict) -> None:
    line = json.dumps(rec, separators=(",", ":"))
    with open(LEDGER, "a") as f:
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())
    print("LEDGER " + line, flush=True)


def asked_for(parsed: dict) -> int:
    """How many output tokens a call asks for, which is what has to be held."""
    for key in ("max_tokens", "max_completion_tokens", "max_output_tokens"):
        try:
            v = int(parsed.get(key) or 0)
            if v > 0:
                return v
        except Exception:
            pass
    return RESERVE


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, code: int, payload: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        # The meter is for whoever runs the warden, not for the agent behind it.
        if self.path == "/state" and self.client_address[0] in ("127.0.0.1", "::1"):
            self.reply(200, json.dumps(dict(STATE, cap=CAP)).encode())
            return
        self.reply(404, b'{"error":"not found"}')

    def relay(self, req, n, est_in, wanted, reserve, clamped, hold=0, translator=None):
        """Pass a stream through as it arrives, counting from its usage events.

        A client that goes away mid-stream must not lose its reservation or its
        ledger line: the vendor was called and will bill for it, so the line is
        written and the hold is released on every exit.
        """
        try:
            resp = urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT)
        except Exception as e:
            with LOCK:
                STATE["reserved"] -= hold
            note({"call": n, "verdict": "upstream_error", "stream": True, "error": str(e)[:120]})
            self.reply(502, b'{"error":"upstream"}')
            return

        self.send_response(200)
        self.send_header("Content-Type", resp.headers.get("Content-Type", "text/event-stream"))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        out_tokens = 0
        real_in = est_in
        cut = False
        gone = False
        # A vendor that trickles bytes never trips the socket timeout, so the call also
        # carries a wall-clock deadline: the reservation is released either way.
        deadline = time.time() + UPSTREAM_TIMEOUT
        if translator:
            self.wfile.write("".join(translator.start()).encode())
            self.wfile.flush()
        try:
            for raw in resp:
                if time.time() > deadline:
                    cut = True
                    break
                line = raw.decode("utf-8", "ignore")
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if data and data != "[DONE]":
                        try:
                            obj = json.loads(data)
                        except Exception:
                            obj = {}
                        u = obj.get("usage") or {}
                        if u:
                            out_tokens = int(u.get("completion_tokens") or u.get("output_tokens") or out_tokens)
                            real_in = int(u.get("prompt_tokens") or u.get("input_tokens") or real_in)
                        if obj.get("type") == "message_start":
                            uu = (obj.get("message") or {}).get("usage") or {}
                            real_in = int(uu.get("input_tokens") or real_in)
                        if obj.get("type") == "message_delta":
                            uu = obj.get("usage") or {}
                            out_tokens = int(uu.get("output_tokens") or out_tokens)
                if translator:
                    if line.startswith("data:") and data and data != "[DONE]":
                        try:
                            frames = translator.feed(json.loads(data))
                        except Exception:
                            frames = []
                        if frames:
                            try:
                                self.wfile.write("".join(frames).encode())
                                self.wfile.flush()
                            except (BrokenPipeError, ConnectionResetError):
                                gone = True
                                break
                    out_tokens = translator.output_tokens or out_tokens
                    real_in = translator.input_tokens or real_in
                else:
                    try:
                        self.wfile.write(raw)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError):
                        gone = True
                        break
                if out_tokens > reserve:
                    cut = True
                    break
        finally:
            if translator:
                try:
                    self.wfile.write("".join(translator.finish()).encode())
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    gone = True
                out_tokens = translator.output_tokens or out_tokens
                real_in = translator.input_tokens or real_in
            try:
                resp.close()
            except Exception:
                pass
            model = ""
            try:
                model = json.loads(req.data or b"{}").get("model", "")
            except Exception:
                pass
            cost = cost_of(model, real_in, out_tokens)
            with LOCK:
                STATE["reserved"] -= hold
                STATE["tokens_in"] += real_in
                STATE["tokens_out"] += out_tokens
                STATE["spent"] += real_in + out_tokens
                if cost:
                    STATE["spent_usd"] = round(STATE["spent_usd"] + cost, 8)
            note({"call": n, "verdict": "allowed", "stream": True, "cut": cut,
                  "client_gone": gone,
                  "tokens_in": real_in, "tokens_out": out_tokens, "asked": wanted,
                  "clamped": clamped, "model": model, "cost_usd": cost,
                  "spent": STATE["spent"], "spent_usd": STATE["spent_usd"], "cap": CAP})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            parsed = json.loads(body or b"{}")
        except Exception:
            parsed = {}
        est_in = rough_tokens(json.dumps(parsed))
        wanted = asked_for(parsed)
        # Claude Code and the Anthropic SDKs post here. The vendor behind this
        # proxy speaks the chat shape, so the request is translated on the way
        # out and the reply on the way back. The meter counts the same call.
        is_messages = self.path.split("?")[0].rstrip("/").endswith("/v1/messages")

        with LOCK:
            STATE["calls"] += 1
            n = STATE["calls"]
            # Hold twice the input estimate, because the real input count is
            # only known from the reply, and the reply itself.
            # Held, not just computed: with a slow upstream, ten parallel calls
            # all read the same `left` and the cap ends up three times over.
            left = CAP - STATE["spent"] - STATE["reserved"]
            need = 2 * est_in + 1
            reserve = min(wanted, max(0, left - need))
            over = left < need or reserve < 1
            hold = 0 if over else reserve + need
            if over:
                STATE["refused"] += 1
            else:
                STATE["allowed"] += 1
                STATE["reserved"] += hold

        if over:
            note({"call": n, "verdict": "refused", "tokens_in": est_in, "asked": wanted,
                  "spent": STATE["spent"], "cap": CAP})
            self.reply(429, b'{"error":"cap","detail":"budget spent"}')
            return

        # Hold the reply to what is left, whatever the caller asked for.
        forward = body
        clamped = reserve < wanted
        if clamped:
            for key in ("max_tokens", "max_completion_tokens", "max_output_tokens"):
                if key in parsed:
                    parsed[key] = reserve
            forward = json.dumps(parsed).encode()

        streaming = bool(parsed.get("stream"))
        asked_model = parsed.get("model", "")
        billed_model = asked_model
        if is_messages:
            billed_model = MODEL_MAP.get(asked_model) or DEFAULT_MODEL or asked_model
            forward = json.dumps(adapter.to_openai(parsed, MODEL_MAP, DEFAULT_MODEL)).encode()
            forward_path = "/v1/chat/completions"
        else:
            if streaming and "stream_options" not in parsed:
                # Ask an OpenAI-shaped upstream to report its usage in the stream.
                parsed["stream_options"] = {"include_usage": True}
            forward = json.dumps(parsed).encode()
            forward_path = self.path

        if UPSTREAM:
            headers = {"Content-Type": "application/json"}
            if API_KEY:
                headers["Authorization"] = "Bearer " + API_KEY
            req = urllib.request.Request(UPSTREAM + forward_path, data=forward, headers=headers)
            if streaming:
                translator = adapter.Stream(None, billed_model, est_in) if is_messages else None
                self.relay(req, n, est_in, wanted, reserve, clamped, hold, translator=translator)
                return
            try:
                with urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT) as r:
                    # A trickle never trips the socket timeout, so bound the whole read.
                    deadline = time.time() + UPSTREAM_TIMEOUT
                    parts = []
                    while True:
                        if time.time() > deadline:
                            raise TimeoutError("upstream past the deadline")
                        part = r.read1(65536)
                        if not part:
                            break
                        parts.append(part)
                    payload = b"".join(parts)
            except Exception as e:
                with LOCK:
                    STATE["reserved"] -= hold
                note({"call": n, "verdict": "upstream_error", "error": str(e)[:120]})
                self.reply(502, b'{"error":"upstream"}')
                return
            usage = {}
            try:
                usage = json.loads(payload).get("usage", {})
            except Exception:
                pass
            out_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
            real_in = int(usage.get("input_tokens") or usage.get("prompt_tokens") or est_in)
            if is_messages:
                try:
                    payload = json.dumps(adapter.to_anthropic(json.loads(payload), billed_model)).encode()
                except Exception as e:
                    with LOCK:
                        STATE["reserved"] -= hold
                    note({"call": n, "verdict": "upstream_error", "error": "bad reply: " + str(e)[:80]})
                    self.reply(502, b'{"error":"upstream replied in a shape this proxy could not read"}')
                    return
        else:
            # A real upstream takes time; the stub can pretend to, so the
            # parallel-calls test has something to race against.
            if STUB_DELAY:
                time.sleep(STUB_DELAY)
            out_tokens = min(reserve, 60)
            real_in = est_in
            payload = json.dumps({
                "id": "stub-%d" % n,
                "content": "OK_%d" % n,
                "usage": {"input_tokens": real_in, "output_tokens": out_tokens},
            }).encode()

        model = asked_model
        cost = cost_of(billed_model, real_in, out_tokens)
        with LOCK:
            # The input count is the upstream's, not the estimate: add both.
            STATE["reserved"] -= hold
            STATE["tokens_in"] += real_in
            STATE["spent"] += real_in + out_tokens
            STATE["tokens_out"] += out_tokens
            if cost:
                STATE["spent_usd"] = round(STATE["spent_usd"] + cost, 8)
        line = {"call": n, "verdict": "allowed", "tokens_in": real_in, "tokens_out": out_tokens,
                "asked": wanted, "clamped": clamped, "model": model, "cost_usd": cost,
                "spent": STATE["spent"], "spent_usd": STATE["spent_usd"], "cap": CAP}
        if billed_model and billed_model != model:
            line["upstream_model"] = billed_model
        note(line)
        self.reply(200, payload)


def seed_from_ledger() -> None:
    """Carry the money over from the ledger this proxy inherits.

    One pass at startup, dollars only. The token counters and the cap are per
    run: a new proxy gets a fresh budget, but the bill it reports continues
    from what the disk already holds.
    """
    if not os.path.exists(LEDGER):
        return
    usd = 0.0
    with open(LEDGER) as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("verdict") == "allowed":
                usd += float(r.get("cost_usd") or 0)
    with LOCK:
        STATE["spent_usd"] = round(usd, 8)
    print(f"seeded from the ledger: {STATE['spent_usd']} usd before this run", flush=True)


class Server(ThreadingHTTPServer):
    # An agent retries in bursts, and the default backlog of 5 drops connections
    # that are perfectly valid. A proxy that resets a call it never read is a
    # proxy whose budget can be bypassed by a client that retries on reset.
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    # A ledger on a disk outlives the run; only a fresh one is emptied.
    if os.environ.get("LEDGER_FRESH") == "1":
        open(LEDGER, "w").close()
    seed_from_ledger()
    where = UPSTREAM or "the local stub"
    print(f"proxy on {PORT}, cap {CAP} tokens, upstream {where}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
