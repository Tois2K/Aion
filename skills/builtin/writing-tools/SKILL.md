---
name: writing-tools
description: How to write a new tool for yourself with create_tool, safely and so the user can understand and approve it. Use whenever you're about to create or change a tool.
author: ai
---

# Writing a tool

A tool is a small Python function you can call later, like your built-in web_search. It runs on the user's own computer, so the user must read and approve it before it can run. Write it so a non-programmer can judge it.

## Before writing

- Check that no existing tool already does it (web_search, fetch_page, the browser tools and so on). Only write a tool for something you'll need repeatedly or can't do otherwise.
- Tell the user in plain words what you want to build, what it will touch (the internet? which site? files? which folder?), and ask before writing it if it does anything beyond reading public information.

## The code

- One file, one top-level function with **the same name as the tool**, e.g. `def currency_rates(...)`.
- Parameters with simple type hints only: `str`, `int`, `float`, `bool`. Give optional ones defaults.
- A docstring: first line says what it does and when to use it, then an `Args:` section with one line per parameter.
- **Return a string** (or something that turns into JSON): a short, readable result. Cut long output to the essentials (a few thousand characters at most).
- Allowed libraries: the Python standard library, plus `requests`, `numpy` and `PIL` (Pillow), which are installed. Nothing else; you can't install packages.
- Use timeouts on network calls (`requests.get(url, timeout=20)`). The whole tool is stopped after two minutes.
- Raise an exception with a clear message when something goes wrong; you'll see it as the result.
- Work only inside the folder the tool runs in (the current working directory) if it needs files. Never delete files outside it, never read personal folders, never send data anywhere the user didn't ask for, never run shell commands.
- No API keys or passwords in the code. If a service needs a key, tell the user and stop.

Example:

```python
import requests


def currency_rates(base: str = "EUR") -> str:
    """Today's exchange rates from the European Central Bank. Use for currency conversions.

    Args:
        base: Currency to compare against, e.g. "SEK" or "EUR".
    """
    r = requests.get("https://api.frankfurter.app/latest", params={"from": base.upper()}, timeout=20)
    r.raise_for_status()
    data = r.json()
    rates = ", ".join(f"{k} {v}" for k, v in sorted(data["rates"].items()))
    return f"1 {data['base']} on {data['date']}: {rates}"
```

## After create_tool

- If it reports an error, fix the code and call create_tool again with the same name.
- When it's saved, tell the user: what the tool does in one or two sentences, what it connects to, and that they can open **Tools**, read the code, and press **Approve**. Don't call the tool until they say it's approved.
- To improve a tool later, read it with read_tool and save the new version with create_tool; it then needs approval again.
