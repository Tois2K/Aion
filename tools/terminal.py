"""Using the computer's terminal: run commands, start programs, write scripts.

What's allowed depends on Settings > Computer (settings "terminal_mode"):
  off   - none of these tools do anything (the default)
  ask   - every command and every program start needs the user's Allow in the chat
  free  - commands run without asking, except a short list of destructive ones,
          which still ask (deleting folders, sudo, formatting disks, shutting down...)

Writing files inside the assistant's own scripts folder needs no permission in
"ask" mode (nothing runs until a command does); writing anywhere else asks.
Commands never get the Claude API key in their environment.
"""
import os
import platform
import re
import shlex
import signal
import subprocess
import time
from pathlib import Path

import approvals
import config
import settings

from . import tool

WINDOWS = platform.system() == "Windows"
MAX_OUT = 8000
MODES = ("off", "ask", "free")

# Commands that still ask in "free" mode. Not a security boundary (nothing pattern-based
# is), but it stops the most common ways to lose data or the system by mistake.
RISKY = [
    (r"(^|[;&|\s(])sudo\b|(^|[;&|\s(])su\b|\bpkexec\b|\bdoas\b", "runs as administrator"),
    (r"\brm\b[^;&|]*\s-[a-zA-Z]*[rR]|\brm\b[^;&|]*--recursive", "deletes folders"),
    (r"\brm\b[^;&|]*(\s|^)(/|~|\$HOME|\*)(\s|$|/\*)", "deletes files broadly"),
    (r"\bmkfs|\bwipefs\b|\bfdisk\b|\bparted\b|\bdd\b[^;&|]*\bof=", "touches disks"),
    (r"\bshutdown\b|\breboot\b|\bpoweroff\b|\bhalt\b|systemctl\s+(poweroff|reboot|halt|suspend)", "shuts down or restarts"),
    (r"\b(chmod|chown)\b[^;&|]*\s-[a-zA-Z]*R", "changes permissions on whole folders"),
    (r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", "runs a script from the internet"),
    (r":\(\)\s*\{", "fork bomb"),
    (r"\b(apt|apt-get|dnf|yum|pacman|zypper|snap|flatpak)\b[^;&|]*\b(remove|purge|autoremove|erase|uninstall|-R)\b", "uninstalls software"),
    (r">\s*/dev/(sd|nvme|hd|mmcblk)", "writes to a disk"),
    (r"\bcrontab\s+-r\b|\bkillall\b|\bpkill\b|\bkill\s+-9\s+-1\b", "stops processes broadly"),
    (r"\bgit\b[^;&|]*\b(push\s+(-f|--force)|reset\s+--hard|clean\s+-[a-z]*f)", "rewrites or discards git work"),
    (r"Remove-Item[^;&|]*-Recurse|\brd\s+/s|\bformat\s+[a-z]:", "deletes folders"),
]


def mode() -> str:
    m = settings.get("terminal_mode", "off")
    return m if m in MODES else "off"


def workspace() -> Path:
    p = config.DATA_DIR / "workspace"
    p.mkdir(parents=True, exist_ok=True)
    return p


def home() -> Path:
    return Path.home()


def risk(command: str) -> str:
    for pattern, why in RISKY:
        if re.search(pattern, command, re.IGNORECASE):
            return why
    return ""


def _env() -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("AI_") and k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _shell(command: str) -> list[str]:
    if WINDOWS:
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
    return ["/bin/bash", "-lc", command] if Path("/bin/bash").exists() else ["/bin/sh", "-c", command]


def _cwd(working_dir: str) -> Path:
    if not working_dir:
        return home()
    p = Path(os.path.expanduser(working_dir))
    if not p.is_absolute():
        p = home() / p
    if not p.is_dir():
        raise ValueError(f"The folder {p} doesn't exist.")
    return p


def _scripts_in(command: str, cwd: Path) -> str:
    """Contents of script files a command runs, so the user sees what will actually happen."""
    try:
        parts = shlex.split(command, posix=not WINDOWS)
    except ValueError:
        parts = command.split()
    shown = []
    for part in parts:
        if not re.search(r"\.(py|sh|bash|ps1|js)$", part):
            continue
        for base in (cwd, workspace()):
            f = (base / os.path.expanduser(part)).resolve()
            if f.is_file() and f.stat().st_size < 200_000:
                body = f.read_text(encoding="utf-8", errors="replace")
                if len(body) > 6000:
                    body = body[:6000] + "\n… (cut)"
                shown.append(f"# {f}\n{body}")
                break
    return "\n\n".join(shown[:3])


def _permission(kind: str, title: str, detail: str, why: str, extra: str = "", risky: str = "") -> str:
    """'' when the action may go ahead, otherwise an error message for the model."""
    m = mode()
    if m == "off":
        return ("Error: the terminal is turned off. If this task needs it, tell the user they can allow it under "
                "Settings > Computer, and explain what you would do. Don't ask them to run commands themselves "
                "unless they want to.")
    if m == "free" and not risky:
        return ""
    if risky:
        why = f"{why} (Asking because this {risky}.)".strip()
    ok, reason = approvals.request(kind, title, detail, why, extra)
    if ok:
        return ""
    return f"Error: not done, {reason}. Don't try another way to do the same thing; ask the user what they'd like instead."


def _clip(text: str) -> str:
    text = text.replace("\r\n", "\n")
    if len(text) <= MAX_OUT:
        return text
    half = MAX_OUT // 2
    return text[:half] + f"\n… ({len(text) - MAX_OUT} characters cut) …\n" + text[-half:]


def _kill(proc: subprocess.Popen) -> None:
    try:
        if WINDOWS:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:  # noqa: BLE001 - already gone
        pass


@tool
def run_command(command: str, why: str, timeout_seconds: int = 60, working_dir: str = "") -> str:
    """Run a command in the computer's terminal and get its output. Use for things like listing files, running a Python script you wrote, checking disk space or installing a Python package for the user. Not for programs with windows (use start_program) or commands that wait for typing.

    Args:
        command: The shell command (bash on Linux, PowerShell on Windows).
        why: One plain sentence for the user saying what this does and why, e.g. "Lists the photos in your Pictures folder."
        timeout_seconds: Stop the command after this many seconds (max 600).
        working_dir: Folder to run in. Empty means the user's home folder.
    """
    command = command.strip()
    if not command:
        return "Error: the command is empty."
    try:
        cwd = _cwd(working_dir)
    except ValueError as e:
        return f"Error: {e}"
    timeout = max(1, min(int(timeout_seconds or 60), 600))
    denied = _permission("command", command, f"in {cwd}", why, _scripts_in(command, cwd), risk(command))
    if denied:
        return denied
    started = time.time()
    try:
        proc = subprocess.Popen(_shell(command), cwd=cwd, env=_env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=not WINDOWS,
                                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if WINDOWS else 0)
    except OSError as e:
        return f"Error: couldn't start the command: {e}"
    out: list[bytes] = []
    import threading
    reader = threading.Thread(target=lambda: out.append(proc.stdout.read()), daemon=True)
    reader.start()
    stopped = ""
    while proc.poll() is None:
        if approvals.cancelled():
            stopped = "Stopped because the user pressed Stop."
        elif time.time() - started > timeout:
            stopped = f"Error: stopped after {timeout} seconds (timeout). For long jobs, use a larger timeout_seconds or start_program."
        if stopped:
            _kill(proc)
            break
        time.sleep(0.1)
    proc.wait(timeout=10)
    reader.join(timeout=5)
    text = _clip(b"".join(out).decode("utf-8", errors="replace")).strip()
    code = proc.returncode
    head = f"Exit code {code}" + (" (failed)" if code else "") + f", {time.time() - started:.1f} s."
    if stopped:
        head = stopped
    if code and not stopped:
        head = "Error: " + head
    return f"{head}\n{text}" if text else f"{head}\n(no output)"


@tool
def start_program(command: str, why: str) -> str:
    """Start a program and leave it running, e.g. a program with a window ("firefox", "libreoffice --writer", "gnome-calculator"), opening a file or folder ("xdg-open ~/Pictures"), or a long-running script. Returns right away; the program's output goes to a log file.

    Args:
        command: The command that starts it.
        why: One plain sentence for the user, e.g. "Opens Firefox."
    """
    command = command.strip()
    if not command:
        return "Error: the command is empty."
    denied = _permission("program", command, "keeps running in the background", why, _scripts_in(command, home()), risk(command))
    if denied:
        return denied
    logs = workspace() / "logs"
    logs.mkdir(exist_ok=True)
    name = re.sub(r"[^\w.-]+", "_", command.split()[0].split("/")[-1])[:30] or "program"
    log = logs / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}.log"
    try:
        with open(log, "wb") as fh:
            proc = subprocess.Popen(_shell(command), cwd=home(), env=_env(), stdin=subprocess.DEVNULL,
                                    stdout=fh, stderr=subprocess.STDOUT, start_new_session=not WINDOWS,
                                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) if WINDOWS else 0)
    except OSError as e:
        return f"Error: couldn't start it: {e}"
    time.sleep(1.5)
    code = proc.poll()
    early = log.read_text(encoding="utf-8", errors="replace").strip()[-1500:]
    if code is not None and code != 0:
        return f"Error: it stopped right away (exit code {code}).\n{early}"
    status = "finished already" if code == 0 else f"is running (process {proc.pid})"
    return f"Started; it {status}. Output is logged to {log}." + (f"\nFirst output:\n{early}" if early else "")


@tool
def write_file(path: str, content: str, why: str) -> str:
    """Write a text file, e.g. a Python script for a task. Relative paths go in your own scripts folder; prefer that for scripts. Overwrites an existing file. Run scripts afterwards with run_command.

    Args:
        path: File path. "tidy_photos.py" lands in your scripts folder; "~/Documents/list.txt" goes to the user's Documents.
        content: The full text of the file.
        why: One plain sentence for the user saying what the file is for.
    """
    p = Path(os.path.expanduser(path.strip()))
    if not path.strip():
        return "Error: no path given."
    if not p.is_absolute():
        p = workspace() / p
    p = p.resolve()
    inside = workspace().resolve() in p.parents
    if mode() == "off":
        return _permission("file", str(p), "", why)
    if not inside:
        existed = "replaces the existing file" if p.exists() else "creates a new file"
        denied = _permission("file", f"Write {p}", existed, why, content[:6000], "")
        if denied:
            return denied
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    except OSError as e:
        return f"Error: couldn't write {p}: {e}"
    if p.suffix in (".sh", ".py") and not WINDOWS:
        p.chmod(p.stat().st_mode | 0o700)
    return f"Wrote {p} ({len(content)} characters)."


def describe() -> str:
    """The part of the system prompt about the terminal, matching the current mode."""
    m = mode()
    sysname = platform.system()
    distro = ""
    try:
        rel = Path("/etc/os-release").read_text()
        distro = re.search(r'^PRETTY_NAME="?([^"\n]+)', rel, re.M).group(1)
    except Exception:  # noqa: BLE001
        pass
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    where = f"This computer runs {distro or sysname}" + (f" with the {desktop} desktop" if desktop else "") + \
            f". The user's home folder is {home()}. Your scripts folder is {workspace()}."
    if m == "off":
        return ("## The computer\n" + where + "\nThe terminal is turned off, so you can't run commands, start programs "
                "or write files. If a request needs that, say so in one sentence and mention that it can be turned on "
                "under Settings > Computer.")
    ask = ("Every command and program start shows the user an Allow button and waits for their answer, so give each "
           "a clear `why`, and do the task in as few commands as is sensible."
           if m == "ask" else
           "Commands run without asking, except risky ones (deleting folders, admin rights, disks, shutting down), "
           "which show the user an Allow button. Since most things run immediately, be careful: look before you change "
           "anything, and never delete, overwrite or move the user's own files unless they asked for exactly that.")
    return f"""## The computer
{where}
You can use the terminal: run_command for commands with output, start_program for programs with windows or long jobs, write_file for scripts and text files. {ask}
- Use this to do what the user asks on their computer: open programs, find and organize files, check things, automate chores. When a task is repetitive or fiddly, write a small Python script with write_file (in your scripts folder), then run it with run_command, and tell the user what it did.
- sudo and anything that needs the admin password won't work. If something needs it, give the user the exact command to type in their own terminal.
- Commands can't wait for typed input; use flags like -y where appropriate, and don't start interactive programs with run_command.
- If a command fails, read the error, fix the cause, and try again a couple of times at most before explaining the problem.
- Report results in plain words. Don't paste long outputs; summarize them."""
