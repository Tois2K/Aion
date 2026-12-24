"""Tools for redesigning the interface by chat (see ui_store.py)."""
import ui_store

from . import tool

CONTEXT = 2


@tool
def ui_search(text: str) -> str:
    """Find where something is in the interface's HTML/CSS/JS file. Returns matching lines with line numbers and a little context.

    Args:
        text: Text to look for, e.g. "--snow" or ".composer {" or "New chat". Case-insensitive.
    """
    lines = ui_store.text().splitlines()
    hits = [i for i, l in enumerate(lines) if text.lower() in l.lower()]
    if not hits:
        return f"'{text}' isn't in the interface file ({len(lines)} lines)."
    out, shown = [], set()
    for i in hits[:12]:
        for j in range(max(0, i - CONTEXT), min(len(lines), i + CONTEXT + 1)):
            if j not in shown:
                shown.add(j)
                out.append(f"{j + 1}: {lines[j][:220]}")
        out.append("---")
    more = f"\n({len(hits) - 12} more matches not shown; search for something more specific.)" if len(hits) > 12 else ""
    return "\n".join(out) + more


@tool
def ui_read(start_line: int, end_line: int) -> str:
    """Read lines of the interface file (at most 150 at a time), e.g. to copy exact text before ui_edit.

    Args:
        start_line: First line number (from ui_search).
        end_line: Last line number.
    """
    lines = ui_store.text().splitlines()
    start = max(1, int(start_line))
    end = min(len(lines), int(end_line), start + 149)
    return "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, end + 1)) + f"\n(file has {len(lines)} lines)"


@tool
def ui_edit(old_text: str, new_text: str, summary: str) -> str:
    """Change the interface: replaces old_text (copied exactly from the file, without line numbers, and unique) with new_text. The previous version is kept so it can be undone. The page reloads after your reply.

    Args:
        old_text: Exact current text to replace, including indentation. Must appear exactly once.
        new_text: The replacement text.
        summary: A few words describing the change, e.g. "larger chat text", shown in the version history.
    """
    ui_store.edit(old_text, new_text, summary)
    return (f"Saved ({summary}). The page will reload when you finish your reply. The user can undo it by "
            "asking you or under Settings > Look and layout.")


@tool
def ui_undo() -> str:
    """Undo the latest interface change."""
    note = ui_store.undo()
    return f"Undid the last change ({note}). The page will reload when you finish your reply."
