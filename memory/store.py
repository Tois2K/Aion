"""Long-term memory.

The Markdown files in DATA_DIR are the source of truth, so you can read and
edit them by hand (or in Obsidian):

    data/profile.md          who the assistant and the user are - always in the prompt
    data/facts.md            one fact per line, added by the assistant or by you
    data/conversations/*.md  short summaries of past chats

A small SQLite file (data/.index.sqlite) caches embeddings so only new or
edited lines are ever embedded. Search is a cosine similarity over all items
in numpy, which takes milliseconds even with thousands of memories.
"""
import datetime
import hashlib
import re
import sqlite3
import sys
import threading

import numpy as np
import requests

import config
import gpu

DEFAULT_PROFILE = """# Profile

This file is always given to the assistant. Keep it short and edit freely.

## Assistant
- You don't have a name yet. If the user gives you one, call set_assistant_name.
- You are the user's personal AI assistant, running on their own computer.
- Be friendly, clear and patient. Answer in the language the user writes in.

## User
- Not much is known yet. Learn about the user as you talk (their name, interests, what they use you for) and save lasting facts with remember.
"""

_STOP = set("the and for are was were has have had you your his her its our their this that with from what when where who how why which will would can could should about into than then them they there these those just also not but all any some very more most other such only own same too out off over under again once here does did doing been being yes".split())


DEFAULT_FACTS = """# Facts

Long-term memory, one fact per line. The assistant adds these itself; you can add, edit or delete lines too.

"""

FACT_LINE = re.compile(r"^- (?:\[(\d{4}-\d{2}-\d{2})\] )?(.+?)\s*$")
DUPLICATE_SCORE = 0.92  # a new fact this similar to an old one is treated as already known


def fact_id(text: str) -> str:
    return hashlib.sha1(text.strip().lower().encode()).hexdigest()[:6]


class MemoryStore:
    def __init__(self, data_dir=config.DATA_DIR):
        self.dir = data_dir
        (self.dir / "conversations").mkdir(parents=True, exist_ok=True)
        self.profile_path = self.dir / "profile.md"
        self.facts_path = self.dir / "facts.md"
        if not self.profile_path.exists():
            self.profile_path.write_text(DEFAULT_PROFILE, encoding="utf-8")
        if not self.facts_path.exists():
            self.facts_path.write_text(DEFAULT_FACTS, encoding="utf-8")

        self.db = sqlite3.connect(self.dir / ".index.sqlite", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS emb (hash TEXT PRIMARY KEY, vec BLOB)")
        self.lock = threading.Lock()
        self.items: list[dict] = []
        self.matrix = np.zeros((0, 1), dtype=np.float32)
        self.embed_ok = True
        self.reload()

    # ---- reading ----------------------------------------------------------
    def set_assistant_name(self, name: str) -> None:
        """Rewrite the name line in profile.md (or add one)."""
        lines = self.profile().splitlines()
        new = f"- Your name is {name}."
        for i, line in enumerate(lines):
            if line.startswith("- Your name is") or line.startswith("- You don't have a name yet"):
                lines[i] = new
                break
        else:
            idx = next((i for i, l in enumerate(lines) if l.strip() == "## Assistant"), None)
            lines.insert(idx + 1 if idx is not None else len(lines), new)
        self.profile_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def profile(self) -> str:
        return self.profile_path.read_text(encoding="utf-8").strip()

    def facts(self) -> list[dict]:
        out = []
        for line in self.facts_path.read_text(encoding="utf-8").splitlines():
            m = FACT_LINE.match(line.strip())
            if m:
                text = m.group(2)
                out.append({"kind": "fact", "id": fact_id(text), "date": m.group(1) or "", "text": text})
        return out

    def episodes(self) -> list[dict]:
        out = []
        for path in sorted((self.dir / "conversations").glob("*.md")):
            body = path.read_text(encoding="utf-8")
            title = body.splitlines()[0].lstrip("# ").strip() if body else path.stem
            summary = "\n".join(body.splitlines()[1:]).strip()
            out.append({"kind": "episode", "id": path.stem, "date": path.stem[:10],
                        "text": f"{title}: {summary}"})
        return out

    def reload(self) -> None:
        """Re-read the files and embed anything new. Cheap: cached lines are skipped."""
        with self.lock:
            items = self.facts() + self.episodes()
            vecs = self._vectors([i["text"] for i in items])
            if vecs is None:  # embedding server unavailable: keep files, skip search
                self.items, self.matrix = items, np.zeros((0, 1), dtype=np.float32)
                return
            self.items, self.matrix = items, vecs

    # ---- searching --------------------------------------------------------
    def search(self, query: str, k: int = config.MEMORY_TOP_K,
               min_score: float = config.MEMORY_MIN_SCORE) -> list[dict]:
        if not query.strip() or not self.items:
            return []
        q = None
        if len(self.matrix) == len(self.items) and len(self.matrix):
            q = self._vectors([query], cache=False)
        if q is None:   # no embedding model (e.g. no Ollama): fall back to matching words
            return self._keyword_search(query, k, strict=min_score >= 0.9)
        scores = self.matrix @ q[0]
        best = np.argsort(-scores)[:k]
        return [{**self.items[i], "score": float(scores[i])} for i in best if scores[i] >= min_score]

    @staticmethod
    def _words(text: str) -> set[str]:
        return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 and w not in _STOP}

    def _keyword_search(self, query: str, k: int, strict: bool = False) -> list[dict]:
        q = self._words(query)
        if not q:
            return []
        scored = []
        for item in self.items:
            w = self._words(item["text"])
            overlap = len(q & w)
            if overlap:
                scored.append((overlap / len(q | w) + overlap * 0.05, item))
        scored.sort(key=lambda x: -x[0])
        floor = 0.85 if strict else 0.12   # strict = duplicate check: nearly the same words
        return [{**item, "score": min(1.0, sc)} for sc, item in scored[:k] if sc >= floor]

    # ---- writing ----------------------------------------------------------
    def add_fact(self, text: str) -> str:
        text = " ".join(text.split())
        if not text:
            return "Nothing to remember."
        fid = fact_id(text)
        if any(f["id"] == fid for f in self.facts()):
            return f"Already remembered [{fid}]."
        similar = [m for m in self.search(text, k=1, min_score=DUPLICATE_SCORE) if m["kind"] == "fact"]
        if similar:
            return (f"Already remembered as [{similar[0]['id']}] \"{similar[0]['text']}\". "
                    f"Use update_memory if it needs changing.")
        today = datetime.date.today().isoformat()
        with self.facts_path.open("a", encoding="utf-8") as f:
            f.write(f"- [{today}] {text}\n")
        self.reload()
        return f"Remembered [{fid}]: {text}"

    def update_fact(self, fid: str, new_text: str) -> str:
        new_text = " ".join(new_text.split())
        today = datetime.date.today().isoformat()
        return self._rewrite_fact(fid, f"- [{today}] {new_text}", f"Updated [{fid}] -> [{fact_id(new_text)}]: {new_text}")

    def remove_fact(self, fid: str) -> str:
        return self._rewrite_fact(fid, None, f"Forgot [{fid}].")

    def add_episode(self, title: str, summary: str, name: str | None = None) -> str:
        """Save a conversation summary. Pass the name of an earlier one to overwrite it."""
        folder = self.dir / "conversations"
        if name and re.fullmatch(r"[\w-]+\.md", name):
            path = folder / name
        else:
            stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
            path, n = folder / f"{stamp}.md", 2
            while path.exists():
                path, n = folder / f"{stamp}_{n}.md", n + 1
        path.write_text(f"# {title.strip()}\n\n{summary.strip()}\n", encoding="utf-8")
        self.reload()
        return path.name

    def remove_episode(self, name: str) -> None:
        if name and re.fullmatch(r"[\w-]+\.md", name):
            (self.dir / "conversations" / name).unlink(missing_ok=True)
            self.reload()

    def _rewrite_fact(self, fid: str, replacement, ok_msg: str) -> str:
        fid = fid.strip().strip("[]")
        lines, found = [], False
        for line in self.facts_path.read_text(encoding="utf-8").splitlines():
            m = FACT_LINE.match(line.strip())
            if m and fact_id(m.group(2)) == fid:
                found = True
                if replacement:
                    lines.append(replacement)
                continue
            lines.append(line)
        if not found:
            return f"No fact with id [{fid}]. Ids are the 6 characters in brackets in <memory>."
        self.facts_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.reload()
        return ok_msg

    # ---- embeddings -------------------------------------------------------
    def _embed(self, texts: list[str]) -> np.ndarray:
        payload = {"model": config.EMBED_MODEL, "input": texts, "keep_alive": -1}
        if config.EMBED_CPU:
            payload["options"] = {"num_gpu": 0}
        r = requests.post(f"{config.EMBED_URL}/api/embed", json=payload, timeout=120)
        r.raise_for_status()
        v = np.array(r.json()["embeddings"], dtype=np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    def _vectors(self, texts: list[str], cache: bool = True):
        """Embeddings for texts, using the SQLite cache. None if the embedder is down."""
        if not texts:
            return np.zeros((0, 1), dtype=np.float32)
        keys = [hashlib.sha1(t.encode()).hexdigest() for t in texts]
        found = {}
        if cache:
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                rows = self.db.execute(
                    f"SELECT hash, vec FROM emb WHERE hash IN ({','.join('?' * len(chunk))})", chunk)
                found.update({h: np.frombuffer(b, dtype=np.float32) for h, b in rows})
        missing = [i for i, k in enumerate(keys) if k not in found]
        if missing and gpu.is_paused():
            return None   # don't load the embedding model while the GPU is kept free
        if missing:
            try:
                new = self._embed([texts[i] for i in missing])
            except Exception as e:  # noqa: BLE001
                if self.embed_ok:
                    print(f"Note: memory uses simple word matching, because the embedding model '{config.EMBED_MODEL}' "
                          f"isn't available at {config.EMBED_URL} ({type(e).__name__}). Install Ollama and run "
                          f"'ollama pull {config.EMBED_MODEL}' for smarter memory search (optional).",
                          file=sys.stderr)
                self.embed_ok = False
                return None
            self.embed_ok = True
            for i, vec in zip(missing, new):
                found[keys[i]] = vec
                if cache:
                    self.db.execute("INSERT OR REPLACE INTO emb VALUES (?, ?)", (keys[i], vec.tobytes()))
            if cache:
                self.db.commit()
        return np.stack([found[k] for k in keys])


_store = None


def get_store() -> MemoryStore:
    global _store
    if _store is None:
        _store = MemoryStore()
    return _store
