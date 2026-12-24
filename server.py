"""Browser interface for the assistant.

    python server.py            # opens http://localhost:7860

Only reachable from this computer by default. Set HOST = "0.0.0.0" in
config_local.py to use it from other devices on your network.
"""
import asyncio
import atexit
import copy
import json
import queue
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import agent
import brains
import config
import settings
import ui_store
import approvals
import library
from tools import custom as tool_store
from tools import terminal
import gpu
from memory.chats import ChatStore, auto_title, new_id, now
from memory import media
from memory.context import Conversation, memorize
from memory.store import get_store
from skills.store import get_skill_store

UI_FILE = Path(__file__).resolve().parent / "ui" / "index.html"

app = FastAPI(title="AI assistant")


LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


@app.middleware("http")
async def same_origin_only(request, call_next):
    """Only this page may change things. Other websites open in the browser can't send
    requests here (Origin check), and look-alike domains pointing at this computer can't
    either (Host check). Reaching it from other devices needs HOST set in config."""
    from fastapi.responses import JSONResponse
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
    if config.HOST in ("127.0.0.1", "localhost") and host not in LOCAL_HOSTS:
        return JSONResponse({"detail": "Unknown host."}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin.split("://", 1)[-1].lower() != (request.headers.get("host") or "").lower():
            return JSONResponse({"detail": "Requests from other websites aren't allowed."}, status_code=403)
    return await call_next(request)
store = get_store()
skills = get_skill_store()
chats = ChatStore()
busy = threading.Lock()          # held while the assistant is answering
files = threading.Lock()         # serializes chat file writes
memorizer = ThreadPoolExecutor(max_workers=1)  # summarizes chats in the background


class Session:
    """The chat that's open right now."""

    def __init__(self, data: dict | None = None):
        d = data or {}
        self.id = d.get("id") or new_id()
        self.title = d.get("title", "")
        self.title_auto = d.get("title_auto", True)   # False once you rename it
        self.created = d.get("created") or now()
        self.updated = d.get("updated") or self.created
        self.episode = d.get("episode")               # its summary in data/conversations/
        self.dirty = d.get("dirty", False)            # changed since it was last summarized
        self.display = d.get("display", [])
        self.conv = Conversation(store, agent.llm)
        self.conv.turns = d.get("turns", [])
        self.conv.summary = d.get("summary", "")

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "title_auto": self.title_auto,
                "created": self.created, "updated": self.updated, "episode": self.episode,
                "dirty": self.dirty, "display": self.display,
                "turns": self.conv.turns, "summary": self.conv.summary}

    def public(self) -> dict:
        return {"id": self.id, "title": self.title, "display": self.display}

    def save(self) -> None:
        if self.display:  # empty chats aren't worth a file
            chats.save(self.to_dict())


current = Session()


def finalize(session: Session) -> None:
    """Summarize a chat into long-term memory in the background (only if it changed)."""
    if not session.dirty or not (session.conv.turns or session.conv.summary):
        return
    turns, summary = copy.deepcopy(session.conv.turns), session.conv.summary
    chat_id, episode = session.id, session.episode
    session.dirty = False
    with files:
        session.save()

    def job():
        while gpu.is_paused() and brains.active() == "local":   # don't load Qwen back while the GPU is free
            time.sleep(10)
        result = memorize(store, agent.llm, turns, summary, episode)
        if not result:
            return
        with files:
            if current.id == chat_id:
                target = current
            else:
                try:
                    target = Session(chats.load(chat_id))
                except FileNotFoundError:  # deleted meanwhile: drop its summary too
                    store.remove_episode(result["episode"])
                    return
            target.episode = result["episode"]
            if target.title_auto:
                target.title = result["title"]
            target.save()

    memorizer.submit(job)


class Message(BaseModel):
    text: str = ""
    images: list[str] = []   # data: URLs from the browser


class Rename(BaseModel):
    title: str


NO_CACHE = {"Cache-Control": "no-store"}


@app.get("/")
def index():
    return FileResponse(ui_store.current_path(), media_type="text/html", headers=NO_CACHE)


VENDOR = {"marked.min.js", "purify.min.js"}


@app.get("/vendor/{name}")
def vendor(name: str):
    """Scripts the page needs, served locally so everything works without internet."""
    if name not in VENDOR:
        raise HTTPException(404)
    return FileResponse(UI_FILE.parent / "vendor" / name, media_type="text/javascript",
                        headers={"Cache-Control": "max-age=86400"})


@app.get("/icon.svg")
def icon():
    return FileResponse(UI_FILE.parent / "icon.svg", media_type="image/svg+xml")


@app.get("/safe")
def safe_index():
    """The original page, untouched by customizations: the way back if a change broke the page."""
    return FileResponse(UI_FILE, media_type="text/html", headers=NO_CACHE)


@app.get("/api/status")
def status():
    brain = brains.current()
    local = brain.name == "local" and ("localhost" in settings.local_url() or "127.0.0.1" in settings.local_url())
    return {"model": brain.model, "brain": brain.name, "local": local, "name": settings.assistant_name(), "terminal": terminal.mode(),
            "needs_setup": not settings.claude_key() and not _local_reachable(),
            "facts": len(store.facts()), "conversations": len(store.episodes()),
            "memory_search": store.embed_ok, "user": _user_name(), "vision": agent.vision_ok()}


@app.get("/media/{rest:path}")
def get_media(rest: str):
    try:
        path = media.abs_path(f"media/{rest}")
    except ValueError:
        raise HTTPException(404, "Not found.")
    if not path.exists():
        raise HTTPException(404, "That image was deleted.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=31536000, immutable"})


# ---- chatting ----------------------------------------------------------------
@app.post("/api/chat")
async def chat(msg: Message):
    text = msg.text.strip()
    if not text and not msg.images:
        raise HTTPException(400, "Message is empty.")
    if len(msg.images) > 6:
        raise HTTPException(400, "Attach up to 6 images per message.")
    try:
        images = [media.save_data_url(u) for u in msg.images]
    except Exception:  # noqa: BLE001 - bad upload
        raise HTTPException(400, "One of the images couldn't be read. Try a JPG or PNG.")
    if gpu.is_paused() and brains.active() == "local":
        raise HTTPException(423, "The assistant is paused to keep your graphics card free. Press Resume, or switch to Claude.")
    if not busy.acquire(blocking=False):
        raise HTTPException(409, "The assistant is still answering the previous message.")

    # The model runs in a worker thread; this request just relays its events.
    # If the browser disconnects (Stop button, closed tab), `cancel` tells the
    # worker to stop, which also stops Ollama from generating.
    session = current
    q: queue.Queue = queue.Queue()
    cancel = threading.Event()

    def work():
        approvals.begin(q.put, cancel)
        # blocks keep the reply in order: text, steps, more text...
        entry = {"role": "assistant", "text": "", "blocks": [], "thought": "", "thought_s": 0}
        blocks = entry["blocks"]
        started = None
        try:
            for ev in agent.ask_stream(session.conv, text, cancel, images):
                kind = ev["type"]
                if kind == "thinking":
                    started = started or time.time()
                    entry["thought"] += ev["text"]
                elif started and not entry["thought_s"]:
                    entry["thought_s"] = max(1, round(time.time() - started))
                if kind == "token":
                    if blocks and blocks[-1]["kind"] == "text":
                        blocks[-1]["text"] += ev["text"]
                    else:
                        blocks.append({"kind": "text", "text": ev["text"]})
                elif kind == "note":
                    blocks.append({"kind": "step", "id": "", "name": "_note", "args": {"text": ev["text"]}, "ok": True})
                elif kind == "tool_start":
                    blocks.append({"kind": "step", "id": ev["id"], "name": ev["name"], "args": ev["args"], "ok": None})
                elif kind == "tool_end":
                    for b in blocks:
                        if b.get("id") == ev["id"]:
                            b["ok"], b["images"] = ev["ok"], ev.get("images", [])
                            if ev["name"].startswith("browser_") and ev["name"] != "browser_read":
                                b["note"] = (ev.get("preview") or "").split("\n")[0].rstrip(".")
                elif kind == "done":
                    entry["text"] = ev["text"]
                    if ev["text"] and not any(b["kind"] == "text" for b in blocks):
                        blocks.append({"kind": "text", "text": ev["text"]})
                q.put(ev)
        except Exception as e:  # noqa: BLE001 - show the problem in the chat
            entry["error"] = _explain(e)
            q.put({"type": "error", "text": entry["error"]})
        finally:
            if cancel.is_set():
                if blocks and blocks[-1]["kind"] == "text":
                    blocks[-1]["text"] += "\n\n*Stopped.*"
                else:
                    blocks.append({"kind": "text", "text": "*Stopped.*"})
            with files:
                user = {"role": "user", "text": text}
                if images:
                    user["images"] = images
                session.display += [user, entry]
                if session.title_auto and not session.title:
                    session.title = auto_title(text) if text else "Image"
                session.updated, session.dirty = now(), True
                session.save()
            approvals.end()
            busy.release()
            q.put(None)

    threading.Thread(target=work, daemon=True).start()

    async def events():
        try:
            while (ev := await asyncio.to_thread(q.get)) is not None:
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            cancel.set()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---- saved chats -------------------------------------------------------------
def _switch(make):
    """Close the open chat (summarizing it in the background) and open another."""
    global current
    if not busy.acquire(blocking=False):
        raise HTTPException(409, "The assistant is still answering. Stop it first.")
    try:
        finalize(current)
        with files:
            current = make()
        return current.public()
    finally:
        busy.release()


@app.get("/api/session")
def session():
    return current.public()


@app.get("/api/chats")
def list_chats():
    return {"chats": chats.list(), "current": current.id}


@app.post("/api/chats/new")
def new_chat():
    if not current.display:
        return current.public()
    return _switch(Session)


@app.post("/api/chats/{chat_id}/open")
def open_chat(chat_id: str):
    if chat_id == current.id:
        return current.public()
    try:
        data = chats.load(chat_id)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(404, str(e))
    return _switch(lambda: Session(data))


@app.patch("/api/chats/{chat_id}")
def rename_chat(chat_id: str, r: Rename):
    title = " ".join(r.title.split())[:120]
    if not title:
        raise HTTPException(400, "A chat needs a name.")
    with files:
        if chat_id == current.id:
            current.title, current.title_auto = title, False
            current.save()
        else:
            try:
                s = Session(chats.load(chat_id))
            except (ValueError, FileNotFoundError) as e:
                raise HTTPException(404, str(e))
            s.title, s.title_auto = title, False
            s.save()
    return {"title": title}


@app.delete("/api/chats/{chat_id}")
def delete_chat(chat_id: str):
    global current
    is_current = chat_id == current.id
    if is_current and not busy.acquire(blocking=False):
        raise HTTPException(409, "The assistant is still answering. Stop it first.")
    try:
        with files:
            episode = current.episode if is_current else _episode_of(chat_id)
            media.delete_refs(json.dumps(current.to_dict() if is_current else _load_or_empty(chat_id)))
            chats.delete(chat_id)
            store.remove_episode(episode)
            if is_current:
                current = Session()
        return {"session": current.public()}
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        if is_current:
            busy.release()


def _load_or_empty(chat_id: str) -> dict:
    try:
        return chats.load(chat_id)
    except FileNotFoundError:
        return {}


def _episode_of(chat_id: str):
    try:
        return chats.load(chat_id).get("episode")
    except FileNotFoundError:
        return None


def _local_reachable() -> bool:
    import requests
    try:
        requests.get(settings.local_url().rstrip("/").removesuffix("/v1") + "/api/tags", timeout=1.5)
        return True
    except Exception:  # noqa: BLE001
        return False


# ---- settings (the Settings panel) ---------------------------------------------
CLAUDE_MODELS = [
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5", "note": "Fastest and cheapest. Great for everyday questions."},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "note": "Smart and fast. The best all-round choice."},
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5", "note": "The most capable. Costs more; for hard tasks."},
]


class SettingsIn(BaseModel):
    assistant_name: str | None = None
    anthropic_api_key: str | None = None      # "" removes it
    claude_model: str | None = None
    local_model: str | None = None
    local_url: str | None = None
    terminal_mode: str | None = None


class ApprovalIn(BaseModel):
    allow: bool


@app.post("/api/approvals/{aid}")
def approval_answer(aid: str, a: ApprovalIn):
    if not approvals.answer(aid, a.allow):
        raise HTTPException(404, "That question has already been answered or has expired.")
    return {"ok": True}


def _settings_out() -> dict:
    key = settings.claude_key()
    return {"assistant_name": settings.assistant_name(), "has_key": bool(key),
            "key_hint": f"…{key[-4:]}" if len(key) > 8 else "", "claude_model": settings.claude_model(),
            "claude_models": CLAUDE_MODELS, "local_model": settings.local_model(), "local_url": settings.local_url(),
            "brain": brains.active(), "terminal_mode": terminal.mode()}


@app.get("/api/settings")
def settings_get():
    return _settings_out()


@app.post("/api/settings")
def settings_set(s: SettingsIn):
    changes = {}
    if s.assistant_name is not None:
        name = " ".join(s.assistant_name.split())[:40]
        if not name:
            raise HTTPException(400, "The name can't be empty.")
        changes["assistant_name"] = name
        store.set_assistant_name(name)
    if s.anthropic_api_key is not None:
        key = s.anthropic_api_key.strip()
        if key and not key.startswith("sk-ant-"):
            raise HTTPException(400, "That doesn't look like a Claude API key. It should start with sk-ant-.")
        changes["anthropic_api_key"] = key or None
        if key and not settings.get("brain"):
            changes["brain"] = "claude"
    if s.claude_model is not None:
        if s.claude_model not in {m["id"] for m in CLAUDE_MODELS}:
            raise HTTPException(400, "Unknown Claude model.")
        changes["claude_model"] = s.claude_model
    if s.local_model is not None:
        changes["local_model"] = s.local_model.strip() or None
    if s.local_url is not None:
        changes["local_url"] = s.local_url.strip() or None
    if s.terminal_mode is not None:
        if s.terminal_mode not in terminal.MODES:
            raise HTTPException(400, "Unknown terminal setting.")
        changes["terminal_mode"] = s.terminal_mode
    settings.update(**changes)
    return _settings_out()


@app.post("/api/settings/test")
def settings_test():
    """Send a tiny message with the active brain, to check the key or the local model."""
    try:
        reply = brains.current().complete("Reply with just the word: OK")
        return {"ok": True, "brain": brains.active(), "reply": reply.strip()[:60]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "brain": brains.active(), "error": _explain(e)}


# ---- tools the assistant wrote ---------------------------------------------------
@app.get("/api/tools")
def tools_list():
    import tools
    builtin = [{"name": t["function"]["name"], "description": t["function"]["description"]}
               for t in tools.schemas() if t["function"]["name"] in tools.builtin_names()]
    return {"builtin": builtin, "custom": tool_store.list_all()}


@app.post("/api/tools/{name}/approve")
def tools_approve(name: str):
    try:
        return tool_store.approve(name)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/tools/{name}/disable")
def tools_disable(name: str):
    tool_store.disable(name)
    return {"ok": True}


@app.delete("/api/tools/{name}")
def tools_delete(name: str):
    tool_store.delete(name)
    return {"ok": True}


# ---- the library -------------------------------------------------------------------
class ArticleIn(BaseModel):
    title: str
    category: str
    body: str
    tags: str = ""
    sources: str = ""


@app.get("/api/library")
def library_list():
    return {"articles": library.all_articles(), "categories": library.categories()}


@app.get("/api/library/search")
def library_search(q: str = ""):
    return {"hits": library.search(q, 20)}


@app.get("/api/library/{slug}")
def library_get(slug: str):
    a = library.get(slug)
    if not a:
        raise HTTPException(404, "This article doesn't exist (any more).")
    return a


@app.put("/api/library/{slug}")
def library_put(slug: str, a: ArticleIn):
    old = library.get(slug)
    try:
        return library.save(slug, a.title, a.category, a.body, tags=a.tags, sources=a.sources,
                            author=(old or {}).get("author", "user") if old and old["author"] != "built-in" else "user")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/library")
def library_new(a: ArticleIn):
    slug = library.slugify(a.title)
    while library.get(slug):
        slug = f"{slug}-2"
    try:
        return library.save(slug, a.title, a.category, a.body, tags=a.tags, sources=a.sources, author="user")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/library/{slug}")
def library_delete(slug: str):
    try:
        return {"result": library.delete(slug)}
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- interface versions -------------------------------------------------------------
class VersionIn(BaseModel):
    id: str


@app.get("/api/ui")
def ui_info():
    return {"customized": ui_store.is_customized(), "versions": ui_store.versions()}


@app.post("/api/ui/undo")
def ui_undo():
    try:
        return {"undone": ui_store.undo()}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/ui/restore")
def ui_restore(v: VersionIn):
    try:
        ui_store.restore(v.id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/ui/reset")
def ui_reset():
    ui_store.reset()
    return {"ok": True}


# ---- which brain the assistant thinks with ------------------------------------------------
class BrainChoice(BaseModel):
    brain: str


@app.get("/api/brain")
def brain_get():
    return {"active": brains.active(), "options": brains.options()}


@app.post("/api/brain")
def brain_set(b: BrainChoice):
    if busy.locked():
        raise HTTPException(409, "The assistant is answering. Switch when it's done.")
    try:
        brains.set_active(b.brain)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"active": brains.active(), "options": brains.options()}


# ---- freeing the graphics card ------------------------------------------------
@app.get("/api/gpu")
def gpu_status():
    return gpu.status()


@app.post("/api/gpu/free")
def gpu_free():
    if not busy.acquire(blocking=False):
        raise HTTPException(409, "The assistant is answering. Stop it first, then free the VRAM.")
    try:
        return gpu.free()
    finally:
        busy.release()


@app.post("/api/gpu/resume")
def gpu_resume():
    return gpu.resume()


# ---- the user using the assistant's browser (e.g. to pass a "verify you are human" check) -
class Click(BaseModel):
    x: float
    y: float


@app.post("/api/browser/view")
def browser_view():
    from tools.browser import live_view
    try:
        return live_view()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Couldn't look at the assistant's browser: {e}")


@app.post("/api/browser/click")
def browser_click(c: Click):
    from tools.browser import human_click
    try:
        return human_click(c.x, c.y)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"The click didn't go through: {e}")


# ---- memories ----------------------------------------------------------------
@app.get("/api/memories")
def memories():
    return {"facts": store.facts(), "conversations": len(store.episodes())}


@app.delete("/api/memories/{fact_id}")
def delete_memory(fact_id: str):
    result = store.remove_fact(fact_id)
    if result.startswith("No fact"):
        raise HTTPException(404, result)
    return {"result": result}


# ---- skills ------------------------------------------------------------------
class SkillIn(BaseModel):
    description: str
    body: str


@app.get("/api/skills")
def list_skills():
    return {"skills": skills.list()}


@app.get("/api/skills/{name}")
def get_skill(name: str):
    try:
        return skills.get(name)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(404, str(e))


@app.put("/api/skills/{name}")
def put_skill(name: str, s: SkillIn):
    try:
        return skills.save(name, s.description, s.body, author="user")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/skills/{name}")
def delete_skill(name: str):
    try:
        skills.delete(name)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(404, str(e))
    return {"deleted": name}


# ---- helpers -----------------------------------------------------------------
def _user_name() -> str:
    for line in store.profile().splitlines():
        if "name is" in line.lower() and "his" in line.lower():
            return line.rsplit("is", 1)[1].strip(" .")
    return ""


def _explain(e: Exception) -> str:
    text = str(e)
    if "Connection" in type(e).__name__ or "Connect" in text:
        return f"Can't reach the local model server at {settings.local_url()}. Is Ollama running? Or pick Claude in the menu next to the name."
    if "not found" in text.lower() and "model" in text.lower():
        return f"Model '{settings.local_model()}' wasn't found. Check the local model name under Settings against `ollama list`."
    if type(e).__name__ == "ClaudeError":
        return text
    if "does not support" in text and "image" in text.lower():
        return ("This model can't see images. Use a version of the model with vision, "
                "or set VISION = \"off\" in config_local.py.")
    if "does not support tools" in text:
        return "This model's template doesn't support tools. Its Modelfile TEMPLATE needs a .Tools section."
    return f"{type(e).__name__}: {text}"


@atexit.register
def _save_on_exit():
    try:
        finalize(current)
        print("Saving the open chat to memory...")
        memorizer.shutdown(wait=True)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    host, port = config.HOST, config.PORT
    url = f"http://localhost:{port}"
    print(f"{settings.assistant_name()} is running at {url}")
    print(f"If a design change ever breaks the page, open {url}/safe")
    print("Close this window to stop.")
    if config.OPEN_BROWSER:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
