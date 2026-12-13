"""PermissionRequest hook: a subagent must explain a command before its permission prompt is shown.

Registered for the `PermissionRequest` event with matcher `Bash|PowerShell|Monitor`, so it runs
only when a permission prompt is about to be shown to the user.

Decisions:
- Main session (no `agent_id` in the input): no output, the prompt is shown as usual.
- Subagent whose `tool_input.description` has a `|` with at least 10 non-blank characters on both
  sides of it: no output.
- Otherwise: `decision.behavior = "deny"` with a message that asks for the `what it does | why the
  task needs it` format, so the agent retries with an explanation.
- After 2 denials for the same agent: no decision, only a `systemMessage` that the agent did not
  explain the command; the prompt reaches the user as usual (no retry loop).
- It never answers `allow`: it cannot widen permissions. Any error (bad input, unreadable or
  unwritable state, a link in the state path) ends with exit code 0 and no output, so the prompt
  is shown as before. The denial counter is written before a deny is printed; if it cannot be
  written, nothing is denied.
- Stored data: one small file per agent under `<data dir>/state/explain/`, named by a hash of the
  validated `agent_id` and holding only the denial count. No command, description or agent type is
  stored. Counter files older than 7 days are pruned.
- Data dir: same rule as agent_stack_common.data_dir (AGENT_STACK_DATA if absolute, outside the cwd
  and listed in `~/.claude/agent-stack/data-dir.txt`, else `~/.claude/agent-stack`). Copied, not
  imported, so the `guard` part installs one file.
- Off switch: environment variable AGENT_STACK_EXPLAIN=off.
- Only checks that an explanation is present, not that it is true. Python 3.12, standard library.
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
MAX_STDIN = 1_000_000
MIN_SIDE = 10
MAX_DENIALS = 2
PRUNE_AGE_S = 7 * 24 * 3600
PRUNE_SCAN = 1000
_AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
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


def data_dir() -> Path:
    default = Path.home() / ".claude" / "agent-stack"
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

    Linear time: the left side only grows and the right side only shrinks as the split moves right,
    so only the first `|` whose left side is long enough needs checking (a description with many
    `|` must not run into the hook timeout)."""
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


def counter_path(agent_id: str) -> Path:
    name = hashlib.sha256(agent_id.encode("ascii")).hexdigest()[:32]
    return data_dir() / "state" / "explain" / f"{name}.count"


def _check_links(path: Path) -> None:
    dd = data_dir()
    for p in (dd, dd / "state", dd / "state" / "explain", path):
        if _is_link(p):
            raise OSError("link in state path")


def read_count(path: Path) -> int:
    _check_links(path)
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


def write_count(path: Path, count: int) -> None:
    _check_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_links(path)
    fd, tmp = tempfile.mkstemp(prefix=".count-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(str(count).encode("ascii"))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _prune(path.parent, path)


def decide(payload) -> dict | None:
    """Output object for the hook, or None for no output. Never returns an allow decision."""
    if os.environ.get(ENV_SWITCH, "").strip().lower() == "off":
        return None
    if not isinstance(payload, dict) or payload.get("hook_event_name") != EVENT:
        return None
    agent_id = payload.get("agent_id")
    if agent_id is None:
        return None  # main session
    if not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id):
        return None
    if payload.get("tool_name") not in TOOLS:
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    if explained(tool_input.get("description")):
        return None
    path = counter_path(agent_id)
    count = read_count(path)
    if count >= MAX_DENIALS:
        agent_type = payload.get("agent_type")
        name = agent_type if isinstance(agent_type, str) and _AGENT_TYPE.fullmatch(agent_type) else "unknown"
        return {"systemMessage": f"explain_guard: subagent '{name}' did not explain this command after "
                                 f"{MAX_DENIALS} requests; check the command before approving it."}
    write_count(path, count + 1)
    return {"hookSpecificOutput": {"hookEventName": EVENT,
                                   "decision": {"behavior": "deny", "message": DENY_MESSAGE}}}


def main() -> int:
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
    sys.exit(main())
