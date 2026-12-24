"""Default settings. DON'T edit this file - it gets updated from GitHub.

Put your own values in config_local.py instead (created by setup.sh, ignored by git).
Priority: environment variable  >  config_local.py  >  default below.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

try:
    import config_local as _local
except ImportError:
    _local = None


def _get(name: str, default):
    value = os.environ.get(f"AI_{name}", getattr(_local, name, default))
    if isinstance(default, bool):
        return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes")
    return type(default)(value)


# ---- Chat model ------------------------------------------------------------
MODEL = _get("MODEL", "qwen3:14b")                 # exactly as `ollama list` shows it
BASE_URL = _get("BASE_URL", "http://localhost:11434/v1")  # any OpenAI-compatible server
API_KEY = _get("API_KEY", "ollama")                       # ignored by Ollama
MAX_STEPS = _get("MAX_STEPS", 20)                         # tool rounds per question (research needs a few)

# ---- Memory ----------------------------------------------------------------
DATA_DIR = Path(_get("DATA_DIR", str(Path(__file__).resolve().parent / "data")))  # Obsidian vault
EMBED_URL = _get("EMBED_URL", "http://localhost:11434")   # Ollama native API (not /v1)
EMBED_MODEL = _get("EMBED_MODEL", "bge-m3")               # multilingual: Swedish + English
EMBED_CPU = _get("EMBED_CPU", False)                      # True = keep embeddings off the GPU
MEMORY_TOP_K = _get("MEMORY_TOP_K", 5)                    # memories pulled in per message
MEMORY_MIN_SCORE = _get("MEMORY_MIN_SCORE", 0.45)         # 0-1, higher = stricter relevance
HISTORY_BUDGET = _get("HISTORY_BUDGET", 12000)            # tokens before old turns get summarized

# ---- Browser interface (python server.py) ----------------------------------
HOST = _get("HOST", "127.0.0.1")                          # "0.0.0.0" = reachable from your network
PORT = _get("PORT", 7860)
OPEN_BROWSER = _get("OPEN_BROWSER", True)                 # open a tab when the server starts

# ---- Vision ------------------------------------------------------------------
VISION = _get("VISION", "auto")                           # auto = ask Ollama if the model can see; "on" / "off"
VISION_MAX_PX = _get("VISION_MAX_PX", 1280)               # images are shrunk to this (longest side) before the assistant sees them
VISION_KEEP_TURNS = _get("VISION_KEEP_TURNS", 2)          # images older than this many messages are dropped from context

# ---- Web search --------------------------------------------------------------
SEARCH_REGION = _get("SEARCH_REGION", "se-sv")            # e.g. "se-sv" Sweden, "us-en" USA, "wt-wt" no region
SAFESEARCH = _get("SAFESEARCH", "moderate")                    # "off", "moderate" or "strict"

# ---- Browser (the assistant's own browser for navigating websites) --------------------
BROWSER_VISIBLE = _get("BROWSER_VISIBLE", False)          # True = show the window on your screen (e.g. to log in yourself)
BROWSER_IDLE_MIN = _get("BROWSER_IDLE_MIN", 10)           # close the browser after this many idle minutes to free memory

# ---- Context window ----------------------------------------------------------
CONTEXT_SIZE = _get("CONTEXT_SIZE", 32768)                # must match num_ctx in Ollama (or -c in llama-server)
RESPONSE_RESERVE = _get("RESPONSE_RESERVE", 6000)         # tokens kept free for the assistant's thinking and answer
BROWSER_CHANNEL = _get("BROWSER_CHANNEL", "chrome")       # "chrome" = your installed Google Chrome (falls back to Chromium)
BROWSER_INCOGNITO = _get("BROWSER_INCOGNITO", True)       # True = no cookies or logins kept between browser sessions

# ---- Brains: local model or Claude --------------------------------------------
BRAIN = _get("BRAIN", "claude")                           # starting brain (falls back to local without a key)
ANTHROPIC_API_KEY = _get("ANTHROPIC_API_KEY", "")         # or set the ANTHROPIC_API_KEY environment variable
CLAUDE_MODEL = _get("CLAUDE_MODEL", "claude-sonnet-5-5")  # or claude-haiku-5-5 (cheapest), claude-opus-5-5 (strongest)
CLAUDE_EFFORT = _get("CLAUDE_EFFORT", "medium")           # low / medium / high: how hard Claude thinks
CLAUDE_MAX_TOKENS = _get("CLAUDE_MAX_TOKENS", 16000)      # per reply, thinking included
CLAUDE_CONTEXT_BUDGET = _get("CLAUDE_CONTEXT_BUDGET", 100000)  # tokens the assistant sends per step before tidying (cost control)
CLAUDE_URL = _get("CLAUDE_URL", "https://api.anthropic.com")

# ---- The assistant -------------------------------------------------------------
ASSISTANT_NAME = _get("ASSISTANT_NAME", "Assistant")      # until the user gives it a name in the chat
CUSTOM_TOOL_TIMEOUT = _get("CUSTOM_TOOL_TIMEOUT", 120)    # seconds a self-written tool may run
