"""Runs one custom tool in its own Python process, so a broken or hanging tool
can't take the assistant down with it.

    python -I tools/runner.py schema <file.py> <function>
    python -I tools/runner.py run    <file.py> <function>      (arguments as JSON on stdin)

Prints one JSON object: {"ok": true, "result": ...} or {"ok": false, "error": "..."}.
"""
import importlib.util
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema  # noqa: E402

for s in (sys.stdout, sys.stderr):
    try:
        s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(f"custom_tool_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fn = getattr(module, name, None)
    if not callable(fn):
        raise ValueError(f"The file must define a function called {name}.")
    return fn


def main():
    mode, path, name = sys.argv[1], sys.argv[2], sys.argv[3]
    real_stdout = sys.stdout
    sys.stdout = sys.stderr   # print() inside the tool must not corrupt our JSON answer
    try:
        fn = load(path, name)
        if mode == "schema":
            out = {"ok": True, "result": schema.build(fn)}
        else:
            args = json.loads(sys.stdin.read() or "{}")
            result = fn(**args)
            if not isinstance(result, str):
                result = json.dumps(result, ensure_ascii=False, default=str)
            out = {"ok": True, "result": result}
    except Exception as e:  # noqa: BLE001
        tb = traceback.format_exc().strip().splitlines()
        out = {"ok": False, "error": f"{type(e).__name__}: {e}", "trace": "\n".join(tb[-6:])}
    real_stdout.write(json.dumps(out, ensure_ascii=False))
    real_stdout.flush()


if __name__ == "__main__":
    main()
