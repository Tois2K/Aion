"""Tools for reading and writing skills."""
from skills.store import get_skill_store, slugify

from . import tool


@tool
def load_skill(name: str) -> str:
    """Read the full instructions of a skill. Do this before any task that matches a skill in your list.

    Args:
        name: The skill's name exactly as shown in your skills list.
    """
    s = get_skill_store().get(name)
    text = f"# Skill: {s['name']}\n\n{s['body']}"
    if s["files"]:
        text += "\n\nFiles in this skill's folder: " + ", ".join(s["files"])
    return text


@tool
def save_skill(name: str, description: str, instructions: str) -> str:
    """Save a new skill, or replace an existing one (the old version is kept as a backup). Load the writing-skills skill first.

    Args:
        name: Lowercase with dashes, e.g. "flux-prompting".
        description: One sentence on what the skill is and when to use it.
        instructions: The full instructions in Markdown.
    """
    s = get_skill_store().save(slugify(name), description, instructions, author="ai")
    verb = "Replaced" if s["replaced"] else "Saved"
    return f"{verb} skill '{s['name']}' ({len(s['body'])} characters). The user can read and edit it under Skills."
