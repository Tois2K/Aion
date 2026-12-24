"""Saved chats, so old conversations can be reopened and continued.

Each chat is one JSON file in data/chats/:
    display  what the interface shows (messages, tool steps, thinking)
    turns    what the model sees (same messages, with old tool results trimmed)
    summary  the rolling summary of turns that were compacted away
    episode  the file in data/conversations/ that holds this chat's long-term summary
"""
import datetime
import json
import re
import secrets
from pathlib import Path

import config

ID_RE = re.compile(r"^[\w-]{6,64}$")


def new_id() -> str:
    return f"{datetime.datetime.now():%Y-%m-%d_%H%M%S}_{secrets.token_hex(2)}"


def now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def auto_title(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return (cut or text[:limit]) + "…"


class ChatStore:
    def __init__(self, root: Path = config.DATA_DIR / "chats"):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, chat_id: str) -> Path:
        if not ID_RE.match(chat_id or ""):
            raise ValueError("Not a valid chat id.")
        return self.root / f"{chat_id}.json"

    def list(self) -> list[dict]:
        out = []
        for f in self.root.glob("*.json"):
            try:
                c = json.loads(f.read_text(encoding="utf-8"))
                out.append({"id": c["id"], "title": c.get("title") or "Untitled chat",
                            "created": c.get("created", ""), "updated": c.get("updated", "")})
            except (OSError, ValueError, KeyError):
                continue  # skip a broken file rather than hide every chat
        return sorted(out, key=lambda c: c["updated"], reverse=True)

    def load(self, chat_id: str) -> dict:
        path = self._path(chat_id)
        if not path.exists():
            raise FileNotFoundError("That chat doesn't exist anymore.")
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, chat: dict) -> None:
        path = self._path(chat["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(chat, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)  # atomic, so a crash never leaves half a file

    def delete(self, chat_id: str) -> None:
        self._path(chat_id).unlink(missing_ok=True)
