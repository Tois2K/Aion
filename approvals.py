"""Asking the user for permission in the middle of a reply.

A tool (e.g. run_command in "ask" mode) calls request(). That sends an
"approval" event into the chat stream, where the interface shows the command
with Allow / Don't allow buttons, and then waits here until the user answers
(POST /api/approvals/<id>), presses Stop, or the wait times out.

Only one reply runs at a time (server.busy), so a single module-level context is enough.
"""
import threading
import uuid

WAIT_SECONDS = 15 * 60

_lock = threading.Lock()
_emit = None            # function(event dict) for the current reply, or None
_cancel = None          # threading.Event set when the user presses Stop
_pending: dict[str, dict] = {}


def begin(emit, cancel) -> None:
    """Called by the server when a reply starts."""
    global _emit, _cancel
    with _lock:
        _emit, _cancel = emit, cancel


def end() -> None:
    global _emit, _cancel
    with _lock:
        _emit, _cancel = None, None
        for p in _pending.values():
            p["allow"] = False
            p["event"].set()
        _pending.clear()


def cancelled() -> bool:
    return bool(_cancel is not None and _cancel.is_set())


def cancel_event():
    return _cancel


def request(kind: str, title: str, detail: str = "", why: str = "", extra: str = "") -> tuple[bool, str]:
    """Ask the user. Returns (allowed, reason when not)."""
    emit = _emit
    if emit is None:
        return False, "permission can only be given in the web interface"
    aid = uuid.uuid4().hex[:12]
    p = {"event": threading.Event(), "allow": False}
    with _lock:
        _pending[aid] = p
    emit({"type": "approval", "id": aid, "kind": kind, "title": title, "detail": detail, "why": why, "extra": extra})
    waited = 0.0
    while not p["event"].wait(0.25):
        waited += 0.25
        if cancelled():
            break
        if waited >= WAIT_SECONDS:
            break
    with _lock:
        _pending.pop(aid, None)
    allowed = bool(p["allow"]) and p["event"].is_set()
    if emit is _emit and emit is not None:
        emit({"type": "approval_done", "id": aid, "allow": allowed})
    if allowed:
        return True, ""
    if cancelled():
        return False, "the user pressed Stop"
    if not p["event"].is_set():
        return False, "the user didn't answer in time"
    return False, "the user said no"


def answer(aid: str, allow: bool) -> bool:
    with _lock:
        p = _pending.get(aid)
        if not p:
            return False
        p["allow"] = bool(allow)
        p["event"].set()
        return True
