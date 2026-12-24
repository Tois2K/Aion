"""Web tools: search the web and read pages."""
import requests
import trafilatura
from ddgs import DDGS

import config

from . import tool

MAX_PAGE_CHARS = 8000  # keeps one page from eating the whole context window
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) HomeAI/0.1"}


@tool
def web_search(query: str, max_results: int = 5) -> str:
    """Search the web and return titles, URLs and short snippets. Use fetch_page to read a result in full.

    Args:
        query: The search query. Be specific and include the year for recent events.
        max_results: How many results to return (1-10).
    """
    max_results = max(1, min(int(max_results), 10))
    results = DDGS().text(query, max_results=max_results, region=config.SEARCH_REGION,
                          safesearch=config.SAFESEARCH)
    if not results:
        return "No results found."
    lines = []
    for i, r in enumerate(results, 1):
        lines.append(f"[{i}] {r.get('title', '')}\nURL: {r.get('href', '')}\n{r.get('body', '')}")
    return "\n\n".join(lines)


@tool
def fetch_page(url: str) -> str:
    """Download a web page and return its main text content (ads and menus stripped).

    Args:
        url: The full URL of the page to read, usually taken from web_search results.
    """
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    text = trafilatura.extract(resp.text, include_links=False, include_tables=True, favor_recall=True)
    if not text:
        return "Could not extract readable text from this page."
    if len(text) > MAX_PAGE_CHARS:
        text = text[:MAX_PAGE_CHARS] + f"\n\n[...truncated, page had {len(text)} characters]"
    return text
