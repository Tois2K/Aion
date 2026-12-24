"""An AI assistant (local model or Claude) with web search and memory.

    python agent.py                      # chat in the terminal
    python agent.py "what happened in Sweden today?"
    python server.py                     # chat in the browser

Chat commands:  /memories  list what the assistant remembers
                /new       save this conversation to memory and start fresh
                /bye       save and quit (Ctrl+C or Ctrl+D also save)
Settings: config.py (defaults) and config_local.py (yours).
"""
import json
import re
import sys

import requests

import brains
import config
import settings
import tools
from memory.context import Conversation
from tools.browser import VIEW_MARK
from memory.store import get_store

for _stream in (sys.stdout, sys.stderr):   # Windows consoles: never crash on emoji or Swedish letters
    try:
        _stream.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass


def llm(prompt: str, json_mode: bool = False) -> str:
    """One plain model call without tools (used for summaries), with the active brain."""
    return brains.current().complete(prompt, json_mode)


_vision: dict[str, bool] = {}   # local model name -> can it see?


def vision_ok() -> bool:
    """Can the chat model see images? Asks Ollama once per model; assumes yes for other servers."""
    if brains.active() == "claude":
        return True
    setting = str(config.VISION).lower()
    if setting in ("on", "true", "1", "yes"):
        return True
    if setting in ("off", "false", "0", "no"):
        return False
    model = settings.local_model()
    if model not in _vision:
        _vision[model] = True
        native = settings.local_url().rstrip("/").removesuffix("/v1")
        if "localhost" in native or "127.0.0.1" in native:
            try:
                r = requests.post(f"{native}/api/show", json={"model": model}, timeout=5)
                caps = r.json().get("capabilities")
                if caps is not None:
                    _vision[model] = "vision" in caps
            except Exception:  # noqa: BLE001 - can't tell; let the model try
                pass
    return _vision[model]


def ask_stream(conv: Conversation, text: str, cancel=None, images=()):
    """Answer one message. `images` are media paths the user attached.
    `cancel` is an optional threading.Event that stops generation.
    Yields events as they happen:

    {"type": "thinking", "text"}            reasoning tokens (if the model thinks)
    {"type": "token", "text"}               answer tokens
    {"type": "tool_start", "id", "name", "args"}
    {"type": "tool_end", "id", "name", "ok", "preview", "images"}
    {"type": "done", "text"}                the full final answer
    """
    conv.start_turn(text, images if vision_ok() else ())
    try:
        overhead = len(json.dumps(tools.schemas()))
        brain = brains.current()   # stays the same for the whole reply
        for _ in range(config.MAX_STEPS):
            # Make sure the prompt fits, leaving room for the assistant's thinking and answer.
            for note in conv.fit(brain.budget(_context_size), overhead):
                yield {"type": "note", "text": note}
            raw = conv.raw_estimate(overhead)
            events = brain.stream(conv, tools.schemas())
            try:
                first = next(events, None)
            except Exception as e:  # noqa: BLE001
                if not _context_error(e):
                    raise
                # The server says it's still too big: tidy harder and try once more.
                for note in conv.fit(int(brain.budget(_context_size) * 0.7), overhead, force=True):
                    yield {"type": "note", "text": note}
                raw = conv.raw_estimate(overhead)
                events = brain.stream(conv, tools.schemas())
                first = next(events, None)

            content, calls, blocks = "", [], None
            pending = [first] if first is not None else []
            while True:
                ev = pending.pop() if pending else next(events, None)
                if ev is None:
                    break
                if cancel is not None and cancel.is_set():
                    events.close()   # closes the connection, so the model stops generating
                    content = (content + " [stopped]").strip()
                    conv.add({"role": "assistant", "content": content})
                    yield {"type": "done", "text": content}
                    return
                kind = ev["type"]
                if kind == "usage":
                    conv.last_prompt_tokens = ev["prompt_tokens"]
                    conv.calibrate(conv.last_prompt_tokens, raw)
                elif kind == "thinking":
                    yield {"type": "thinking", "text": ev["text"]}
                elif kind == "text":
                    content += ev["text"]
                    yield {"type": "token", "text": ev["text"]}
                elif kind == "tool_calls":
                    calls = ev["calls"]
                elif kind == "blocks":
                    blocks = ev["blocks"]

            reply = {"role": "assistant", "content": content}
            if blocks:
                reply["_blocks"] = blocks   # Claude needs its own reply back unchanged
            if not calls:
                conv.add(reply)
                yield {"type": "done", "text": content}
                return

            reply["tool_calls"] = [{"id": c["id"], "type": "function",
                                    "function": {"name": c["name"], "arguments": c["args"]}} for c in calls]
            conv.add(reply)
            seen = []  # images produced by this round's tools
            for c in calls:
                if cancel is not None and cancel.is_set():
                    result = "Cancelled by the user."
                    conv.add({"role": "tool", "tool_call_id": c["id"], "content": result})
                    continue
                yield {"type": "tool_start", "id": c["id"], "name": c["name"], "args": _args(c["args"])}
                result = tools.call(c["name"], c["args"])
                pics = []
                if isinstance(result, tools.ToolResult):
                    result, pics = result.text, result.images
                    if pics and not vision_ok():
                        result += " (The image can't be shown to you: this model has no vision.)"
                conv.add({"role": "tool", "tool_call_id": c["id"], "content": result})
                if c["name"].startswith("browser_"):
                    conv.collapse_old_views(VIEW_MARK)
                seen += pics
                yield {"type": "tool_end", "id": c["id"], "name": c["name"],
                       "ok": not result.startswith("Error"), "preview": result[:160],
                       "images": [p for p, _ in pics]}
            if vision_ok():
                conv.add_tool_images(seen)

        answer = "(Stopped: reached the tool-call limit without a final answer.)"
        conv.add({"role": "assistant", "content": answer})
        yield {"type": "done", "text": answer}
    finally:
        conv.end_turn()


_context_size = None   # learned from the server's error message, if it tells us


def _context_error(e: Exception) -> bool:
    """Is this the server saying the prompt doesn't fit? Remembers the real size if it says."""
    global _context_size
    text = f"{e} {json.dumps(getattr(e, 'body', None) or {}, default=str)}"
    if not any(k in text.lower() for k in ("context", "too long", "maximum")):
        return False
    m = (re.search(r'"n_ctx"\s*:\s*(\d+)', text)
         or re.search(r"context (?:length|size|window)\D{0,25}(\d{3,7})", text, re.I))
    if m:
        _context_size = int(m.group(1))
    return True


def _args(raw: str) -> dict:
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return {}


def ask(conv: Conversation, text: str, echo: bool = False) -> str:
    """Answer one message and return the final text (optionally printing as it streams)."""
    final = ""
    for ev in ask_stream(conv, text):
        if ev["type"] == "tool_start":
            print(f"  🔧 {ev['name']}({json.dumps(ev['args'], ensure_ascii=False)})", file=sys.stderr)
        elif ev["type"] == "token" and echo:
            print(ev["text"], end="", flush=True)
        elif ev["type"] == "done":
            final = ev["text"]
    return final


def save(conv: Conversation) -> None:
    print("  💾 Saving conversation to memory...", file=sys.stderr)
    name = conv.end_session()
    if name:
        print(f"  💾 Saved as data/conversations/{name}", file=sys.stderr)


def main():
    store = get_store()
    conv = Conversation(store, llm)

    if len(sys.argv) > 1:
        print(ask(conv, " ".join(sys.argv[1:])))
        save(conv)
        return

    print(f"Chatting with {brains.current().model}. Memory: {config.DATA_DIR}\n"
          f"Commands: /memories  /new  /bye\n")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            save(conv)
            break
        if not text:
            continue
        if text == "/bye":
            save(conv)
            break
        if text == "/new":
            save(conv)
            print("  ✨ New conversation.\n")
            continue
        if text == "/memories":
            for f in store.facts():
                print(f"  [{f['id']}] {f['text']}")
            print(f"  ({len(store.facts())} facts, {len(store.episodes())} past conversations)\n")
            continue
        print(f"\n{settings.assistant_name()}: ", end="", flush=True)
        ask(conv, text, echo=True)
        print("\n")


if __name__ == "__main__":
    main()
