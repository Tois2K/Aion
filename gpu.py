"""Freeing the graphics card (VRAM) on demand, e.g. before gaming.

"Free VRAM" unloads every model Ollama has in memory (Qwen, bge-m3, anything
else) and pauses the assistant, so nothing loads them back until "Resume". While
paused, chat is refused, memory search is skipped, and background summaries
wait. Resume preloads Qwen so the first answer afterwards is quick.

Works with Ollama. Other servers (llama.cpp's llama-server, cloud APIs) have no
standard way to unload, so the button is hidden for them.
"""
import threading
import time

import requests

import config
import settings

_paused = threading.Event()


def native_url() -> str:
    """Ollama's own API (not the OpenAI-compatible /v1 part)."""
    return settings.local_url().rstrip("/").removesuffix("/v1")


def is_paused() -> bool:
    return _paused.is_set()


def wait_until_resumed(poll: float = 10.0) -> None:
    """Block a background job (e.g. a chat summary) while the GPU is paused."""
    while _paused.is_set():
        time.sleep(poll)


def status() -> dict:
    """What's loaded right now. supported=False if the server isn't Ollama."""
    try:
        r = requests.get(f"{native_url()}/api/ps", timeout=3)
        r.raise_for_status()
        models = [{"name": m["name"], "vram_gb": round(m.get("size_vram", 0) / 1e9, 1)}
                  for m in r.json().get("models", [])]
        return {"supported": True, "paused": is_paused(), "models": models,
                "vram_gb": round(sum(m["vram_gb"] for m in models), 1)}
    except Exception:  # noqa: BLE001 - not Ollama, or not running
        return {"supported": False, "paused": is_paused(), "models": [], "vram_gb": 0}


def free() -> dict:
    """Unload everything from VRAM and pause the assistant. Returns how much was freed."""
    _paused.set()
    before = status()
    if not before["supported"]:
        return {**before, "freed_gb": 0}
    for m in before["models"]:
        try:
            requests.post(f"{native_url()}/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=30)
        except Exception:  # noqa: BLE001 - try the rest anyway
            pass
    for _ in range(20):   # Ollama unloads asynchronously; wait until it's really gone
        now = status()
        if not now["models"]:
            break
        time.sleep(0.5)
    return {**now, "freed_gb": round(before["vram_gb"] - now["vram_gb"], 1)}


def resume() -> dict:
    """Unpause and load Qwen again in the background, so the next answer is fast."""
    _paused.clear()

    def warm_up():
        try:
            requests.post(f"{native_url()}/api/generate", json={"model": settings.local_model(), "keep_alive": -1}, timeout=300)
        except Exception:  # noqa: BLE001 - it'll load on the next message instead
            pass
        try:
            from memory.store import get_store
            get_store().reload()   # memory search picks up again (loads bge-m3)
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=warm_up, daemon=True, name="gpu-warm-up").start()
    return status()
