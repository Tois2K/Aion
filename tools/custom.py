"""Tools the assistant writes itself.

The assistant writes a Python function with create_tool. It's saved in
data/tools/<name>.py as *pending*: it can't run until the user has read the
code and pressed Approve in the Tools panel, because it runs on their computer
with their permissions. Changing an approved tool makes it pending again.

Approved tools run in a separate Python process (tools/runner.py) with a time
limit, so a broken or hanging tool can't crash or freeze the assistant.
"""
import ast
import datetime
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import config

DIR = config.DATA_DIR / "tools"
MANIFEST = DIR / "tools.json"
RUNNER = Path(__file__).resolve().parent / "runner.py"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
_lock = threading.Lock()


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _load() -> dict:
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(m: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")


def _run(mode: str, name: str, args: dict | None = None, timeout: int | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("AI_")}   # no settings or keys leak in
    env.pop("ANTHROPIC_API_KEY", None)
    env["PYTHONUTF8"] = "1"
    try:
        p = subprocess.run([sys.executable, "-I", str(RUNNER), mode, str(DIR / f"{name}.py"), name],
                           input=json.dumps(args or {}), capture_output=True, text=True, encoding="utf-8",
                           timeout=timeout or config.CUSTOM_TOOL_TIMEOUT, cwd=str(DIR), env=env)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"The tool took longer than {timeout or config.CUSTOM_TOOL_TIMEOUT} seconds and was stopped."}
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": (p.stderr or "The tool crashed without output.").strip()[-800:]}


# ---- used by the registry ----------------------------------------------------
def approved_schemas() -> list[dict]:
    return [t["schema"] for t in _load().values() if t.get("status") == "approved" and t.get("schema")]


def status(name: str) -> str | None:
    t = _load().get(name)
    return t.get("status") if t else None


def is_custom(name: str) -> bool:
    t = _load().get(name)
    return bool(t and t.get("status") == "approved")


def call(name: str, args: dict) -> str:
    r = _run("run", name, args)
    if r["ok"]:
        return r["result"] or "(the tool returned nothing)"
    return f"Error running {name}: {r['error']}" + (f"\n{r['trace']}" if r.get("trace") else "")


# ---- used by the interface ---------------------------------------------------
def list_all() -> list[dict]:
    out = []
    for name, t in sorted(_load().items()):
        try:
            code = (DIR / f"{name}.py").read_text(encoding="utf-8")
        except OSError:
            code = ""
        out.append({"name": name, "description": t.get("description", ""), "status": t.get("status", "pending"),
                    "updated": t.get("updated", ""), "code": code})
    return out


def approve(name: str) -> dict:
    with _lock:
        m = _load()
        if name not in m:
            raise FileNotFoundError(f"No tool called {name}.")
        r = _run("schema", name, timeout=30)
        if not r["ok"]:
            raise ValueError(f"The tool's code doesn't load: {r['error']}")
        schema = r["result"]
        schema["function"]["description"] = m[name].get("description") or schema["function"]["description"]
        m[name].update(status="approved", schema=schema, updated=_now())
        _save(m)
        return m[name]


def disable(name: str) -> None:
    with _lock:
        m = _load()
        if name in m:
            m[name]["status"] = "disabled"
            _save(m)


def delete(name: str) -> None:
    with _lock:
        m = _load()
        m.pop(name, None)
        _save(m)
        trash = DIR / ".trash"
        trash.mkdir(parents=True, exist_ok=True)
        f = DIR / f"{name}.py"
        if f.exists():
            f.replace(trash / f"{name}_{datetime.datetime.now():%Y%m%d_%H%M%S}.py")


# ---- the assistant's own tools for this ----------------------------------------
def create(name: str, description: str, code: str, builtin_names: set[str]) -> str:
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        return "Error: the name must be lowercase letters, digits and underscores, 3-40 characters, e.g. currency_rates."
    if name in builtin_names:
        return f"Error: {name} is a built-in tool. Pick another name."
    description = " ".join((description or "").split())
    if not description:
        return "Error: add a one-sentence description of what the tool does and when to use it."
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"Error: the code has a syntax error on line {e.lineno}: {e.msg}"
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    if not fns:
        return f"Error: the code must define a top-level function called {name}."
    if not ast.get_docstring(fns[0]):
        return "Error: give the function a docstring with an Args: section describing each parameter."
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        f = DIR / f"{name}.py"
        if f.exists():
            hist = DIR / ".history"
            hist.mkdir(exist_ok=True)
            f.replace(hist / f"{name}_{datetime.datetime.now():%Y%m%d_%H%M%S}.py")
        f.write_text(code.rstrip() + "\n", encoding="utf-8")
        m = _load()
        existed = name in m
        m[name] = {"description": description, "status": "pending", "updated": _now(), "schema": None}
        _save(m)
    r = _run("schema", name, timeout=30)
    if not r["ok"]:
        return (f"Saved {name}, but it doesn't load yet: {r['error']}. Fix it with create_tool before asking "
                "the user to approve it.")
    return (f"{'Updated' if existed else 'Saved'} the tool {name}. It is waiting for the user's approval: "
            "tell them to open Tools, read the code and press Approve. You can use it once it's approved.")


def read(name: str) -> str:
    f = DIR / f"{(name or '').strip().lower()}.py"
    if not f.exists():
        return f"No custom tool called {name}."
    t = _load().get(name, {})
    return f"# {name} (status: {t.get('status', 'unknown')})\n# {t.get('description', '')}\n\n" + f.read_text(encoding="utf-8")
