"""PermissionRequest hook: an agent must explain a command before its permission prompt is shown.

Denies an unexplained call up to 2 times, then lets the prompt through with a notice; it never
answers `allow`, and any error means no output. With an argument (`status`, `on`, `subagents`,
`off`) it shows or sets the mode instead. Behaviour and stored data: docs/hook-schema.md, section 5.
The data-dir rule is copied from agent_stack_common, not imported, so the `guard` part installs one
file.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

EVENT = "PermissionRequest"
TOOLS = frozenset({"Bash", "PowerShell", "Monitor"})
ENV_DATA = "AGENT_STACK_DATA"
ALLOW_FILE = "data-dir.txt"
ALLOW_MAX_BYTES = 64_000
ENV_SWITCH = "AGENT_STACK_EXPLAIN"
MODE_FILE = "explain-mode.txt"
MODES = {"on": "main session and subagents", "subagents": "subagents only", "off": "nobody"}
MAX_STDIN = 1_000_000
MIN_SIDE = 10
MAX_DENIALS = 2
PRUNE_AGE_S = 7 * 24 * 3600
PRUNE_SCAN = 1000
_AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_SESSION_ID = re.compile(r"[0-9A-Za-z-]{8,64}")
_AGENT_TYPE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_REPARSE = 0x400

DENY_MESSAGE = (
    "Explain this command before it is shown to the user. Put the explanation in this tool call's "
    "`description` field as `what it does | why the task needs it`, with at least 10 characters on "
    "each side of `|`, in the user's language, and say whether the command changes anything. "
    "Example: `lists the files in the build folder, changes nothing | needed to find which config "
    "the build uses`. Then retry the same call."
)


def _path_key(path) -> str:
    return os.path.normcase(os.path.realpath(path)).rstrip("\\/").casefold()


def _allowed(path: Path, default: Path) -> bool:
    """`<default>/data-dir.txt` lists `path` (same rules as agent_stack_common.override_allowed)."""
    allow = default / ALLOW_FILE
    try:
        if _is_link(allow):
            return False
        with open(allow, "rb") as fh:
            raw = fh.read(ALLOW_MAX_BYTES).decode("utf-8-sig", errors="replace")
        want = _path_key(path)
        for line in raw.splitlines():
            line = line.strip()
            if len(line) > 1 and line[0] == line[-1] == '"':
                line = line[1:-1].strip()
            if not line or line.startswith("#") or not Path(line).is_absolute():
                continue
            if _path_key(line) == want:
                return True
    except (OSError, ValueError):
        return False
    return False


def default_dir() -> Path:
    return Path.home() / ".claude" / "agent-stack"


def data_dir() -> Path:
    default = default_dir()
    override = os.environ.get(ENV_DATA)
    if not override:
        return default
    path = Path(override).expanduser()
    if not path.is_absolute():
        return default
    try:
        child = os.path.normcase(os.path.realpath(path)).rstrip("\\/")
        cwd = os.path.normcase(os.path.realpath(os.getcwd())).rstrip("\\/")
    except (OSError, ValueError):
        return default
    if child == cwd or child.startswith(cwd + os.sep):
        return default
    return path if _allowed(path, default) else default


def explained(description) -> bool:
    """True if some `|` has at least MIN_SIDE characters on each side, ignoring outer whitespace.
    Only the first `|` with a long enough left side needs checking, which keeps this linear."""
    if not isinstance(description, str):
        return False
    start = len(description) - len(description.lstrip())
    q = start + MIN_SIDE - 1  # the left side is long enough once it reaches this index
    if q >= len(description):
        return False
    tail = description[q:]
    r = q + len(tail) - len(tail.lstrip())  # first non-blank character at or after q
    pipe = description.find("|", r + 1)
    return pipe != -1 and len(description[pipe + 1:].strip()) >= MIN_SIDE


def _is_link(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return os.path.islink(path) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def counter_path(key: str) -> Path:
    name = hashlib.sha256(key.encode("ascii")).hexdigest()[:32]
    return data_dir() / "state" / "explain" / f"{name}.count"


def _check_links(path: Path, root: Path) -> None:
    for p in (path, *path.parents):
        if _is_link(p):
            raise OSError("link in state path")
        if p == root:
            break


def read_count(path: Path) -> int:
    _check_links(path, data_dir())
    try:
        raw = path.read_bytes()[:16]
    except FileNotFoundError:
        return 0
    try:
        return max(0, int(raw.decode("ascii").strip()))
    except ValueError:
        return 0


def _prune(folder: Path, keep: Path) -> None:
    cutoff = time.time() - PRUNE_AGE_S
    try:
        with os.scandir(folder) as it:
            for n, entry in enumerate(it):
                if n >= PRUNE_SCAN:
                    break
                if entry.name == keep.name or not entry.name.endswith((".count", ".tmp")):
                    continue
                try:
                    if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < cutoff:
                        os.unlink(entry.path)
                except OSError:
                    pass
    except OSError:
        pass


def _write(path: Path, text: str, root: Path) -> None:
    _check_links(path, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_links(path, root)
    fd, tmp = tempfile.mkstemp(prefix=".explain-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("ascii"))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_count(path: Path, count: int) -> None:
    _write(path, str(count), data_dir())
    _prune(path.parent, path)


def stored_mode() -> str:
    """Always in the default folder, where github_guard asks before changes to it. Anything unreadable
    counts as `on`: otherwise a folder with this name would switch the check off."""
    path = default_dir() / MODE_FILE
    try:
        _check_links(path, default_dir())
        with open(path, "rb") as fh:
            mode = fh.read(64).decode("utf-8-sig", errors="replace").strip().lower()
    except OSError:
        return "on"
    return mode if mode in MODES else "on"


def env_mode() -> str | None:
    value = os.environ.get(ENV_SWITCH, "").strip().lower()
    return value if value in ("subagents", "off") else None


def decide(payload) -> dict | None:
    """Output object for the hook, or None for no output. Never returns an allow decision."""
    mode = env_mode() or stored_mode()
    if mode == "off":
        return None
    if not isinstance(payload, dict) or payload.get("hook_event_name") != EVENT:
        return None
    agent_id = payload.get("agent_id")
    main_session = agent_id is None
    if main_session:
        session_id = payload.get("session_id")
        if mode != "on" or not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id):
            return None
        key = "session:" + session_id  # an agent_id cannot contain a colon
    elif isinstance(agent_id, str) and _AGENT_ID.fullmatch(agent_id):
        key = agent_id
    else:
        return None
    if payload.get("tool_name") not in TOOLS:
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    path = counter_path(key)
    if explained(tool_input.get("description")):
        if main_session:  # it lives long: two early refusals must not disable the check for good
            _check_links(path, data_dir())
            path.unlink(missing_ok=True)
        return None
    count = read_count(path)
    if count >= MAX_DENIALS:
        agent_type = payload.get("agent_type")
        name = agent_type if isinstance(agent_type, str) and _AGENT_TYPE.fullmatch(agent_type) else "unknown"
        who = "the main session" if main_session else f"subagent '{name}'"
        return {"systemMessage": f"explain_guard: {who} did not explain this command after "
                                 f"{MAX_DENIALS} requests; check the command before approving it."}
    write_count(path, count + 1)
    return {"hookSpecificOutput": {"hookEventName": EVENT,
                                   "decision": {"behavior": "deny", "message": DENY_MESSAGE}}}


def switch(args: list[str]) -> int:
    if len(args) != 1 or args[0] not in ("status", *MODES):
        sys.stderr.write("usage: explain_guard.py [status | on | subagents | off]\n")
        return 2
    if args[0] != "status":
        try:
            _write(default_dir() / MODE_FILE, args[0] + "\n", default_dir())
        except OSError as exc:
            sys.stderr.write(f"explain_guard: could not save the mode ({type(exc).__name__}); nothing changed\n")
            return 2
    stored, env = stored_mode(), env_mode()
    mode = env or stored
    note = f"; set by {ENV_SWITCH}, which overrides the stored mode '{stored}'" if env else ""
    sys.stdout.write(f"command explanations: {mode} ({MODES[mode]}){note}\n")
    return 0


def main(args: list[str]) -> int:
    if args:
        return switch(args)
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return 0
        raw = sys.stdin.buffer.read(MAX_STDIN + 1)
        if len(raw) > MAX_STDIN:
            return 0
        out = decide(json.loads(raw.decode("utf-8-sig")))
        if out is not None:
            sys.stdout.buffer.write(json.dumps(out, ensure_ascii=True).encode("ascii"))
            sys.stdout.flush()
    except Exception:
        pass  # any error: no output, the prompt is shown as before
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
