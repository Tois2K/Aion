"""Tools the assistant uses to extend itself: new tools, and its own name."""
import settings
from memory.store import get_store

from . import custom, tool


@tool
def create_tool(name: str, description: str, code: str) -> str:
    """Write a new tool (or replace one you wrote before) as Python code. It is saved for the user to review and must be approved by them before it can run. Load the writing-tools skill first.

    Args:
        name: lowercase_with_underscores, e.g. currency_rates. Must match the function name in the code.
        description: One sentence on what the tool does and when to use it.
        code: A complete Python file defining a top-level function with that name, type hints, a docstring with an Args: section, and returning a string.
    """
    from . import builtin_names
    return custom.create(name, description, code, builtin_names())


@tool
def read_tool(name: str) -> str:
    """Read the code of a tool you wrote earlier, e.g. to fix or improve it.

    Args:
        name: The tool's name.
    """
    return custom.read(name)


@tool
def set_assistant_name(name: str) -> str:
    """Change your own name, when the user gives you one. It's shown in the interface and remembered.

    Args:
        name: The new name, e.g. "Sixten".
    """
    name = " ".join(name.split())[:40]
    if not name:
        return "Error: the name is empty."
    settings.update(assistant_name=name)
    get_store().set_assistant_name(name)
    return f"Your name is now {name}. The interface shows it after your reply."
