"""Per-project work state for the /jvm and /local-ai commands (stdlib only).

File: `<data dir>/state/<stack>/<slug>.md`, fixed layout: a title, an `Updated:` ISO-UTC line, then the
whitelisted sections in fixed order. The file is DATA written from model/user text; whoever reads it
must not treat it as instructions.

Decisions:
- stack: whitelist (`jvm`, `local-ai`); project: a slug as made by `project_slug`, validated against
  ^[A-Za-z0-9._-]{1,60}$ and additionally must not start or end with "." (rejects ".", "..", hidden names).
- section: exact whitelist match (case-sensitive); rejected before anything is created on disk.
- section text: redact()ed, then capped at MAX_SECTION_CHARS (total, including TRUNCATION_NOTE). A line
  inside the text that starts with "## " gets a leading backslash so it cannot forge a heading.
- write: temp file in the same folder + fsync + os.replace (a kill in between leaves the old file or no
  file under the final name; stray `*.tmp` is ignored by list_projects).
- CLI (`main`): get/set/list/slug/inbox-new/unsaved; `unsaved` prints the session_recover extract of
  earlier sessions with unsaved work (current session from CLAUDE_CODE_SESSION_ID); errors -> exit 2 with a one-line stderr message, never a
  traceback. `slug` with no argument uses os.getcwd() (the cwd never passes through a shell).
- inbox: `inbox-new` prints `<dd>/state/inbox/<16 hex>.txt` (file not created); the caller writes the
  text there with its file tool, then `set ... --from-inbox <name>` reads it (name must fullmatch
  [a-f0-9]{16}\\.txt; regular file only, no reparse point anywhere under <dd>, exactly one hard link,
  <= 64 KB, UTF-8 with optional BOM), applies the same redact/escape/cap as stdin and deletes the entry
  in all outcomes (deleting a refused hard link removes only that name, not the other file).
- lines: parse and prepare share one splitter ("\\n" after normalising \\r\\n and \\r); the other
  str.splitlines() breaks (\\v \\f \\x1c-\\x1e \\x85 U+2028 U+2029) are stored as a space.
"""
from __future__ import annotations

import os
import re
import secrets
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `python -I script.py` does not add the script dir

import agent_stack_common as common  # noqa: E402

STACKS = ("jvm", "local-ai")
SECTIONS = ("Goal", "Done", "In progress", "Next", "Open questions")
MAX_SECTION_CHARS = 4_000
TRUNCATION_NOTE = "\n[truncated]"
STATE_SUBDIR = "state"

INBOX_SUBDIR = "inbox"
MAX_INBOX_BYTES = 64 * 1024

_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")
_INBOX_NAME_RE = re.compile(r"[a-f0-9]{16}\.txt", re.ASCII)  # used with fullmatch: no '\n' loophole
_TITLE = "# State"
_USAGE = (
    "usage: state_tool.py get <stack> <slug> | set <stack> <slug> <Section> (text on stdin) "
    "| set <stack> <slug> <Section> --from-inbox <name> | list <stack> | slug [<cwd>] | inbox-new | unsaved <stack> <slug>"
)


def _check_stack(stack: str) -> str:
    if not isinstance(stack, str) or stack not in STACKS:
        raise ValueError(f"unknown stack (allowed: {', '.join(STACKS)})")
    return stack


def _check_slug(project: str) -> str:
    if (
        not isinstance(project, str)
        or not _SLUG_RE.fullmatch(project)
        or project.startswith(".")
        or project.endswith(".")
    ):
        raise ValueError("invalid project slug (expected [A-Za-z0-9._-], 1-60 chars, no leading/trailing dot)")
    return project


def _check_section(section: str) -> str:
    if not isinstance(section, str) or section not in SECTIONS:
        raise ValueError(f"unknown section (allowed: {', '.join(SECTIONS)})")
    return section


def _folder(dd: Path, stack: str) -> Path:
    return Path(dd) / STATE_SUBDIR / stack


# Every char str.splitlines() breaks on besides \n and \r. _parse and _prepare split on "\n" only (after
# normalising \r\n / \r) and these become a space, so "x ## Goal" can never act as a heading.
_OTHER_LINE_BREAKS = str.maketrans({c: " " for c in "\x0b\x0c\x1c\x1d\x1e\x85  "})


def _lines(text: str) -> list[str]:
    """The single line splitter shared by _parse and _prepare."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").translate(_OTHER_LINE_BREAKS)
    return text.split("\n")


def _parse(text: str) -> dict[str, str]:
    """Section name -> stored body (already escaped). Unknown headings/lines outside sections are dropped."""
    bodies: dict[str, list[str]] = {}
    current: str | None = None
    for line in _lines(text):
        if line.startswith("## ") and line[3:] in SECTIONS:
            current = line[3:]
            bodies[current] = []
        elif current is not None:
            bodies[current].append(line)
    return {name: "\n".join(lines).strip("\n") for name, lines in bodies.items()}


def _prepare(text: str) -> str:
    text = common.redact("\n".join(_lines(str(text)))).strip("\n")
    if len(text) > MAX_SECTION_CHARS:
        text = text[: MAX_SECTION_CHARS - len(TRUNCATION_NOTE)] + TRUNCATION_NOTE
    return "\n".join("\\" + ln if ln.startswith("## ") else ln for ln in _lines(text))


def _render(bodies: dict[str, str]) -> str:
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = [_TITLE, f"Updated: {updated}", ""]
    for name in SECTIONS:
        parts.append(f"## {name}")
        body = bodies.get(name, "")
        if body:
            parts.append(body)
        parts.append("")
    return "\n".join(parts)


def get(dd: Path, stack: str, project: str) -> str:
    path = _folder(dd, _check_stack(stack)) / f"{_check_slug(project)}.md"
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def set_section(dd: Path, stack: str, project: str, section: str, text: str) -> None:
    _check_stack(stack)
    _check_slug(project)
    _check_section(section)
    folder = _folder(dd, stack)
    path = folder / f"{project}.md"
    try:
        bodies = _parse(path.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        bodies = {}
    bodies[section] = _prepare(text)
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=folder, prefix=f"{project}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(_render(bodies).encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def list_projects(dd: Path, stack: str) -> list[str]:
    folder = _folder(dd, _check_stack(stack))
    try:
        entries = [(p.stat().st_mtime, p.stem) for p in folder.glob("*.md") if p.is_file()]
    except OSError:
        return []
    entries.sort(key=lambda e: (-e[0], e[1]))
    return [name for _, name in entries if _SLUG_RE.fullmatch(name)]


def _inbox(dd: Path) -> Path:
    return Path(dd) / STATE_SUBDIR / INBOX_SUBDIR


def inbox_new(dd: Path) -> Path:
    """Create the inbox folder (not the file) and return a fresh random file path in it."""
    folder = _inbox(dd)
    common.check_no_reparse(folder, dd)
    folder.mkdir(parents=True, exist_ok=True)
    common.check_no_reparse(folder, dd)
    return Path(os.path.abspath(folder / f"{secrets.token_hex(8)}.txt"))


def _check_inbox_name(name: str) -> str:
    if not isinstance(name, str) or not _INBOX_NAME_RE.fullmatch(name):
        raise ValueError("invalid inbox name (expected 16 lowercase hex chars + .txt)")
    return name


def _read_inbox(path: Path, dd: Path) -> str:
    """Read an inbox file: regular file only (no symlink/junction), <= MAX_INBOX_BYTES, UTF-8 (BOM ok)."""
    common.check_no_reparse(path, dd)
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("inbox entry is not a regular file")
    if st.st_size > MAX_INBOX_BYTES:
        raise ValueError(f"inbox file larger than {MAX_INBOX_BYTES} bytes")
    if os.stat(path).st_nlink != 1:  # a hard link to a file elsewhere would be read (and logged) as data
        raise ValueError("inbox entry is a hard link")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as fh:
        fst = os.fstat(fh.fileno())
        if not stat.S_ISREG(fst.st_mode) or (st.st_ino and fst.st_ino != st.st_ino):
            raise ValueError("inbox file changed while opening")
        if fst.st_nlink != 1:
            raise ValueError("inbox entry is a hard link")
        raw = fh.read(MAX_INBOX_BYTES + 1)
    if len(raw) > MAX_INBOX_BYTES:
        raise ValueError(f"inbox file larger than {MAX_INBOX_BYTES} bytes")
    return raw.decode("utf-8-sig")


def _discard(path: Path) -> None:
    """Remove an inbox entry; a junction/dir-symlink is removed as a link, its target is never touched."""
    try:
        if os.path.isdir(path) and not common.is_reparse_point(path):
            return  # a real directory squatting on the name: leave it, never recurse
        try:
            os.unlink(path)
        except IsADirectoryError:
            os.rmdir(path)
        except PermissionError:
            if common.is_reparse_point(path):
                os.rmdir(path)  # directory junction: rmdir removes the link only
            else:
                raise
    except FileNotFoundError:
        pass
    except OSError:
        pass  # best effort; the next inbox-new uses a new random name anyway


def set_from_inbox(dd: Path, stack: str, project: str, section: str, name: str) -> None:
    """`set` with the text taken from `<dd>/state/inbox/<name>`; the entry is deleted in all outcomes."""
    _check_inbox_name(name)
    path = _inbox(dd) / name
    try:
        _check_stack(stack), _check_slug(project), _check_section(section)
        text = _read_inbox(path, dd)
        set_section(dd, stack, project, section, text)
    finally:
        _discard(path)


def _out(text: str) -> None:
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        sys.stdout.flush()
        buf.write(text.encode("utf-8"))
        buf.flush()
    else:
        sys.stdout.write(text)


def _fail(message: str) -> int:
    sys.stderr.write(f"state_tool: {message}\n")
    return 2


def main(argv: list[str]) -> int:
    try:
        cmd, args = (argv[0], argv[1:]) if argv else ("", [])
        if cmd == "get" and len(args) == 2:
            _out(get(common.data_dir(), args[0], args[1]))
        elif cmd == "set" and len(args) == 5 and args[3] == "--from-inbox":
            set_from_inbox(common.data_dir(), args[0], args[1], args[2], args[4])
        elif cmd == "set" and len(args) == 3:
            _check_stack(args[0]), _check_slug(args[1]), _check_section(args[2])  # fail before reading stdin
            raw = getattr(sys.stdin, "buffer", sys.stdin).read()
            text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            text = text.removeprefix("﻿")  # PowerShell 5.1 pipes start with a BOM
            set_section(common.data_dir(), args[0], args[1], args[2], text)
        elif cmd == "list" and len(args) == 1:
            names = list_projects(common.data_dir(), args[0])
            _out("".join(n + "\n" for n in names))
        elif cmd == "slug" and len(args) <= 1:
            _out(common.project_slug(args[0] if args else os.getcwd()) + "\n")
        elif cmd == "inbox-new" and not args:
            _out(str(inbox_new(common.data_dir())) + "\n")
        elif cmd == "unsaved" and len(args) == 2:
            import session_recover  # only this subcommand reads transcripts

            text = session_recover.find_unsaved(
                common.data_dir(), args[0], args[1], os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip(),
                Path(os.environ.get("CLAUDE_CONFIG_DIR", "").strip() or Path.home() / ".claude") / "projects",
            )
            _out(text + "\n" if text else "")
        else:
            return _fail(_USAGE)
        return 0
    except (ValueError, OSError) as exc:  # UnicodeDecodeError is a ValueError
        return _fail(f"{type(exc).__name__}: {exc}" if isinstance(exc, OSError) else str(exc))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
