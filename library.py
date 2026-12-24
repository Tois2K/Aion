"""The library: an offline information bank of articles (first aid, food, survival...).

Built-in articles ship in library/ (part of the program, updated with it).
The user's and the assistant's own articles, and edits of built-in ones, live in
data/library/. An article there with the same name as a built-in one replaces it.

Each article is a Markdown file with a small header:

    ---
    title: Stopping severe bleeding
    category: First aid
    tags: blood, wound, tourniquet
    sources: https://www.1177.se/..., https://...
    updated: 2026-12-24
    author: built-in | user | ai
    ---
    # Text…

Search is plain word matching (BM25) over the sections of each article, so it
works without internet and without any AI model.
"""
import datetime
import math
import re
import shutil
import threading
from pathlib import Path

import config

BUILTIN = config.ROOT / "library"
OWN = config.DATA_DIR / "library"
TRASH = OWN / ".trash"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
FIELDS = ("title", "category", "tags", "sources", "updated", "author")

_lock = threading.Lock()
_cache: dict = {"key": None, "articles": {}, "index": None}

STOP = set("""a an and are as at be but by for from has have how i if in into is it its of on or so that the their
then there these this to was were what when where which who why will with you your can do does not no yes
och att det som en ett är på för med av till den har inte om de var men så vi kan ska man när eller hur vad""".split())


def slugify(text: str) -> str:
    s = re.sub(r"[åä]", "a", text.lower())
    s = re.sub(r"ö", "o", s)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:80] or "article"


def _parse(text: str) -> tuple[dict, str]:
    meta = {}
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip()
        text = text[m.end():]
    return meta, text.strip()


def _dump(meta: dict, body: str) -> str:
    head = "\n".join(f"{k}: {meta[k]}" for k in FIELDS if meta.get(k))
    return f"---\n{head}\n---\n\n{body.strip()}\n"


def _files() -> dict[str, tuple[Path, str]]:
    found: dict[str, tuple[Path, str]] = {}
    if BUILTIN.is_dir():
        for f in BUILTIN.glob("*.md"):
            found[f.stem] = (f, "built-in")
    if OWN.is_dir():
        for f in OWN.glob("*.md"):
            found[f.stem] = (f, "own")
    return found


def _load_all() -> dict[str, dict]:
    files = _files()
    key = tuple(sorted((s, str(p), p.stat().st_mtime_ns) for s, (p, _) in files.items()))
    with _lock:
        if _cache["key"] == key:
            return _cache["articles"]
        articles = {}
        for slug, (path, where) in files.items():
            meta, body = _parse(path.read_text(encoding="utf-8", errors="replace"))
            title = meta.get("title") or slug.replace("-", " ").capitalize()
            articles[slug] = {
                "slug": slug, "title": title, "category": meta.get("category") or "Other",
                "tags": [t.strip() for t in (meta.get("tags") or "").split(",") if t.strip()],
                "sources": [s.strip() for s in re.split(r",\s*(?=https?://)|\n", meta.get("sources") or "") if s.strip()],
                "updated": meta.get("updated", ""), "author": meta.get("author") or ("built-in" if where == "built-in" else "user"),
                "edited": where == "own" and (BUILTIN / f"{slug}.md").exists(),
                "builtin": (BUILTIN / f"{slug}.md").exists(), "body": body,
            }
        _cache.update(key=key, articles=articles, index=_build_index(articles))
        return articles


# ---- search -----------------------------------------------------------------------
def _words(text: str) -> list[str]:
    words = re.findall(r"[a-zåäöéü0-9]+", text.lower())
    return [_stem(w) for w in words if len(w) > 1 and w not in STOP]


def _stem(w: str) -> str:
    """Very light English stemming, so "burns" finds "burn" and "bleeding" finds "bleed"."""
    for suf in ("ings", "ing", "ies", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def _sections(body: str) -> list[tuple[str, str]]:
    """Split an article at its ## headings: [(heading, text)]."""
    parts, heading, buf = [], "", []
    for line in body.splitlines():
        m = re.match(r"^#{1,3}\s+(.*)", line)
        if m and line.startswith("##"):
            if "".join(buf).strip():
                parts.append((heading, "\n".join(buf).strip()))
            heading, buf = m.group(1).strip(), []
        elif m and not parts and not "".join(buf).strip():
            continue   # the article's own # title
        else:
            buf.append(line)
    if "".join(buf).strip():
        parts.append((heading, "\n".join(buf).strip()))
    return parts


def _build_index(articles: dict) -> dict:
    docs = []
    for a in articles.values():
        meta_words = _words(f"{a['title']} {a['category']} {' '.join(a['tags'])}")
        for heading, text in _sections(a["body"]) or [("", a["body"])]:
            words = _words(f"{heading} {text}") + meta_words * 2 + _words(heading) * 2
            tf: dict[str, int] = {}
            for w in words:
                tf[w] = tf.get(w, 0) + 1
            docs.append({"slug": a["slug"], "heading": heading, "text": text, "tf": tf, "len": len(words)})
    df: dict[str, int] = {}
    for d in docs:
        for w in d["tf"]:
            df[w] = df.get(w, 0) + 1
    avg = sum(d["len"] for d in docs) / max(1, len(docs))
    return {"docs": docs, "df": df, "avg": avg}


def search(query: str, limit: int = 6) -> list[dict]:
    articles = _load_all()
    idx = _cache["index"]
    q = list(dict.fromkeys(_words(query)))
    if not q or not idx["docs"]:
        return []
    n, k1, b = len(idx["docs"]), 1.4, 0.6
    scored = []
    for d in idx["docs"]:
        s = 0.0
        for w in q:
            tf = d["tf"].get(w)
            if not tf:
                continue
            idf = math.log(1 + (n - idx["df"][w] + 0.5) / (idx["df"][w] + 0.5))
            s += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * d["len"] / idx["avg"]))
        if s > 0:
            scored.append((s, d))
    scored.sort(key=lambda x: -x[0])
    out, seen = [], {}
    for s, d in scored:
        if seen.get(d["slug"], 0) >= 2:     # at most two sections per article
            continue
        seen[d["slug"]] = seen.get(d["slug"], 0) + 1
        a = articles[d["slug"]]
        out.append({"slug": d["slug"], "title": a["title"], "category": a["category"],
                    "section": d["heading"], "text": d["text"], "score": round(s, 2)})
        if len(out) >= limit:
            break
    return out


# ---- reading and writing ------------------------------------------------------
def all_articles() -> list[dict]:
    return sorted((dict(a, body=None, words=len(a["body"].split())) for a in _load_all().values()),
                  key=lambda a: (a["category"] == "About", a["category"], a["title"]))


def get(slug: str) -> dict | None:
    return _load_all().get(slug)


def categories() -> list[str]:
    return sorted({a["category"] for a in _load_all().values()}, key=lambda c: (c == "About", c))


def save(slug: str, title: str, category: str, body: str, tags: str = "", sources: str = "", author: str = "user") -> dict:
    slug = slug.strip().lower()
    if not SLUG_RE.match(slug):
        raise ValueError("The article name may only use lowercase letters, digits and dashes.")
    if not title.strip() or not body.strip():
        raise ValueError("An article needs a title and some text.")
    OWN.mkdir(parents=True, exist_ok=True)
    path = OWN / f"{slug}.md"
    if path.exists():
        hist = OWN / ".history"
        hist.mkdir(exist_ok=True)
        shutil.copy2(path, hist / f"{slug}-{datetime.datetime.now():%Y%m%d-%H%M%S}.md")
    meta = {"title": " ".join(title.split()), "category": " ".join(category.split()) or "Other",
            "tags": tags.strip(), "sources": sources.strip(), "updated": datetime.date.today().isoformat(), "author": author}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(_dump(meta, body), encoding="utf-8")
    tmp.replace(path)
    return get(slug)


def delete(slug: str) -> str:
    """Delete an own article, or undo the edits of a built-in one. Returns what happened."""
    path = OWN / f"{slug}.md"
    if not path.exists():
        if (BUILTIN / f"{slug}.md").exists():
            raise ValueError("Built-in articles can't be deleted, only edited.")
        raise FileNotFoundError("No such article.")
    TRASH.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), TRASH / f"{slug}-{datetime.datetime.now():%Y%m%d-%H%M%S}.md")
    return "reset" if (BUILTIN / f"{slug}.md").exists() else "deleted"


def cite(a: dict) -> str:
    return f"[{a['title']}](#lib/{a['slug']})"


def overview() -> str:
    arts = _load_all()
    cats: dict[str, int] = {}
    for a in arts.values():
        cats[a["category"]] = cats.get(a["category"], 0) + 1
    return ", ".join(f"{c} ({n})" for c, n in sorted(cats.items())), len(arts)
