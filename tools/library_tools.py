"""Tools for the offline library (see library.py)."""
import library

from . import tool


@tool
def library_search(query: str, limit: int = 5) -> str:
    """Search the offline library (first aid, health, water, food and crisis recipes, power outages, survival, and anything the user has added). Works without internet. Search it before answering questions in these areas. Use English keywords, even if the user writes in another language.

    Args:
        query: A few keywords, e.g. "burn cool water" or "bread without oven".
        limit: How many matching sections to return (max 10).
    """
    hits = library.search(query, max(1, min(int(limit or 5), 10)))
    if not hits:
        return ("Nothing in the library matches. Try other keywords or library_list. "
                "If you answer from your own knowledge or the web instead, don't cite the library.")
    out = []
    for h in hits:
        text = h["text"] if len(h["text"]) < 1400 else h["text"][:1400] + " …"
        where = f" > {h['section']}" if h["section"] else ""
        out.append(f"### {h['title']}{where}\nCite as: [{h['title']}](#lib/{h['slug']})\n{text}")
    return ("Matching library sections. When you use any of this, cite the article inline with its "
            "'Cite as' link, right after the sentence that uses it. Use library_read for the whole article.\n\n"
            + "\n\n".join(out))


@tool
def library_read(name: str) -> str:
    """Read a whole library article.

    Args:
        name: The article's name, the part after #lib/ in its link (e.g. "severe-bleeding").
    """
    a = library.get(name.strip().removeprefix("#lib/").strip("/"))
    if not a:
        return f"Error: no article called '{name}'. Use library_search or library_list."
    body = a["body"] if len(a["body"]) < 14000 else a["body"][:14000] + "\n… (cut)"
    src = ("\nSources: " + ", ".join(a["sources"])) if a["sources"] else ""
    return f"Cite as: {library.cite(a)}\nCategory: {a['category']}. Updated {a['updated'] or 'unknown'}.{src}\n\n{body}"


@tool
def library_list(category: str = "") -> str:
    """List the library's articles, optionally only one category.

    Args:
        category: e.g. "First aid". Empty lists everything.
    """
    arts = [a for a in library.all_articles() if not category or a["category"].lower() == category.lower()]
    if not arts:
        return f"No articles{' in ' + category if category else ''}. Categories: {', '.join(library.categories())}"
    lines, current = [], None
    for a in arts:
        if a["category"] != current:
            current = a["category"]
            lines.append(f"\n{current}:")
        lines.append(f"- {a['title']} (#lib/{a['slug']})")
    return "\n".join(lines).strip()


@tool
def library_save(title: str, category: str, content: str, sources: str = "", tags: str = "", name: str = "") -> str:
    """Add an article to the library, or replace one (to update an article, library_read it first and save the full new text under the same name). Only when the user asks to add or change library content. The user can read and edit everything in the Library panel.

    Args:
        title: Short, clear title, e.g. "Making yogurt without electricity".
        category: An existing category if one fits (see library_list), e.g. "First aid", "Food and water", "Recipes", "Survival", "At home in a crisis".
        content: The article in Markdown. Start with a one-paragraph summary, then ## sections with short steps. Practical and specific; no filler.
        sources: Comma-separated URLs the information comes from, if any. Include them when you used the web.
        tags: Comma-separated extra search words, including other languages, e.g. "bread, bröd, baking".
        name: To replace an existing article, its name (the part after #lib/). Empty for a new article.
    """
    slug = name.strip().removeprefix("#lib/").strip("/") or library.slugify(title)
    if not name.strip() and library.get(slug):
        slug = f"{slug}-2"
    try:
        a = library.save(slug, title, category, content, tags=tags, sources=sources, author="ai")
    except ValueError as e:
        return f"Error: {e}"
    return (f"Saved {library.cite(a)} in {a['category']}. Tell the user in a sentence, with that link; "
            "they can read and edit it under Library.")
