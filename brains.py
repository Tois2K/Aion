"""The brains the assistant can think with.

local   Your own model through Ollama (or any OpenAI-compatible server). Private and free.
claude  Claude through Anthropic's API. Fast, strong, and works while your GPU is busy,
        but the conversation is sent to Anthropic and each message costs a little.

Which one is active is a setting you switch in the interface (saved in
data/settings.json). Both give the agent loop the same stream of events:

    {"type": "thinking", "text"}   reasoning (Claude: a summary of it)
    {"type": "text", "text"}       answer text
    {"type": "tool_calls", "calls": [{"id", "name", "args"}]}
    {"type": "usage", "prompt_tokens"}
    {"type": "blocks", "blocks"}   Claude only: the raw reply, which must be sent back
                                   unchanged in the next request during tool use
"""
import json
import os
import uuid

import httpx

import config
import settings

ANTHROPIC_VERSION = "2023-06-01"
BINDING_BETA = "thinking-binding-controls-2026-08-01"


# ---- which brain is active (saved via settings.py) ----------------------------
def claude_key() -> str:
    return settings.claude_key()


def active() -> str:
    name = settings.get("brain", config.BRAIN)
    if name == "claude" and not claude_key():
        return "local"
    return name if name in ("local", "claude") else "local"


def set_active(name: str) -> None:
    if name not in ("local", "claude"):
        raise ValueError("Unknown brain.")
    if name == "claude" and not claude_key():
        raise ValueError("Add your Claude API key first, under Settings.")
    settings.update(brain=name)


def options() -> list[dict]:
    return [
        {"id": "local", "label": "Local", "model": settings.local_model(), "available": True,
         "note": "Your own GPU. Private and free."},
        {"id": "claude", "label": "Claude", "model": settings.claude_model(), "available": bool(claude_key()),
         "note": "Anthropic's API. Works while your GPU is busy; messages are sent to Anthropic."
         if claude_key() else "Add a Claude API key under Settings to use Claude."},
    ]


def current():
    return CLAUDE if active() == "claude" else LOCAL


# ---- local: Ollama / OpenAI-compatible ---------------------------------------
class ThinkSplitter:
    """Separates <think>...</think> text if the server leaves it inside the content."""

    def __init__(self):
        self.buf, self.mode = "", "start"  # start -> think -> answer

    def feed(self, text: str):
        """Returns (thinking_text, answer_text) for this chunk."""
        if self.mode == "answer":
            return "", text
        self.buf += text
        if self.mode == "start":
            stripped = self.buf.lstrip()
            if len(stripped) < 7 and "<think>".startswith(stripped):
                return "", ""  # could still become <think>, wait for more
            if not stripped.startswith("<think>"):
                self.mode, out, self.buf = "answer", self.buf, ""
                return "", out
            self.mode, self.buf = "think", stripped[len("<think>"):]
        if "</think>" in self.buf:
            thought, rest = self.buf.split("</think>", 1)
            self.mode, self.buf = "answer", ""
            return thought, rest.lstrip()
        keep = 8  # hold back a few characters in case "</think>" is split across chunks
        out, self.buf = self.buf[:-keep], self.buf[-keep:]
        return out, ""


def strip_think(text: str) -> str:
    if "</think>" in text:
        return text.split("</think>", 1)[1].lstrip()
    return text


class LocalBrain:
    name = "local"

    def __init__(self):
        self._client = None
        self._url = None

    @property
    def client(self):
        url = settings.local_url()
        if self._client is None or self._url != url:
            from openai import OpenAI
            self._client, self._url = OpenAI(base_url=url, api_key=config.API_KEY), url
        return self._client

    @property
    def model(self) -> str:
        return settings.local_model()

    def budget(self, context_size: int | None) -> int:
        return max(4000, (context_size or config.CONTEXT_SIZE) - config.RESPONSE_RESERVE)

    def stream(self, conv, tool_schemas):
        stream = self.client.chat.completions.create(
            model=settings.local_model(), messages=conv.messages(), tools=tool_schemas,
            temperature=0.6, stream=True, stream_options={"include_usage": True})
        try:
            calls, splitter = {}, ThinkSplitter()
            for chunk in stream:
                if getattr(chunk, "usage", None):
                    yield {"type": "usage", "prompt_tokens": chunk.usage.prompt_tokens or 0}
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                extra = delta.model_extra or {}
                reasoning = extra.get("reasoning") or extra.get("reasoning_content")
                if reasoning:
                    yield {"type": "thinking", "text": reasoning}
                if delta.content:
                    thought, answer = splitter.feed(delta.content)
                    if thought:
                        yield {"type": "thinking", "text": thought}
                    if answer:
                        yield {"type": "text", "text": answer}
                for i, tc in enumerate(delta.tool_calls or []):
                    key = tc.index if tc.index is not None else i
                    c = calls.setdefault(key, {"id": "", "name": "", "args": ""})
                    c["id"] = tc.id or c["id"]
                    if tc.function:
                        c["name"] += tc.function.name or ""
                        c["args"] += tc.function.arguments or ""
            if calls:
                for c in calls.values():
                    c["id"] = c["id"] or f"call_{uuid.uuid4().hex[:8]}"
                    c["args"] = c["args"] or "{}"
                yield {"type": "tool_calls", "calls": list(calls.values())}
        finally:
            stream.close()   # closing the connection makes Ollama stop generating

    def complete(self, prompt: str, json_mode: bool = False) -> str:
        kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
        resp = self.client.chat.completions.create(
            model=settings.local_model(), messages=[{"role": "user", "content": prompt}], temperature=0.3, **kwargs)
        return strip_think(resp.choices[0].message.content or "")


# ---- Claude: Anthropic Messages API -------------------------------------------
class ClaudeError(RuntimeError):
    pass


def _json_obj(raw: str) -> dict:
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _blocks(content) -> list[dict]:
    """A message's content (string or OpenAI-style parts) as Claude content blocks."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out = []
    for p in content or []:
        if p.get("type") == "text":
            out.append({"type": "text", "text": p.get("text", "")})
        elif p.get("type") == "image_url":
            url = p["image_url"]["url"]
            head, _, data = url.partition(",")
            media = head.removeprefix("data:").split(";")[0] or "image/jpeg"
            out.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": data}})
    return out


def to_claude(api_messages: list[dict]) -> tuple[str, list[dict]]:
    """The assistant's OpenAI-style messages -> Claude's (system, messages).

    - tool results become tool_result blocks in a user message, and the automatic
      image message after them joins that same message;
    - consecutive messages from the same side are merged;
    - Claude's own earlier replies are sent back exactly as received (_blocks),
      which Claude requires for its thinking during tool use.
    """
    system = api_messages[0]["content"] if api_messages and api_messages[0]["role"] == "system" else ""
    out: list[dict] = []
    body = api_messages[1 if system else 0:]
    # Thinking is only sent back for the reply in progress (it's required during tool use).
    # Thinking from earlier messages isn't needed, and it would be rejected if the
    # instructions changed since (new skills, memories, settings).
    current = 0
    for i, m in enumerate(body):
        if m["role"] == "user" and (i == 0 or body[i - 1]["role"] != "tool"):
            current = i

    def push(role, blocks):
        blocks = [b for b in blocks if not (b.get("type") == "text" and not b.get("text", "").strip())]
        if not blocks:
            return
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": list(blocks)})

    for i, m in enumerate(body):
        if m["role"] == "assistant":
            if m.get("_blocks"):
                blocks = [dict(b) for b in m["_blocks"]]
                if i < current:
                    blocks = [b for b in blocks if b.get("type") not in ("thinking", "redacted_thinking")]
                push("assistant", blocks)
            else:
                push("assistant", [{"type": "text", "text": m.get("content") or ""}] + [
                    {"type": "tool_use", "id": tc["id"], "name": tc["function"]["name"],
                     "input": _json_obj(tc["function"]["arguments"])} for tc in m.get("tool_calls") or []])
        elif m["role"] == "tool":
            push("user", [{"type": "tool_result", "tool_use_id": m["tool_call_id"],
                           "content": m.get("content") or "(no output)"}])
        else:
            push("user", _blocks(m.get("content")))
    return system, out


def claude_tools(tool_schemas: list[dict]) -> list[dict]:
    tools = [{"name": t["function"]["name"], "description": t["function"]["description"],
              "input_schema": t["function"]["parameters"]} for t in tool_schemas]
    if tools:
        tools[-1]["cache_control"] = {"type": "ephemeral"}   # cache the tool definitions
    return tools


class ClaudeBrain:
    name = "claude"

    @property
    def model(self) -> str:
        return settings.claude_model()

    def budget(self, context_size: int | None = None) -> int:
        # Claude can take 1M tokens, but every token costs money, so the assistant keeps it tidier.
        return max(8000, config.CLAUDE_CONTEXT_BUDGET - config.RESPONSE_RESERVE)

    def _headers(self) -> dict:
        return {"x-api-key": claude_key(), "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json"}

    def _body(self, system: str, messages: list[dict], tools=None, stream=False) -> dict:
        body = {
            "model": settings.claude_model(),
            "max_tokens": config.CLAUDE_MAX_TOKENS,
            "system": [{"type": "text", "text": system or "You are a helpful AI assistant.", "cache_control": {"type": "ephemeral"}}],
            "messages": messages,
            "thinking": {"type": "adaptive", "display": "summarized"},
            "cache_control": {"type": "ephemeral"},   # also cache the conversation so far
        }
        if config.CLAUDE_EFFORT:
            body["output_config"] = {"effort": config.CLAUDE_EFFORT}
        if tools:
            body["tools"] = tools
        if stream:
            body["stream"] = True
        return body   # note: no temperature, current Claude models reject it

    @staticmethod
    def _error(status: int, text: str) -> ClaudeError:
        try:
            msg = json.loads(text).get("error", {}).get("message", text)
        except ValueError:
            msg = text
        if status == 401:
            msg = "Claude didn't accept the API key. Check it under Settings."
        elif status == 429:
            msg = f"Claude's rate limit was reached; try again in a moment. ({msg})"
        elif status in (529, 503):
            msg = "Claude is overloaded right now; try again in a moment."
        return ClaudeError(f"Claude API ({status}): {msg}")

    def stream(self, conv, tool_schemas):
        system, messages = to_claude(conv.messages(keep_private=True))
        body = self._body(system, messages, claude_tools(tool_schemas), stream=True)
        url = f"{config.CLAUDE_URL.rstrip('/')}/v1/messages"
        headers = self._headers()
        with httpx.Client(timeout=httpx.Timeout(600, connect=20)) as client:
            for attempt in range(2):
                r = client.send(client.build_request("POST", url, headers=headers, json=body), stream=True)
                if r.status_code == 200:
                    break
                r.read()
                r.close()
                if attempt == 0 and r.status_code == 400 and "signature" in r.text and "thinking" in r.text:
                    # Claude refused earlier thinking (its instructions changed somewhere). Ask it
                    # to drop such blocks instead of failing, as the error message suggests.
                    headers = {**headers, "anthropic-beta": BINDING_BETA}
                    body = {**body, "thinking": {**body["thinking"],
                                                 "block_binding": {"prefix_mismatch_behavior": "drop_block"}}}
                    continue
                raise self._error(r.status_code, r.text)
            try:
                blocks: dict[int, dict] = {}
                partial: dict[int, str] = {}
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    ev = json.loads(line[5:])
                    kind = ev.get("type")
                    if kind == "message_start":
                        u = ev["message"].get("usage", {})
                        yield {"type": "usage", "prompt_tokens": u.get("input_tokens", 0)
                               + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)}
                    elif kind == "content_block_start":
                        blocks[ev["index"]] = dict(ev["content_block"])
                        if blocks[ev["index"]].get("type") == "tool_use":
                            partial[ev["index"]] = ""
                    elif kind == "content_block_delta":
                        b, d = blocks.get(ev["index"]), ev["delta"]
                        if b is None:
                            continue
                        dt = d.get("type")
                        if dt == "text_delta":
                            b["text"] = b.get("text", "") + d["text"]
                            yield {"type": "text", "text": d["text"]}
                        elif dt == "thinking_delta":
                            b["thinking"] = b.get("thinking", "") + d["thinking"]
                            if d["thinking"]:
                                yield {"type": "thinking", "text": d["thinking"]}
                        elif dt == "signature_delta":
                            b["signature"] = d["signature"]
                        elif dt == "input_json_delta":
                            partial[ev["index"]] += d.get("partial_json", "")
                    elif kind == "content_block_stop":
                        i = ev["index"]
                        if i in partial:
                            blocks[i]["input"] = _json_obj(partial.pop(i))
                    elif kind == "error":
                        e = ev.get("error", {})
                        raise ClaudeError(f"Claude API: {e.get('message', e)}")
                ordered = [blocks[i] for i in sorted(blocks)]
                calls = [{"id": b["id"], "name": b["name"], "args": json.dumps(b.get("input", {}), ensure_ascii=False)}
                         for b in ordered if b.get("type") == "tool_use"]
                yield {"type": "blocks", "blocks": ordered}
                if calls:
                    yield {"type": "tool_calls", "calls": calls}
            finally:
                r.close()

    def complete(self, prompt: str, json_mode: bool = False) -> str:
        body = self._body("You are the assistant's summarizer. Follow the instructions exactly.",
                          [{"role": "user", "content": prompt}])
        r = httpx.post(f"{config.CLAUDE_URL.rstrip('/')}/v1/messages", headers=self._headers(), json=body,
                       timeout=httpx.Timeout(300, connect=20))
        if r.status_code != 200:
            raise self._error(r.status_code, r.text)
        return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text").strip()


LOCAL = LocalBrain()
CLAUDE = ClaudeBrain()
