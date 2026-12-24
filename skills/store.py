"""Skills: instructions the assistant reads when a task calls for them.

Each skill is a folder in data/skills/ with a SKILL.md:

    ---
    name: flux-prompting
    description: How to write prompts for Flux image models. Use when generating images.
    author: ai
    ---
    (instructions in Markdown)

The folder can also hold extra files (e.g. a ComfyUI workflow.json).
Only the one-line descriptions go into the assistant's prompt; the full text is
loaded with the load_skill tool when needed, so skills cost almost nothing
until they're used.

Skills live in data/ (not in git) so updates never overwrite yours. Built-in
skills in skills/builtin/ are copied there once. Edits keep the old version
in <skill>/.history/, and deleted skills go to data/skills/.trash/.
"""
import datetime
import re
import shutil
from pathlib import Path

import config

BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)
MAX_CHARS = 40_000


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-")


def parse(text: str) -> tuple[dict, str]:
    meta, body = {}, text
    m = FRONT_RE.match(text)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip().lower()] = value.strip()
        body = text[m.end():]
    return meta, body.strip()


class SkillStore:
    def __init__(self, root: Path = config.DATA_DIR / "skills"):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._seed()

    def _seed(self) -> None:
        """Copy built-in skills once. A built-in you delete stays deleted."""
        marker = self.root / ".seeded"
        seeded = set(marker.read_text(encoding="utf-8").split()) if marker.exists() else set()
        for src in sorted(BUILTIN_DIR.iterdir()) if BUILTIN_DIR.exists() else []:
            if src.is_dir() and src.name not in seeded:
                if not (self.root / src.name).exists():
                    shutil.copytree(src, self.root / src.name)
                seeded.add(src.name)
        marker.write_text("\n".join(sorted(seeded)) + "\n", encoding="utf-8")

    def _dir(self, name: str) -> Path:
        name = (name or "").strip().lower()
        if not NAME_RE.match(name):
            raise ValueError(f"'{name}' isn't a valid skill name. Use lowercase letters, numbers "
                             "and dashes, 2-48 characters, e.g. 'flux-prompting'.")
        return self.root / name

    # ---- reading ------------------------------------------------------------
    def list(self) -> list[dict]:
        out = []
        for d in sorted(self.root.iterdir()):
            f = d / "SKILL.md"
            if d.is_dir() and not d.name.startswith(".") and f.exists():
                meta, _ = parse(f.read_text(encoding="utf-8"))
                out.append({"name": d.name, "description": meta.get("description", ""),
                            "author": meta.get("author", ""), "updated": _mtime(f)})
        return out

    def get(self, name: str) -> dict:
        d = self._dir(name)
        f = d / "SKILL.md"
        if not f.exists():
            raise FileNotFoundError(f"No skill called '{name}'.")
        meta, body = parse(f.read_text(encoding="utf-8"))
        files = sorted(p.name for p in d.iterdir() if p.is_file() and p.name != "SKILL.md"
                       and not p.name.startswith("."))
        return {"name": d.name, "description": meta.get("description", ""), "author": meta.get("author", ""),
                "updated": _mtime(f), "body": body, "files": files}

    def index(self) -> str:
        """The short list that goes in the assistant's system prompt."""
        return "\n".join(f"- {s['name']}: {s['description']}" for s in self.list())

    # ---- writing ------------------------------------------------------------
    def save(self, name: str, description: str, body: str, author: str) -> dict:
        d = self._dir(name)
        description = " ".join((description or "").split())
        body = (body or "").strip()
        if not description:
            raise ValueError("A skill needs a description: one line saying when to use it.")
        if len(description) > 300:
            raise ValueError("Keep the description under 300 characters; details go in the instructions.")
        if not body:
            raise ValueError("A skill needs instructions.")
        if len(body) > MAX_CHARS:
            raise ValueError(f"Instructions are too long ({len(body)} characters, max {MAX_CHARS}). "
                             "Keep only what's needed to do the task well.")
        f = d / "SKILL.md"
        existed = f.exists()
        if existed:  # keep the previous version
            hist = d / ".history"
            hist.mkdir(exist_ok=True)
            shutil.copy2(f, hist / f"{datetime.datetime.now():%Y-%m-%d_%H%M%S}.md")
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(f"---\nname: {d.name}\ndescription: {description}\nauthor: {author}\n---\n\n{body}\n",
                     encoding="utf-8")
        return {**self.get(d.name), "replaced": existed}

    def delete(self, name: str) -> None:
        d = self._dir(name)
        if not (d / "SKILL.md").exists():
            raise FileNotFoundError(f"No skill called '{name}'.")
        trash = self.root / ".trash"
        trash.mkdir(exist_ok=True)
        shutil.move(str(d), str(trash / f"{d.name}_{datetime.datetime.now():%Y-%m-%d_%H%M%S}"))


def _mtime(path: Path) -> str:
    return datetime.date.fromtimestamp(path.stat().st_mtime).isoformat()


_store = None


def get_skill_store() -> SkillStore:
    global _store
    if _store is None:
        _store = SkillStore()
    return _store
