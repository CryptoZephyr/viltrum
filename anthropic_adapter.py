"""Translate between the Anthropic Messages API and an OpenAI-shaped upstream.

Viltrum's promise is that the agent does not matter. Claude Code, the Anthropic
SDKs and anything else that speaks `/v1/messages` should run inside the wall
against a vendor that only speaks `/v1/chat/completions`, and the meter should
count the same call either way.

Three translations, and they are all lossless where it counts:

  to_openai(body)        a Messages request becomes a chat request
  to_anthropic(payload)  a chat reply becomes a Message
  Stream                 a chat SSE stream becomes Messages events

Tools are translated in both directions, because an agent that cannot call a tool
is not an agent. Images are the one thing dropped, with a marker in the text, and
that is deliberate: a proxy that silently loses an image is worse than one that
says it did.

Nothing here touches the network or the ledger.
"""

import json
import uuid

# The order matters: a text block opens at 0 and tool blocks follow.
TEXT = "text"
TOOL = "tool_use"


def _text_of(content):
    """Flatten Anthropic content, which is a string or a list of blocks."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    out = []
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            out.append(block.get("text", ""))
        elif kind == "image":
            out.append("[image omitted by the proxy]")
        elif kind == "document":
            out.append("[document omitted by the proxy]")
    return "\n".join(piece for piece in out if piece)


def _system_text(system):
    if not system:
        return ""
    if isinstance(system, str):
        return system
    return "\n\n".join(block.get("text", "") for block in system
                       if isinstance(block, dict) and block.get("type") == "text")


def to_openai(body, model_map=None, default_model=None):
    """A Messages request as an OpenAI chat request."""
    asked_model = body.get("model", "")
    model = (model_map or {}).get(asked_model) or default_model or asked_model
    messages = []

    system = _system_text(body.get("system"))
    if system.strip():
        messages.append({"role": "system", "content": system})

    for message in body.get("messages") or []:
        role = message.get("role", "user")
        content = message.get("content")

        if isinstance(content, str):
            messages.append({"role": role, "content": content})
            continue

        texts, tool_calls, tool_results = [], [], []
        for block in content or []:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "text":
                texts.append(block.get("text", ""))
            elif kind == "tool_use":
                tool_calls.append({
                    "id": block.get("id") or "call_" + uuid.uuid4().hex[:12],
                    "type": "function",
                    "function": {"name": block.get("name", ""),
                                 "arguments": json.dumps(block.get("input") or {})},
                })
            elif kind == "tool_result":
                tool_results.append({
                    "role": "tool",
                    "tool_call_id": block.get("tool_use_id", ""),
                    "content": _text_of(block.get("content")) or "(no output)",
                })
            elif kind == "image":
                texts.append("[image omitted by the proxy]")

        # A tool result is its own message in the chat shape, and it comes before
        # any text the same turn carried.
        messages.extend(tool_results)
        if role == "assistant" and tool_calls:
            messages.append({"role": "assistant",
                             "content": "\n".join(texts) if texts else None,
                             "tool_calls": tool_calls})
        elif texts:
            messages.append({"role": role, "content": "\n".join(texts)})

    out = {"model": model, "messages": messages}
    if body.get("max_tokens") is not None:
        out["max_tokens"] = body["max_tokens"]
    for key, mapped in (("temperature", "temperature"), ("top_p", "top_p")):
        if body.get(key) is not None:
            out[mapped] = body[key]
    if body.get("stop_sequences"):
        out["stop"] = body["stop_sequences"]

    tools = body.get("tools") or []
    if tools:
        out["tools"] = [{
            "type": "function",
            "function": {
                "name": tool.get("name", ""),
                "description": tool.get("description", ""),
                "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
            },
        } for tool in tools]
        choice = body.get("tool_choice")
        if isinstance(choice, dict):
            kind = choice.get("type")
            if kind == "auto":
                out["tool_choice"] = "auto"
            elif kind == "any":
                out["tool_choice"] = "required"
            elif kind == "tool" and choice.get("name"):
                out["tool_choice"] = {"type": "function",
                                      "function": {"name": choice["name"]}}
            elif kind == "none":
                out["tool_choice"] = "none"
        elif isinstance(choice, str) and choice in ("auto", "none", "required"):
            out["tool_choice"] = choice

    if body.get("stream"):
        out["stream"] = True
        out["stream_options"] = {"include_usage": True}
    return out


def _stop_reason(finish_reason, has_tools):
    if has_tools:
        return "tool_use"
    if finish_reason == "length":
        return "max_tokens"
    if finish_reason == "content_filter":
        return "refusal"
    return "end_turn"


def to_anthropic(payload, model=None):
    """A chat reply as a Message."""
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = []

    if message.get("content"):
        content.append({"type": TEXT, "text": message["content"]})

    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        raw = function.get("arguments")
        try:
            arguments = json.loads(raw) if raw else {}
        except Exception:
            arguments = {"_unparsed_arguments": raw}
        content.append({
            "type": TOOL,
            "id": call.get("id") or "toolu_" + uuid.uuid4().hex[:16],
            "name": function.get("name", ""),
            "input": arguments,
        })

    usage = payload.get("usage") or {}
    return {
        "id": payload.get("id") or "msg_" + uuid.uuid4().hex[:16],
        "type": "message",
        "role": "assistant",
        "model": model or payload.get("model", ""),
        "content": content or [{"type": TEXT, "text": ""}],
        "stop_reason": _stop_reason(choice.get("finish_reason"), bool(message.get("tool_calls"))),
        "stop_sequence": None,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
        },
    }


def event(name, data):
    """One Messages SSE frame."""
    return "event: %s\ndata: %s\n\n" % (name, json.dumps(data, separators=(",", ":")))


class Stream:
    """Turn chat stream frames into Messages events, keeping the block order.

    A text block opens at index 0 if text arrives. Each tool call opens a
    tool_use block after it, and its arguments stream in as input_json_delta.
    """

    def __init__(self, message_id, model, input_estimate=0):
        self.message_id = message_id or "msg_" + uuid.uuid4().hex[:16]
        self.model = model or ""
        self.input_estimate = int(input_estimate or 0)
        self.input_tokens = 0
        self.output_tokens = 0
        self.next_index = 0
        self.open_block = None          # {"index": n, "type": ...}
        self.tool_blocks = {}           # upstream tool index -> block index
        self.started = False
        self.finished = False
        self.stop_reason = None

    # -- lifecycle ---------------------------------------------------------
    def start(self):
        self.started = True
        return [event("message_start", {
            "type": "message_start",
            "message": {
                "id": self.message_id, "type": "message", "role": "assistant",
                "model": self.model, "content": [], "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": self.input_estimate, "output_tokens": 0},
            },
        })]

    def _open(self, kind, payload):
        if self.open_block:
            self._close()
        index = self.next_index
        self.next_index += 1
        self.open_block = {"index": index, "type": kind}
        block = {"type": kind}
        block.update(payload)
        return event("content_block_start",
                     {"type": "content_block_start", "index": index, "content_block": block})

    def _close(self):
        if not self.open_block:
            return None
        frame = event("content_block_stop",
                      {"type": "content_block_stop", "index": self.open_block["index"]})
        self.open_block = None
        return frame

    # -- the feed ----------------------------------------------------------
    def feed(self, obj):
        """Take one parsed chat stream frame, return the Messages frames."""
        out = []
        usage = obj.get("usage") or {}
        if usage:
            if usage.get("prompt_tokens") or usage.get("input_tokens"):
                self.input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens"))
            if usage.get("completion_tokens") or usage.get("output_tokens"):
                self.output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens"))

        for choice in obj.get("choices") or []:
            delta = choice.get("delta") or {}

            text = delta.get("content")
            if text:
                if not self.open_block or self.open_block["type"] != TEXT:
                    out.append(self._open(TEXT, {"text": ""}))
                out.append(event("content_block_delta", {
                    "type": "content_block_delta", "index": self.open_block["index"],
                    "delta": {"type": "text_delta", "text": text},
                }))

            for call in delta.get("tool_calls") or []:
                upstream_index = call.get("index", 0)
                function = call.get("function") or {}
                if upstream_index not in self.tool_blocks:
                    block = self._open(TOOL, {
                        "id": call.get("id") or "toolu_" + uuid.uuid4().hex[:16],
                        "name": function.get("name", ""),
                        "input": {},
                    })
                    out.append(block)
                    self.tool_blocks[upstream_index] = self.open_block["index"]
                piece = function.get("arguments")
                if piece:
                    out.append(event("content_block_delta", {
                        "type": "content_block_delta",
                        "index": self.tool_blocks[upstream_index],
                        "delta": {"type": "input_json_delta", "partial_json": piece},
                    }))

            finish = choice.get("finish_reason")
            if finish:
                self.stop_reason = _stop_reason(finish, bool(self.tool_blocks))
        return out

    def broken(self, why):
        """The end of a reply the vendor never finished, as an error the client retries."""
        self.finished = True
        return [event("error", {"type": "error", "error": {
            "type": "overloaded_error",
            "message": "Viltrum: the vendor's reply broke off (%s), ask again" % why}})]

    def finish(self, stop_reason=None):
        if self.finished:
            return []
        self.finished = True
        out = []
        closed = self._close()
        if closed:
            out.append(closed)
        out.append(event("message_delta", {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason or self.stop_reason or "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": self.output_tokens or 0},
        }))
        out.append(event("message_stop", {"type": "message_stop"}))
        return out
