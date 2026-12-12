"""agent-stack hook entry point: ai-log (prompts) and worklog (subagent runs).

Usage (hook command): <PY> -I agent_log.py <subcommand>   with the hook JSON on stdin.
`main(argv, stdin)` takes argv WITHOUT the program name (argv[0] = subcommand).

Subcommands:
- prompt         UserPromptSubmit -> <DATA_DIR>/ai-log/<slug>/<YYYY-MM-DD, UTC>.jsonl
- subagent-stop  SubagentStop     -> <DATA_DIR>/worklog/<YYYY-MM of the run's last timestamp>.jsonl
- stop           Stop             -> no-op (kept so existing settings entries stay valid)

Contract: always returns 0 and prints nothing (UserPromptSubmit stdout is injected into the
model context). Every error is swallowed and recorded via log_error. Overall deadline 5 s.
Facts about stdin fields and transcript layout: docs/hook-schema.md. Fields marked [VERIFY]
there are parsed defensively: a missing or malformed required field skips the row.

Decisions:
- Kill switch and the ai-log exclude list apply to both subcommands (a worklog summary can
  carry client details just like a prompt).
- A prompt whose first token is `/privacy` (any case, after optional whitespace) is never logged:
  its arguments are client project paths. `/jvm` and `/local-ai` prompts are logged as usual.
- tag stores the name inside `[wl:<name>]`, without the brackets.
- Text is redacted before it is capped; for oversized input a generous prefix is redacted
  with its trailing non-space run dropped, so a token cut at the boundary cannot survive.
- Worklog file month = month of the run's last transcript timestamp, so a repeated call for
  the same run always checks (idempotency) the same file.
- Containment: session/agent ids must fullmatch [A-Za-z0-9._-]{1,128} without `..`; the subagent
  transcript (stdin field or derived) must be `agent-*.jsonl` resolving inside
  `<dir of transcript_path>/<session>/subagents/`, else no row. Stdin over 2 MB is skipped.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)  # -I drops the script dir from sys.path

try:
    import agent_stack_common as common
except Exception:  # noqa: BLE001 - nothing may escape a hook
    common = None

DEADLINE_S = 5.0
PROMPT_MAX = 20_000
SUMMARY_MAX = 600
REDACT_WINDOW = 4  # redact at most limit * REDACT_WINDOW chars of an oversized text
HEAD_LINES = 50
TAIL_BYTES = 200 * 1024
TRANSCRIPT_CAP = 20 * 1024 * 1024
META_CAP = 1024 * 1024
IDEMPOTENCY_TAIL = 200 * 1024
MAX_FILES = 200
MAX_PATH_CHARS = 300

# [VERIFY] candidate stdin fields carrying the subagent transcript path (docs/hook-schema.md).
_SUBAGENT_PATH_FIELDS = ("agent_transcript_path", "subagent_transcript_path")
_FILE_TOOLS = ("Write", "Edit")
_IGNORED_TYPES = frozenset(
    ("attachment", "api-request", "api-request-blob", "api-request-shape", "data-flow-records")
)
_TAG_RE = re.compile(r"\[wl:([A-Za-z0-9_.-]+)\]")
_MODE_RE = re.compile(r"^Mode:\s*(\w[\w-]*)")
_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,128}", re.ASCII)
_SUB_NAME_RE = re.compile(r"agent-[A-Za-z0-9._-]{1,128}\.jsonl", re.ASCII)
MAX_STDIN = 2 * 1024 * 1024
# `/privacy` as the first token (leading whitespace/BOM allowed, any case): its arguments are client paths.
_PRIVACY_CMD_RE = re.compile(r"[\s﻿]*/privacy(?:\s|$)", re.IGNORECASE)


class _Deadline(Exception):
    """Raised when the overall hook deadline has passed."""


class _Clock:
    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + seconds

    def check(self) -> None:
        if time.monotonic() > self.end:
            raise _Deadline()


def _now_z() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _str_field(payload: dict, key: str) -> str:
    value = payload.get(key)
    return value if isinstance(value, str) else ""


def _drop_trailing_token(text: str) -> str:
    """Drop the trailing non-whitespace run (a token possibly cut at the window edge).

    Backward scan: O(length of that run). A `\\S+\\Z` regex search is O(n^2) on one long run
    (re-tried from every start position; 80K chars took >10 s). str.isspace() == regex `\\s`.
    """
    end = len(text)
    while end and not text[end - 1].isspace():
        end -= 1
    return text[:end]


def _redact_capped(text: str, limit: int) -> tuple[str, bool]:
    """Redact, then cap to `limit` chars. Returns (text, truncated)."""
    truncated = False
    window = limit * REDACT_WINDOW
    if len(text) > window:
        text = _drop_trailing_token(text[:window])  # drop a possibly cut token
        truncated = True
    text = common.redact(text)
    if len(text) > limit:
        text = text[:limit]
        truncated = True
    return text, truncated


# ---------------------------------------------------------------- prompt

def _cmd_prompt(payload: dict, dd: Path, clock: _Clock) -> None:
    prompt = payload.get("prompt")
    cwd = _str_field(payload, "cwd")
    if not isinstance(prompt, str) or not cwd:
        return
    if _PRIVACY_CMD_RE.match(prompt):
        return  # /privacy arguments name client project paths: never logged
    if not common.logging_enabled(dd) or common.is_excluded(dd, cwd):
        return
    if common.is_agent_generated(prompt):
        return
    text, truncated = _redact_capped(prompt, PROMPT_MAX)
    clock.check()
    row = {"v": 1, "ts": _now_z(), "session": _str_field(payload, "session_id"), "kind": "prompt", "text": text}
    if truncated:
        row["truncated"] = True
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    common.append_jsonl(dd / "ai-log" / common.project_slug(cwd) / f"{day}.jsonl", row)


# ---------------------------------------------------------------- subagent-stop

def _parse_line(line: bytes):
    try:
        row = json.loads(line)
    except ValueError:
        return None
    return row if isinstance(row, dict) else None


def _blocks(row: dict) -> list:
    message = row.get("message")
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


class _Scan:
    """Facts gathered from a subagent transcript."""

    def __init__(self) -> None:
        self.first_ts = ""
        self.last_ts = ""
        self.final_text: str | None = None
        self.file_paths: list[str] = []
        self.files_truncated = False

    def feed(self, row: dict, collect_files: bool) -> None:
        rtype = row.get("type")
        if rtype in _IGNORED_TYPES:
            return
        ts = row.get("timestamp")
        if isinstance(ts, str) and _parse_ts(ts) is not None:
            if not self.first_ts:
                self.first_ts = ts
            self.last_ts = ts
        if rtype != "assistant":
            return
        for block in _blocks(row):
            btype = block.get("type")
            if btype == "text" and isinstance(block.get("text"), str):
                self.final_text = block["text"]
            elif collect_files and btype == "tool_use" and block.get("name") in _FILE_TOOLS:
                tool_input = block.get("input")
                path = tool_input.get("file_path") if isinstance(tool_input, dict) else None
                if isinstance(path, str) and path:
                    self.file_paths.append(path)


def _lines_after_partial(data: bytes, partial: bool) -> list[bytes]:
    lines = data.split(b"\n")
    return lines[1:] if partial else lines


def _scan_transcript(path: Path, clock: _Clock) -> _Scan | None:
    try:
        size = path.stat().st_size
    except OSError:
        return None
    scan = _Scan()
    with open(path, "rb") as fh:
        if size <= TRANSCRIPT_CAP:
            for n, line in enumerate(fh):
                if n % 500 == 0:
                    clock.check()
                row = _parse_line(line)
                if row is not None:
                    scan.feed(row, collect_files=True)
            return scan
        # Oversized: head for the first timestamp, tail for the last one and the final text.
        scan.files_truncated = True
        for n, line in enumerate(fh):
            if n >= HEAD_LINES:
                break
            row = _parse_line(line)
            if row is not None:
                scan.feed(row, collect_files=False)
        head_first = scan.first_ts
        clock.check()
        start = size - TAIL_BYTES
        fh.seek(start)
        for line in _lines_after_partial(fh.read(), partial=start > 0):
            row = _parse_line(line)
            if row is not None:
                scan.feed(row, collect_files=False)
        scan.first_ts = head_first or scan.first_ts
    return scan


def _read_meta(path: Path) -> dict:
    try:
        if path.stat().st_size > META_CAP:
            return {}
        meta = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def _parse_ts(ts: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _parse_mode(text: str) -> str:
    first = text.lstrip().split("\n", 1)[0] if text else ""
    match = _MODE_RE.match(first)
    return match.group(1) if match else "unknown"


def _display_path(raw: str, cwd: str) -> str:
    full = raw if os.path.isabs(raw) else os.path.join(cwd, raw)
    full_n = os.path.normcase(os.path.normpath(full))
    cwd_n = os.path.normcase(os.path.normpath(cwd)).rstrip("\\/")
    if full_n.startswith(cwd_n + os.sep):
        shown = os.path.normpath(full)[len(cwd_n) + 1:]
    else:
        shown = os.path.basename(os.path.normpath(full))
    return shown.replace("\\", "/")[:MAX_PATH_CHARS]


def _files(paths: list[str], cwd: str) -> tuple[list[str], bool]:
    out: list[str] = []
    for raw in paths:
        shown = common.redact(_display_path(raw, cwd))
        if shown and shown not in out:
            if len(out) >= MAX_FILES:
                return out, True
            out.append(shown)
    return out, False


def _key_exists(path: Path, key: str) -> bool:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            start = max(0, size - IDEMPOTENCY_TAIL)
            fh.seek(start)
            data = fh.read()
    except FileNotFoundError:
        return False
    for line in _lines_after_partial(data, partial=start > 0):
        row = _parse_line(line)
        if row is not None and row.get("key") == key:
            return True
    return False


def _valid_id(value: str) -> bool:
    """Ids end up in a path: strict charset/length, never `.`/`..` or anything containing `..`."""
    return bool(_ID_RE.fullmatch(value)) and ".." not in value and value != "."


def _subagent_paths(payload: dict, session: str, agent_id: str) -> Path | None:
    """Subagent transcript path, only if it resolves inside `<transcript dir>/<session>/subagents/`."""
    transcript = _str_field(payload, "transcript_path")
    if not transcript or not _valid_id(session) or not _valid_id(agent_id):
        return None
    base = Path(transcript).parent / session / "subagents"
    candidate = base / f"agent-{agent_id}.jsonl"
    for field in _SUBAGENT_PATH_FIELDS:
        value = _str_field(payload, field)
        if value:
            candidate = Path(value)
            break
    try:
        real_base = os.path.realpath(base)
        if not (_SUB_NAME_RE.fullmatch(candidate.name)
                and common.is_within(str(candidate), real_base)
                and os.path.normcase(real_base) != os.path.normcase(os.path.realpath(candidate))):
            return None
    except (OSError, ValueError):
        return None
    return candidate


def _cmd_subagent_stop(payload: dict, dd: Path, clock: _Clock) -> None:
    session = _str_field(payload, "session_id")
    agent_id = _str_field(payload, "agent_id")
    cwd = _str_field(payload, "cwd")
    if not (session and agent_id and cwd):
        return
    if not common.logging_enabled(dd) or common.is_excluded(dd, cwd):
        return
    sub = _subagent_paths(payload, session, agent_id)
    if sub is None:
        return
    scan = _scan_transcript(sub, clock)
    if scan is None or not scan.last_ts:
        return
    clock.check()
    meta = _read_meta(sub.with_name(sub.name.removesuffix(".jsonl") + ".meta.json"))
    description = meta.get("description")
    tag_match = _TAG_RE.search(description) if isinstance(description, str) else None
    agent = _str_field(payload, "agent_type") or _str_field(meta, "agentType") or "unknown"

    final_text = scan.final_text or ""
    summary, _ = _redact_capped(final_text, SUMMARY_MAX)
    files, files_truncated = ([], True) if scan.files_truncated else _files(scan.file_paths, cwd)
    first, last = _parse_ts(scan.first_ts), _parse_ts(scan.last_ts)
    duration = int(round((last - first).total_seconds())) if first and last else None

    key = f"{session}:{agent_id}:{scan.last_ts}"
    month = last.strftime("%Y-%m") if last else datetime.now(timezone.utc).strftime("%Y-%m")
    target = dd / "worklog" / f"{month}.jsonl"
    clock.check()
    if _key_exists(target, key):
        return
    row = {
        "v": 1,
        "ts": _now_z(),
        "session": session,
        "project": common.project_slug(cwd),
        "agent": common.redact(agent)[:100],
        "tag": tag_match.group(1) if tag_match else "",
        "mode": common.redact(_parse_mode(final_text))[:50],
        "files": files,
        "duration_s": duration,
        "summary": summary,
        "key": key,
    }
    if files_truncated:
        row["files_truncated"] = True
    common.append_jsonl(target, row)


# ---------------------------------------------------------------- stop

def _cmd_stop(payload: dict, dd: Path, clock: _Clock) -> None:
    """Main-session turn end: deliberately a no-op.

    Kept so a settings.json entry wired to `stop` stays valid; the worklog is written per
    subagent run by `subagent-stop`, and prompts by `prompt`.
    """
    return None


_COMMANDS = {"prompt": _cmd_prompt, "subagent-stop": _cmd_subagent_stop, "stop": _cmd_stop}


def main(argv: list[str], stdin: bytes) -> int:
    """Hook entry. argv excludes the program name. Always returns 0, never prints."""
    if common is None:
        return 0
    dd = None
    try:
        clock = _Clock(DEADLINE_S)
        dd = common.data_dir()
        handler = _COMMANDS.get(argv[0]) if argv else None
        if handler is None:
            return 0
        if stdin is not None and len(stdin) > MAX_STDIN:
            return 0  # oversized hook input: skip silently
        try:
            payload = json.loads((stdin or b"").decode("utf-8-sig", errors="replace"))  # tolerate a BOM
        except ValueError:
            return 0  # empty or garbage stdin: nothing to log
        if isinstance(payload, dict):
            handler(payload, dd, clock)
    except BaseException as exc:  # noqa: BLE001 - includes _Deadline; hooks never raise
        if dd is not None and not isinstance(exc, KeyboardInterrupt):
            common.log_error(dd, f"agent_log:{argv[0] if argv else ''}", exc)
    return 0


if __name__ == "__main__":
    import contextlib
    import io

    _sink = io.StringIO()
    with contextlib.redirect_stdout(_sink), contextlib.redirect_stderr(_sink):
        try:
            _data = sys.stdin.buffer.read(MAX_STDIN + 1)  # main() skips anything over MAX_STDIN
        except Exception:  # noqa: BLE001
            _data = b""
        main(sys.argv[1:], _data)
    sys.exit(0)
