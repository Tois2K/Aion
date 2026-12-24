"""Builds the JSON schema the model sees from a Python function's signature and docstring.

Standalone on purpose (no project imports): the custom-tool runner uses it in a
separate, isolated Python process.
"""
import inspect
import re
import typing

TYPE_MAP = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


def param_docs(doc: str) -> dict[str, str]:
    """Pull 'name: description' lines out of an Args: section."""
    docs, in_args = {}, False
    for line in doc.splitlines():
        s = line.strip()
        if s.lower().startswith("args:"):
            in_args = True
            continue
        if in_args:
            m = re.match(r"(\w+)\s*(?:\(.*?\))?:\s*(.+)", s)
            if m:
                docs[m.group(1)] = m.group(2)
            elif s == "":
                break
    return docs


def build(fn) -> dict:
    sig = inspect.signature(fn)
    try:
        hints = typing.get_type_hints(fn)
    except Exception:  # noqa: BLE001 - odd annotations: treat everything as text
        hints = {}
    doc = inspect.getdoc(fn) or ""
    summary = doc.split("\n\n")[0].replace("\n", " ").strip() or fn.__name__.replace("_", " ")
    pdocs = param_docs(doc)
    props, required = {}, []
    for name, p in sig.parameters.items():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        props[name] = {"type": TYPE_MAP.get(hints.get(name, str), "string")}
        if name in pdocs:
            props[name]["description"] = pdocs[name]
        if p.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "function", "function": {
        "name": fn.__name__, "description": summary,
        "parameters": {"type": "object", "properties": props, "required": required}}}
