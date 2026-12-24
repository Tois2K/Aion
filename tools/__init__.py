"""Tool registry.

Built-in tools: decorate a function with @tool and it becomes available to the AI.
The JSON schema the model sees is built from the type hints and docstring.

Custom tools: written by the assistant itself (see tools/custom.py), approved by
the user, and run in a separate process.
"""
import json

from . import custom
from .schema import build

_REGISTRY: dict[str, dict] = {}


def tool(fn):
    """Register a function as a built-in tool the model can call."""
    _REGISTRY[fn.__name__] = {"fn": fn, "schema": build(fn)}
    return fn


def builtin_names() -> set[str]:
    return set(_REGISTRY)


def schemas() -> list[dict]:
    """Every tool the model may use: built-in ones, then approved custom ones."""
    return [t["schema"] for t in _REGISTRY.values()] + [
        s for s in custom.approved_schemas() if s["function"]["name"] not in _REGISTRY]


class ToolResult:
    """What a tool returns when it has pictures for the model to look at.

    images: list of (media path, caption), e.g. ("media/2026-11/ab12.jpg", "screenshot of a page")
    """

    def __init__(self, text: str, images=()):
        self.text = text
        self.images = list(images)


def call(name: str, arguments):
    """Run a tool by name. Returns text, or a ToolResult with images.
    Errors are returned as text so the model can recover."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else (arguments or {})
    except ValueError:
        return f"Error: the arguments for {name} weren't valid JSON."
    if name not in _REGISTRY:
        if custom.is_custom(name):
            return custom.call(name, args)
        status = custom.status(name)
        if status == "pending":
            return f"Error: {name} hasn't been approved yet. Ask the user to open Tools, read it and press Approve."
        if status == "disabled":
            return f"Error: the user turned {name} off. They can turn it on again under Tools."
        return f"Error: unknown tool '{name}'. Available: {', '.join(s['function']['name'] for s in schemas())}"
    try:
        result = _REGISTRY[name]["fn"](**args)
        if isinstance(result, (str, ToolResult)):
            return result
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001 - surface any failure to the model
        return f"Error running {name}: {type(e).__name__}: {e}"


# Import tool modules so their @tool functions register themselves.
from . import web, memory_tools, skill_tools, vision, browser, builder_tools, ui_tools, terminal, library_tools  # noqa: E402,F401
