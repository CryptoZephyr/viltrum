#!/usr/bin/env python3
"""The warden's metering proxy.

The agent's API base URL points here, so every call passes through. The proxy:

  * counts tokens from the upstream's own usage block, both directions,
  * reserves the reply a call asks for, clamped to what is left of the budget,
    and always tells the vendor that limit, so one call cannot overrun it,
  * forwards only the three endpoints meter.py can count, and only the fields it
    knows,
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
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import anthropic_adapter as adapter
import meter

CAP = int(os.environ.get("CAP_TOKENS", "500"))
UPSTREAM = os.environ.get("UPSTREAM", "").rstrip("/")
API_KEY = os.environ.get("API_KEY", "")
# The reply a call may have when it names no limit of its own. It is held and it is
# sent to the vendor, so it is a real ceiling on the call.
RESERVE = int(os.environ.get("RESERVE", "4096"))
# A vendor wraps every prompt in text of its own, and bills for it. DeepSeek V4 Flash
# added about 65 tokens to a one-line prompt. This much is held for it from the first
# call, and more once a model has shown that it adds more.
INPUT_OVERHEAD = int(os.environ.get("INPUT_OVERHEAD", "128"))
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
# The name of the output limit this vendor obeys on a chat call. OpenAI's newer
# models refuse max_tokens; other vendors ignore max_completion_tokens in silence,
# which is the worse way to be wrong, so max_tokens is the default.
CHAT_LIMIT_FIELD = os.environ.get("CHAT_LIMIT_FIELD") or (
    "max_completion_tokens" if "//api.openai.com" in UPSTREAM else "max_tokens")


LOCK = threading.Lock()
ADDED = {}      # model -> the most input it has billed beyond our estimate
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


def never_ran(error) -> bool:
    """True when the vendor cannot have generated anything for this call."""
    if isinstance(error, urllib.error.HTTPError):
        return True
    reason = getattr(error, "reason", error)
    return isinstance(reason, (ConnectionRefusedError, socket.gaierror))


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

    def settle(self, call, tokens_in, tokens_out, counted, verdict="allowed", **extra):
        """Release the hold, charge the call, write its line. Once, on every exit."""
        cost = cost_of(call["billed_model"], tokens_in, tokens_out)
        with LOCK:
            STATE["reserved"] -= call["hold"]
            model = call["billed_model"]
            ADDED[model] = max(ADDED.get(model, 0), tokens_in - call["est_in"])
            STATE["tokens_in"] += tokens_in
            STATE["tokens_out"] += tokens_out
            STATE["spent"] += tokens_in + tokens_out
            if cost:
                STATE["spent_usd"] = round(STATE["spent_usd"] + cost, 8)
            spent, spent_usd = STATE["spent"], STATE["spent_usd"]
        line = {"call": call["n"], "verdict": verdict, **extra,
                "tokens_in": tokens_in, "tokens_out": tokens_out, "counted": counted,
                "asked": call["wanted"], "clamped": call["reserve"] < call["wanted"],
                "model": call["model"], "cost_usd": cost,
                "spent": spent, "spent_usd": spent_usd, "cap": CAP}
        if call["dropped"]:
            line["dropped"] = len(call["dropped"])
        if call["billed_model"] and call["billed_model"] != call["model"]:
            line["upstream_model"] = call["billed_model"]
        note(line)

    def fail(self, call, error, **extra):
        """The vendor did not answer. Charge the hold unless it cannot have run."""
        text = str(error)[:120]
        if never_ran(error):
            self.settle(call, 0, 0, "none", "upstream_error", error=text, **extra)
        else:
            self.settle(call, call["est_in"], call["reserve"], "held", "upstream_error",
                        error=text, **extra)

    def relay(self, req, call, translator=None):
        """Pass a stream through as it arrives, counting it on the way.

        A client that goes away mid-stream does not stop the vendor, and the bill
        for the call arrives at the end. So the stream is read to its end with
        nobody listening: the call was limited and held before it left, and the
        exact count is worth more than hanging up early.
        """
        try:
            resp = urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT)
        except Exception as e:
            self.fail(call, e, stream=True)
            self.reply(502, b'{"error":"upstream"}')
            return

        tally = meter.Tally()
        cut = gone = False
        self.close_connection = True

        def send(raw):
            nonlocal gone
            if gone or not raw:
                return
            try:
                self.wfile.write(raw)
                self.wfile.flush()
            except OSError:
                gone = True

        # A vendor that trickles bytes never trips the socket timeout, so the call also
        # carries a wall-clock deadline: the reservation is released either way.
        deadline = time.time() + UPSTREAM_TIMEOUT
        try:
            try:
                self.send_response(200)
                self.send_header("Content-Type", resp.headers.get("Content-Type", "text/event-stream"))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
            except OSError:
                gone = True
            if translator:
                send("".join(translator.start()).encode())
            for raw in resp:
                if time.time() > deadline:
                    cut = True
                    break
                obj = None
                if raw.startswith(b"data:"):
                    data = raw[5:].strip()
                    if data == b"[DONE]":
                        tally.ended = True
                    elif data:
                        try:
                            obj = json.loads(data)
                        except ValueError:
                            obj = None
                tally.feed(obj)
                if not translator:
                    send(raw)
                elif isinstance(obj, dict):
                    send("".join(translator.feed(obj)).encode())
                if tally.over(call["reserve"]):
                    cut = True
                    break
        except Exception:
            # The vendor's side broke. The line below is still owed.
            cut = True
        finally:
            try:
                resp.close()
            except Exception:
                pass
            if cut:
                tally.ended = False
            tokens_out, counted = tally.settle(call["reserve"])
            tokens_in = call["est_in"] if tally.tokens_in is None else tally.tokens_in
            self.settle(call, tokens_in, tokens_out, counted, stream=True, cut=cut, client_gone=gone)
        if translator:
            translator.output_tokens = tokens_out
            send("".join(translator.finish()).encode())

    def reject(self, code, why, est_in=0):
        """A call this proxy will not forward, because it could not count it."""
        with LOCK:
            STATE["calls"] += 1
            STATE["refused"] += 1
            n, spent = STATE["calls"], STATE["spent"]
        note({"call": n, "verdict": "refused", "why": why, "tokens_in": est_in,
              "spent": spent, "cap": CAP})
        self.reply(code, json.dumps({"error": "unmetered", "detail": why}).encode())

    def do_POST(self):
        if self.headers.get("Transfer-Encoding"):
            # The body cannot be read from its length, so the connection is not reused.
            self.close_connection = True
            self.reject(411, "send a Content-Length")
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            parsed = json.loads(body or b"{}")
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict):
            self.reject(400, "the body is not a JSON object")
            return
        est_in = rough_tokens(json.dumps(parsed))

        # Claude Code sizes its context with this. It buys nothing, so it is
        # answered here from the estimate and never reaches the vendor.
        if self.path.split("?")[0].rstrip("/") == meter.MESSAGES + "/count_tokens":
            self.reply(200, json.dumps({"input_tokens": est_in}).encode())
            return
        path = meter.canonical(self.path)
        if not path:
            self.reject(404, "only %s are metered" % ", ".join(meter.PATHS), est_in)
            return
        # Claude Code and the Anthropic SDKs post here. The vendor behind this
        # proxy speaks the chat shape, so the request is translated on the way
        # out and the reply on the way back. The meter counts the same call.
        is_messages = path == meter.MESSAGES
        wanted = meter.asked_for(parsed, RESERVE)
        model = parsed.get("model", "")
        try:
            meter.check(parsed, path)
            if is_messages:
                billed_model = MODEL_MAP.get(model) or DEFAULT_MODEL or model
                outgoing, target = adapter.to_openai(parsed, MODEL_MAP, DEFAULT_MODEL), meter.CHAT
            else:
                billed_model, outgoing, target = model, parsed, path
            # Shaped once with the ask, so a bad request is refused before it holds
            # anything. The limit is written again below, when it is known.
            shaped, dropped = meter.shape(outgoing, target, wanted, CHAT_LIMIT_FIELD)
        except meter.Refused as why:
            self.reject(400, str(why), est_in)
            return

        with LOCK:
            STATE["calls"] += 1
            n = STATE["calls"]
            # Hold twice the input estimate and what the vendor adds, because the
            # real input count is only known from the reply, and the reply itself.
            # Held, not just computed: with a slow upstream, ten parallel calls
            # all read the same `left` and the cap ends up three times over.
            left = CAP - STATE["spent"] - STATE["reserved"]
            need = 2 * est_in + max(INPUT_OVERHEAD, ADDED.get(billed_model, 0)) + 1
            reserve = min(wanted, max(0, left - need))
            over = left < need or reserve < 1
            hold = 0 if over else reserve + need
            spent = STATE["spent"]
            if over:
                STATE["refused"] += 1
            else:
                STATE["allowed"] += 1
                STATE["reserved"] += hold

        if over:
            note({"call": n, "verdict": "refused", "tokens_in": est_in, "asked": wanted,
                  "spent": spent, "cap": CAP})
            self.reply(429, b'{"error":"cap","detail":"budget spent"}')
            return

        call = {"n": n, "est_in": est_in, "wanted": wanted, "reserve": reserve, "hold": hold,
                "model": model, "billed_model": billed_model, "dropped": dropped}
        if dropped:
            print("DROPPED call=%d fields=%s" % (n, ",".join(dropped)), flush=True)
        # Hold the reply to what is left, whatever the caller asked for.
        shaped, _ = meter.shape(outgoing, target, reserve, CHAT_LIMIT_FIELD)

        if UPSTREAM:
            headers = {"Content-Type": "application/json"}
            if API_KEY:
                headers["Authorization"] = "Bearer " + API_KEY
            req = urllib.request.Request(UPSTREAM + target, data=json.dumps(shaped).encode(),
                                         headers=headers)
            if shaped.get("stream"):
                self.relay(req, call, adapter.Stream(None, billed_model, est_in) if is_messages else None)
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
                self.fail(call, e)
                self.reply(502, b'{"error":"upstream"}')
                return
            tokens_in, tokens_out, counted = meter.count_reply(payload, reserve)
            tokens_in = est_in if tokens_in is None else tokens_in
        else:
            # A real upstream takes time; the stub can pretend to, so the
            # parallel-calls test has something to race against.
            if STUB_DELAY:
                time.sleep(STUB_DELAY)
            tokens_in, tokens_out, counted = est_in, min(reserve, 60), "stub"
            payload = json.dumps({
                "id": "stub-%d" % n,
                "content": "OK_%d" % n,
                "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out},
            }).encode()

        # The vendor has been paid by now, so the line is written before the reply is
        # translated: a reply this proxy cannot read is still a reply it bought.
        self.settle(call, tokens_in, tokens_out, counted)
        if UPSTREAM and is_messages:
            try:
                payload = json.dumps(adapter.to_anthropic(json.loads(payload), billed_model)).encode()
            except Exception:
                self.reply(502, b'{"error":"upstream replied in a shape this proxy could not read"}')
                return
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
            if r.get("verdict") in ("allowed", "upstream_error"):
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
