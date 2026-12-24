"""Tools that let the model manage its own long-term memory."""
from memory.store import get_store

from . import tool


@tool
def remember(fact: str) -> str:
    """Save a lasting fact about the user, their home or their preferences to long-term memory.

    Args:
        fact: One self-contained sentence, e.g. "The user's bedroom lamp is called Nattlampan".
    """
    return get_store().add_fact(fact)


@tool
def update_memory(memory_id: str, new_fact: str) -> str:
    """Replace a remembered fact that is wrong or outdated.

    Args:
        memory_id: The 6-character id shown in brackets in the <memory> block.
        new_fact: The corrected fact as one self-contained sentence.
    """
    return get_store().update_fact(memory_id, new_fact)


@tool
def forget(memory_id: str) -> str:
    """Delete a remembered fact that no longer applies.

    Args:
        memory_id: The 6-character id shown in brackets in the <memory> block.
    """
    return get_store().remove_fact(memory_id)
