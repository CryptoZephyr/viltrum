"""What the vendor is allowed to see, and how what it sends back is counted.

The cap is only as good as two things: the vendor must be told a limit it will
obey, and the count must not depend on the caller's goodwill. So a request is
rebuilt here rather than passed along. Fields this module does not know are left
out, one output limit is always written, and usage is always asked for.

Nothing here touches the network, the ledger or the budget.
"""
import json
import re

CHAT = "/v1/chat/completions"
MESSAGES = "/v1/messages"
RESPONSES = "/v1/responses"
PATHS = (CHAT, MESSAGES, RESPONSES)

LIMITS = ("max_tokens", "max_completion_tokens", "max_output_tokens")
# Fields that multiply the replies one request pays for.
MULTIPLIERS = ("n", "best_of", "num_return_sequences", "candidate_count")
# Fields that make the vendor add input from its own side, or work after the reply.
VENDOR_STATE = ("previous_response_id", "conversation", "prompt", "background")

COMMON = {"model", "stream", "temperature", "top_p", "top_k", "min_p", "seed", "user", "metadata",
          "tools", "tool_choice", "parallel_tool_calls", "top_logprobs", "service_tier",
          "prompt_cache_key", "safety_identifier"}
KNOWN = {
    CHAT: COMMON | {"messages", "stop", "presence_penalty", "frequency_penalty",
                    "repetition_penalty", "logit_bias", "logprobs", "response_format",
                    "reasoning_effort", "reasoning", "thinking", "verbosity",
                    "chat_template_kwargs"},
    RESPONSES: COMMON | {"input", "instructions", "reasoning", "text", "include", "store",
                         "truncation"},
}
# Tools the agent runs itself. A hosted tool, such as web search, runs at the
# vendor and brings back input this proxy never sees.
LOCAL_TOOLS = {"function", "custom", "local_shell", "shell", "apply_patch"}
# Parts whose token cost cannot be read from the request.
MEDIA = {"image_url", "input_image", "image", "input_file", "file", "input_audio",
         "audio_url", "video_url", "document"}


class Refused(ValueError):
    """A request that cannot be metered, with the reason the caller is told."""


def canonical(path):
    """The one spelling of a path this proxy forwards, or None."""
    clean = path.split("?")[0].rstrip("/")
    return clean if clean in PATHS else None


def asked_for(body, default):
    """The output limit the caller named. With several, the smallest obeys them all."""
    named = []
    for key in LIMITS:
        try:
            value = int(body.get(key) or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if value > 0:
            named.append(value)
    return min(named) if named else default


def check(body, path):
    """Refuse what no output limit can bound."""
    for key in MULTIPLIERS:
        if body.get(key) not in (None, 1):
            raise Refused("%s must be 1: one call buys one reply" % key)
    if path == RESPONSES:
        for key in VENDOR_STATE:
            if body.get(key):
                raise Refused("%s is not metered: send the whole input" % key)


def _without_media(node, text_type):
    """Replace media with a note, the way the Messages adapter does."""
    if isinstance(node, list):
        return [_without_media(item, text_type) for item in node]
    if isinstance(node, dict):
        kind = node.get("type")
        if kind == "item_reference":
            raise Refused("item_reference is not metered: send the whole input")
        if isinstance(kind, str) and kind in MEDIA:
            return {"type": text_type, "text": "[%s omitted by the proxy]" % kind}
        return {key: _without_media(value, text_type) for key, value in node.items()}
    return node


def shape(body, path, limit, chat_limit_field="max_tokens"):
    """The request as the vendor will see it, and the names of what was left out."""
    known = KNOWN[path]
    out = {key: value for key, value in body.items() if key in known}
    gone = [key for key in body if key not in known
            and key not in LIMITS + MULTIPLIERS + ("stream_options",)]

    said = "input" if path == RESPONSES else "messages"
    if said in out:
        out[said] = _without_media(out[said], "input_text" if path == RESPONSES else "text")

    if isinstance(out.get("tools"), list):
        kept = [t for t in out["tools"] if isinstance(t, dict) and t.get("type") in LOCAL_TOOLS]
        if len(kept) < len(out["tools"]):
            gone.append("hosted tools")
        out["tools"] = kept
        if not kept:
            for key in ("tools", "tool_choice", "parallel_tool_calls"):
                out.pop(key, None)

    # One limit, whatever the caller wrote and however many times it wrote it.
    out["max_output_tokens" if path == RESPONSES else chat_limit_field] = limit
    if body.get("stream"):
        out["stream"] = True
        if path == CHAT:
            out["stream_options"] = {"include_usage": True}
    else:
        out.pop("stream", None)
    return out, [re.sub(r"[^A-Za-z0-9_ ]", "?", str(key))[:40] for key in gone]


def usage_of(obj):
    """(input, output) from a reply or a stream event. None for a count not given."""
    if not isinstance(obj, dict):
        return None, None
    for holder in (obj, obj.get("response"), obj.get("message")):
        usage = holder.get("usage") if isinstance(holder, dict) else None
        if not isinstance(usage, dict) or not usage:
            continue

        def first(*keys):
            for key in keys:
                if isinstance(usage.get(key), (int, float)):
                    return int(usage[key])
            return None

        tin = first("prompt_tokens", "input_tokens")
        tout = first("completion_tokens", "output_tokens")
        total = first("total_tokens")
        # Some vendors leave reasoning out of the reply count but not the total.
        if None not in (tin, tout, total):
            tout = max(tout, total - tin)
        return tin, tout
    return None, None


def text_tokens(text):
    """A count of tokens in generated text: four plain letters each, or one of any other."""
    plain = sum(1 for ch in text if ch < "\x80")
    return (plain + 3) // 4 + len(text) - plain


def _written(obj):
    """The text one stream event, or one plain chat reply, carries."""
    out = []
    if isinstance(obj.get("delta"), str):               # a Responses event
        out.append(obj["delta"])
    for choice in obj.get("choices") or []:
        part = choice.get("delta") or choice.get("message") or {}
        # `reasoning` repeats `reasoning_content` where a vendor sends both.
        thought = part.get("reasoning_content") or part.get("reasoning")
        out += [part.get("content"), thought, part.get("refusal")]
        for call in part.get("tool_calls") or []:
            function = call.get("function") or {}
            out += [function.get("name"), function.get("arguments")]
    return "".join(piece for piece in out if isinstance(piece, str))


class Tally:
    """Counts a reply while it passes, so a missing usage event is not a free call."""

    ENDS = ("response.completed", "response.incomplete", "response.failed", "message_stop")

    def __init__(self):
        self.frames = 0
        self.letters = 0
        self.others = 0
        self.tokens_in = None
        self.tokens_out = None
        self.ended = False      # the vendor said it was done

    def feed(self, obj):
        if not isinstance(obj, dict):
            return
        tin, tout = usage_of(obj)
        self.tokens_in = tin if tin is not None else self.tokens_in
        self.tokens_out = tout if tout is not None else self.tokens_out
        text = _written(obj)
        if text:
            self.frames += 1
            plain = sum(1 for ch in text if ch < "\x80")
            self.letters += plain
            self.others += len(text) - plain
        if obj.get("type") in self.ENDS or any(
                choice.get("finish_reason") for choice in obj.get("choices") or []):
            self.ended = True

    @property
    def seen(self):
        """Tokens that have gone past, by our own count. A frame is at least one."""
        return max(self.frames, (self.letters + 3) // 4 + self.others)

    def over(self, limit):
        """The vendor is ignoring its limit. Letters are a guess, so they get slack."""
        return max(self.frames, self.tokens_out or 0) > limit or self.seen > 2 * limit + 32

    def settle(self, limit):
        """(output tokens to charge, how they were counted)."""
        if self.ended and self.tokens_out is not None:
            return self.tokens_out, "vendor"
        if self.ended:
            return self.seen, "stream"
        # Cut short, so what the vendor went on to write is unknown. It was told
        # not to pass the limit, so the limit is what it can bill.
        return max(limit, self.seen, self.tokens_out or 0), "held"


def count_reply(payload, limit):
    """(input or None, output, how) for a whole reply."""
    try:
        obj = json.loads(payload)
    except ValueError:
        return None, limit, "held"
    tin, tout = usage_of(obj)
    if tout is not None:
        return tin, tout, "vendor"
    text = _written(obj) if isinstance(obj, dict) else ""
    return (tin, text_tokens(text), "stream") if text else (tin, limit, "held")
