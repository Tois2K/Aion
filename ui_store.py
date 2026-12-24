"""The interface the assistant can redesign by chat.

The original page is ui/index.html and is never changed. The first time the
assistant edits the interface, it's copied to data/ui/index.html, and from then
on that copy is what the browser gets. Every change keeps the previous version
in data/ui/history/, so any change can be undone.

If a change ever breaks the page, http://localhost:<port>/safe always shows the
original page, where Settings -> Interface can undo or reset.
"""
import datetime
import re
import shutil
import threading

import config

ORIGINAL = config.ROOT / "ui" / "index.html"
DIR = config.DATA_DIR / "ui"
CUSTOM = DIR / "index.html"
HISTORY = DIR / "history"
KEEP_VERSIONS = 60
MARKER = "/* ---- customizations (the assistant adds design changes here) ---- */"
REQUIRED = ['id="log"', 'id="input"', 'id="form"', 'id="send"', "<script>", "</script>", "</html>"]
_lock = threading.Lock()


def current_path():
    return CUSTOM if CUSTOM.exists() else ORIGINAL


def text() -> str:
    return current_path().read_text(encoding="utf-8")


def is_customized() -> bool:
    try:
        return CUSTOM.exists() and CUSTOM.read_bytes() != ORIGINAL.read_bytes()
    except OSError:
        return False


def versions() -> list[dict]:
    if not HISTORY.exists():
        return []
    out = []
    for f in sorted(HISTORY.glob("*.html"), reverse=True):
        note = ""
        meta = f.with_suffix(".txt")
        if meta.exists():
            note = meta.read_text(encoding="utf-8").strip()
        out.append({"id": f.stem, "note": note})
    return out


def _backup(note: str) -> None:
    HISTORY.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    shutil.copy2(current_path(), HISTORY / f"{stamp}.html")
    (HISTORY / f"{stamp}.txt").write_text(note, encoding="utf-8")
    for old in sorted(HISTORY.glob("*.html"))[:-KEEP_VERSIONS]:
        old.unlink(missing_ok=True)
        old.with_suffix(".txt").unlink(missing_ok=True)


def check(html: str) -> str:
    """Return a reason the page would be broken, or '' if it looks fine."""
    missing = [r for r in REQUIRED if r not in html]
    if missing:
        return ("that change would remove parts the page needs to work (" + ", ".join(missing) +
                "). Make a smaller change that keeps them.")
    for tag in ("style", "script"):
        if html.count(f"<{tag}") != html.count(f"</{tag}>"):
            return f"that change would leave a <{tag}> tag unclosed."
    m = re.search(r"<style>(.*?)</style>", html, re.S)
    if m and m.group(1).count("{") != m.group(1).count("}"):
        return "the CSS braces { } wouldn't balance after that change."
    return ""


# Code the assistant may not add to the page: it could approve commands or tools, or change
# settings, without the user. (The page's own buttons for that stay as they are.)
FORBIDDEN = [r"fetch\s*\(", r"XMLHttpRequest", r"sendBeacon", r"WebSocket", r"EventSource", r"\bapi\s*\(", r"\bpost\s*\(",
             r"/api/", r"approv", r"answerApproval", r"\.click\s*\(", r"dispatchEvent", r"\beval\s*\(", r"Function\s*\(",
             r"\bimport\s*\(", r"<script[^>]*\bsrc", r"<iframe", r"terminal_mode", r"\bsetTimeout\s*\(\s*['\"]",
             r"<form", r"formaction", r"\.submit\s*\("]


def _new_code(old: str, new: str) -> str:
    for pattern in FORBIDDEN:
        if len(re.findall(pattern, new, re.I)) > len(re.findall(pattern, old, re.I)):
            return re.sub(r"\\[sbw]|[\\*?()\[\]]", "", pattern)
    return ""


def edit(old: str, new: str, note: str = "") -> str:
    with _lock:
        html = text()
        n = html.count(old) if old else 0
        if n == 0:
            raise ValueError("That text wasn't found. Use ui_search or ui_read to copy the exact current text.")
        if n > 1:
            raise ValueError(f"That text appears {n} times. Include more surrounding lines so it's unique.")
        added = _new_code(old, new)
        if added:
            raise ValueError(f"Not saved: design changes can't add code that talks to the server or clicks things ({added}). "
                             "To add a button that sends a message, call the page's sendMessage(\"...\") function.")
        result = html.replace(old, new, 1)
        problem = check(result)
        if problem:
            raise ValueError("Not saved: " + problem)
        _backup(note or "change")
        DIR.mkdir(parents=True, exist_ok=True)
        CUSTOM.write_text(result, encoding="utf-8")
        return result


def _drop_if_original() -> None:
    """A copy identical to the original is removed, so future updates of the original show up."""
    if CUSTOM.exists() and CUSTOM.read_bytes() == ORIGINAL.read_bytes():
        CUSTOM.unlink()


def undo() -> str:
    with _lock:
        v = versions()
        if not v:
            raise ValueError("There's nothing to undo.")
        f = HISTORY / f"{v[0]['id']}.html"
        shutil.copy2(f, CUSTOM)
        _drop_if_original()
        f.unlink()
        f.with_suffix(".txt").unlink(missing_ok=True)
        return v[0]["note"]


def restore(version_id: str) -> None:
    with _lock:
        if not re.fullmatch(r"[\w-]+", version_id or ""):
            raise ValueError("Unknown version.")
        f = HISTORY / f"{version_id}.html"
        if not f.exists():
            raise ValueError("That version doesn't exist anymore.")
        _backup("restoring an older version")
        shutil.copy2(f, CUSTOM)
        _drop_if_original()


def reset() -> None:
    """Back to the original design (the current one is kept in the history)."""
    with _lock:
        if CUSTOM.exists():
            _backup("going back to the original")
            CUSTOM.unlink()
