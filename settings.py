"""Settings changed from the interface (Settings panel), saved in data/settings.json.

These win over config.py / config_local.py, so nobody has to edit Python files.
The API key is stored here in plain text on this computer only; it's never shown
back in full by the interface and never committed (data/ is git-ignored).
"""
import json
import os
import threading

import config

PATH = config.DATA_DIR / "settings.json"
_lock = threading.Lock()


def load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def get(key: str, default=None):
    v = load().get(key)
    return default if v in (None, "") else v


def update(**values) -> dict:
    with _lock:
        s = load()
        for k, v in values.items():
            if v is None:
                s.pop(k, None)
            else:
                s[k] = v
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(PATH)
        return s


def assistant_name() -> str:
    return get("assistant_name", config.ASSISTANT_NAME)


def claude_key() -> str:
    return (get("anthropic_api_key") or config.ANTHROPIC_API_KEY or os.environ.get("ANTHROPIC_API_KEY", "")).strip()


def claude_model() -> str:
    return get("claude_model", config.CLAUDE_MODEL)


def local_model() -> str:
    return get("local_model", config.MODEL)


def local_url() -> str:
    return get("local_url", config.BASE_URL)
