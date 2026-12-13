"""User-run maintenance CLI for the agent-stack data dir (NOT a hook: printing to stdout is fine).

Subcommands: status | purge --older-than-days N [--dry-run] | exclude add|list|remove [<root>] |
forget [<path>] [--delete --expect-slug <slug>] | off | on | setup status|done|reset.
Exit codes: 0 ok, 2 refused / usage error.

Decisions:
- status never reads file contents: only names/sizes/counts (and the exclude list is only counted).
- purge touches only regular files under <data>/ai-log, worklog, reports (never state/, OFF, the
  exclude list, errors.log). It validates every target BEFORE deleting anything and refuses the whole
  run if any directory or file resolves (symlink / junction / ..) outside the data dir, if N < 1, or
  if the default data dir is not under the user's ~/.claude (an AGENT_STACK_DATA override that is
  honoured, i.e. listed in data-dir.txt, lifts that last check). status adds a `note:` line when
  AGENT_STACK_DATA is set but ignored (reason only; the ignored value is not printed). Links that stay inside the data dir are skipped, not followed.
- Nothing is ever deleted automatically; retention (e.g. 90 days) is applied only by running purge.
- setup: first-run flag = presence of <data>/setup-done (content: ISO UTC timestamp of the first
  `setup done`). Prints exactly `pending` or `done`. A flag that is a link counts as pending; done/reset
  refuse (exit 2) when the flag or the data dir is a symlink/junction, so nothing is written through one.
- exclude add/remove without <root>, and forget without <path>: the current project root = nearest
  ancestor of os.getcwd() holding `.git` (file or dir), else the cwd (the hooks' own walk).
  An explicit <root>/<path> must be absolute with a drive letter (`D:/work/client-a`); empty, relative,
  drive-only, CR/LF/NUL, device (//?/, //./), UNC and 8.3 short forms are refused (exit 2). The exclude
  list is written via a temp file + os.replace and never through a symlink/junction.
- forget: project = slug_for_root(root) (the hooks' project_slug: folder name + sha1[:6] of the lowercased,
  slash-normalized path, so case/slash variants match). A <path> that no longer exists is its own root.
  ai-log rows live in ai-log/<slug>/*.jsonl; worklog rows carry it as the JSON field "project".
  Dry run (default) prints `project: <slug>` (never the path) then counts. --delete requires
  --expect-slug <slug> equal to the slug just resolved (else exit 2, nothing deleted), so a stale cwd
  cannot erase another project; its summary also starts with `project: <slug>`. --delete removes
  ai-log/<slug>/ and only matching worklog/<YYYY-MM>.jsonl rows (temp file + os.replace keeping the
  file's mtime; other and unparseable lines kept byte-for-byte; a file left empty is deleted; a file
  seen growing is left untouched and counted as failed, best effort only, see _rewrite). Never
  touches state/, reports/, retro/, reviewed.json, errors.log, OFF, the exclude list or setup-done.
  Refuses (exit 2) on a slug outside the hooks' charset or any symlink/junction on the way.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `python -I script.py` does not add the script dir

import agent_stack_common as common  # noqa: E402

PURGE_DIRS = ("ai-log", "worklog", "reports")
STATUS_DIRS = ("ai-log", "worklog", "state", "reports")
SETUP_FLAG = "setup-done"
DAY_SECONDS = 86400
EXIT_OK, EXIT_REFUSED = 0, 2
# Exactly what agent_stack_common.slug_for_root can produce: name [a-z0-9._-]{1,40} + "-" + 6 hex.
SLUG_RE = re.compile(r"^[a-z0-9_][a-z0-9._-]{0,39}-[0-9a-f]{6}$")
WORKLOG_NAME = re.compile(r"^\d{4}-\d{2}\.jsonl$")


class Refused(Exception):
    """An operation was refused for safety; message goes to stderr, exit code 2."""


def _inside(child: Path, root: Path) -> bool:
    try:
        child.relative_to(root)
        return True
    except ValueError:
        return False


def _is_link(entry: os.DirEntry) -> bool:
    try:
        return entry.is_symlink() or entry.is_junction()
    except OSError:
        return True  # cannot tell -> treat as a link (never follow, never delete)


def _walk_files(folder: Path, root: Path):
    """Yield (path, stat) of regular files under `folder`; raise Refused on anything escaping `root`.

    `root` is the resolved data dir. Directory links are never followed: one resolving outside
    `root` is a refusal, one staying inside is skipped.
    """
    stack = [folder]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise Refused(f"cannot read a data folder ({type(exc).__name__})") from None
        for entry in entries:
            path = Path(entry.path)
            if _is_link(entry):
                if not _inside(Path(os.path.realpath(path)), root):
                    raise Refused("a path under the data dir links outside it; nothing was deleted")
                continue
            if entry.is_dir(follow_symlinks=False):
                if not _inside(path.resolve(), root):
                    raise Refused("a path under the data dir resolves outside it; nothing was deleted")
                stack.append(path)
            elif entry.is_file(follow_symlinks=False):
                if not _inside(path.resolve(), root):
                    raise Refused("a path under the data dir resolves outside it; nothing was deleted")
                yield path, entry.stat(follow_symlinks=False)


def _check_data_dir_allowed(dd: Path) -> Path:
    resolved = dd.resolve()
    honoured, ignored = common.resolve_data_dir()
    if os.environ.get(common.ENV_DATA) and ignored is None and honoured == dd:
        return resolved  # an override the user listed in data-dir.txt
    claude_home = (Path.home() / ".claude").resolve()
    if not _inside(resolved, claude_home):
        raise Refused("the default data dir resolves outside ~/.claude; to allow it, set AGENT_STACK_DATA "
                      "to that folder and list the same path in data-dir.txt")
    return resolved


def _purge_folders(root: Path):
    """Resolve each purge folder; a folder link escaping `root` is a refusal."""
    for name in PURGE_DIRS:
        folder = root / name
        if not os.path.lexists(folder):
            continue
        if not _inside(Path(os.path.realpath(folder)), root):
            raise Refused(f"{name} resolves outside the data dir; nothing was deleted")
        yield folder


def cmd_purge(days: int, dry_run: bool) -> int:
    if days < 1:
        raise Refused("--older-than-days must be at least 1")
    root = _check_data_dir_allowed(common.data_dir())
    cutoff = time.time() - days * DAY_SECONDS
    victims: list[tuple[Path, int]] = []
    for folder in _purge_folders(root):  # validate everything first, delete afterwards
        for path, st in _walk_files(folder, root):
            if st.st_mtime < cutoff:
                victims.append((path, st.st_size))
    total = sum(size for _, size in victims)
    if dry_run:
        print(f"dry run: {len(victims)} files ({total} bytes) older than {days} days would be deleted")
        return EXIT_OK
    deleted = deleted_bytes = failed = 0
    for path, size in victims:
        try:
            path.unlink()
            deleted += 1
            deleted_bytes += size
        except OSError:
            failed += 1
    print(f"deleted {deleted} files ({deleted_bytes} bytes) older than {days} days; {failed} failed")
    return EXIT_OK


def _folder_stats(folder: Path) -> tuple[int, int]:
    """Count files / bytes under `folder` without following links or reading content."""
    count = size = 0
    stack = [folder]
    while stack:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                if _is_link(entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    count += 1
                    size += entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return count, size


def _read_excludes(dd: Path) -> list[str]:
    try:
        raw = (dd / common.EXCLUDE_FILE).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    return [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("#")]


def cmd_status() -> int:
    dd, ignored = common.resolve_data_dir()
    reasons = []
    if os.environ.get(common.ENV_LOG, "").strip().lower() == "off":
        reasons.append(f"{common.ENV_LOG}=off")
    try:
        if (dd / common.KILL_FILE).exists():
            reasons.append(f"{common.KILL_FILE} file")
    except OSError:
        reasons.append("data dir unreadable")
    print(f"data dir: {dd}")
    if ignored is not None:
        print(f"note: {common.ENV_DATA} is set but ignored ({ignored}); the default folder is used")
    print("logging: " + (f"off ({', '.join(reasons)})" if reasons else "on"))
    for name in STATUS_DIRS:
        count, size = _folder_stats(dd / name)
        print(f"{name}: {count} files, {size} bytes")
    print(f"excluded projects: {len(_read_excludes(dd))}")
    print(f"setup: {_setup_state(dd)}")
    return EXIT_OK


def _setup_state(dd: Path) -> str:
    flag = dd / SETUP_FLAG
    try:
        done = flag.is_file() and not common.is_reparse_point(flag)
    except OSError:
        done = False
    return "done" if done else "pending"


def _no_reparse(path: Path, dd: Path) -> None:
    try:
        common.check_no_reparse(path, dd)
    except common.ReparsePointError:
        raise Refused("the data dir or the setup flag is a symlink/junction; nothing was changed") from None


def cmd_setup(action: str) -> int:
    dd = common.data_dir()
    if action == "status":
        print(_setup_state(dd))
        return EXIT_OK
    flag = dd / SETUP_FLAG
    _no_reparse(flag, dd)
    try:
        if action == "done":
            dd.mkdir(parents=True, exist_ok=True)
            _no_reparse(flag, dd)  # again after mkdir, as the hooks do
            try:
                fd = os.open(flag, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass  # idempotent: keep the first timestamp
            else:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(datetime.now(timezone.utc).isoformat(timespec="seconds") + "\n")
        else:
            try:
                flag.unlink()
            except FileNotFoundError:
                pass
    except OSError as exc:
        raise Refused(f"cannot update the setup flag ({type(exc).__name__})") from None
    print("done" if action == "done" else "pending")
    return EXIT_OK


def _write_excludes(dd: Path, lines: list[str]) -> None:
    """Temp file in the data dir + os.replace; refuses when the data dir or the list is a link."""
    target = dd / common.EXCLUDE_FILE
    _refuse_links([target], dd)
    try:
        dd.mkdir(parents=True, exist_ok=True)
        _refuse_links([target], dd)  # again after mkdir, as the hooks do
        fd, tmp = tempfile.mkstemp(prefix=".exclude-", suffix=".tmp", dir=dd)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("".join(ln + "\n" for ln in lines))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise Refused(f"cannot write the exclude list ({type(exc).__name__})") from None


_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]+[^\\/]")
_SHORT_NAME = re.compile(r"~[0-9]")
_DRIVE_HINT = "use the drive-letter form, e.g. D:/work/client-a"


def _checked_path(raw: str) -> str:
    """Validate a user-given project path (exclude add|remove, forget); Refused if unusable.

    Never echoes the path. Windows: only `X:\\folder...` / `X:/folder...`; device (\\\\?\\, \\\\.\\),
    UNC and 8.3 short forms are refused because they would give a different slug for the same folder.
    """
    if not raw or any(ch in raw for ch in "\r\n\x00"):
        raise Refused("the path is empty or contains a line break or NUL; nothing was changed")
    if os.name == "nt":
        if raw[:2] in ("\\\\", "//", "\\/", "/\\"):
            raise Refused(f"device and UNC paths are not supported; {_DRIVE_HINT}")
        if not _DRIVE_PATH.match(raw):
            raise Refused(f"the path must be an absolute folder path with a drive letter; {_DRIVE_HINT}")
        if any(_SHORT_NAME.search(part) for part in re.split(r"[\\/]", raw)):
            raise Refused(f"8.3 short paths are not supported; {_DRIVE_HINT}")
    elif not raw.startswith("/") or not raw.strip("/"):
        raise Refused("the path must be an absolute folder path; nothing was changed")
    absolute = os.path.abspath(raw)
    if os.path.dirname(absolute) == absolute:  # e.g. `C:\.` or `/..`: a drive/filesystem root
        raise Refused(f"a drive root is not a project folder; {_DRIVE_HINT}")
    return absolute


def _current_root() -> str:
    """Nearest ancestor of the cwd holding `.git` (file or dir), else the cwd: same walk as the hooks."""
    try:
        cwd = os.getcwd()
    except OSError as exc:
        raise Refused(f"cannot read the current folder ({type(exc).__name__})") from None
    return common._project_root(cwd)


def cmd_exclude(action: str, root: str | None) -> int:
    dd = common.data_dir()
    if action == "list":
        for line in _read_excludes(dd):
            print(line)
        return EXIT_OK
    path = _checked_path(root) if root is not None else _current_root()
    key = common._norm(path)  # same normalisation the hooks use for matching
    try:
        existing = (dd / common.EXCLUDE_FILE).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except FileNotFoundError:
        existing = []
    except OSError as exc:
        raise Refused(f"cannot read the exclude list ({type(exc).__name__})") from None
    existing = [ln.strip() for ln in existing if ln.strip()]
    matches = [ln for ln in existing if not ln.startswith("#") and common._norm(ln) == key]
    if action == "add":
        if matches:
            print(f"already excluded: {path}")
            return EXIT_OK
        _write_excludes(dd, existing + [path])
        print(f"added: {path}")
    else:
        if not matches:
            print(f"not in the exclude list: {path}")
            return EXIT_OK
        _write_excludes(dd, [ln for ln in existing if ln not in matches])
        print(f"removed: {path}")
    return EXIT_OK


def _forget_root(path: str | None) -> str:
    """Project root for `forget`: an existing path walks up to its `.git` root like the hooks do; a
    path that no longer exists is taken as the root itself (never walked up into a parent repo)."""
    if path is None:
        return _current_root()
    absolute = _checked_path(path)
    try:
        exists = os.path.isdir(absolute)
    except (OSError, ValueError):
        exists = False
    return common._project_root(absolute) if exists else absolute


def _refuse_links(paths, dd: Path) -> None:
    for p in paths:
        try:
            common.check_no_reparse(p, dd)
        except common.ReparsePointError:
            raise Refused("a data folder or file is a symlink/junction; nothing was changed") from None


def _split_lines(data: bytes) -> list[bytes]:
    """Lines with their own `\\n` kept, so rejoining is byte-identical."""
    parts = data.split(b"\n")
    lines = [p + b"\n" for p in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _row_project(line: bytes) -> object:
    try:
        row = json.loads(line.decode("utf-8").lstrip("﻿").strip())
    except (UnicodeDecodeError, ValueError):
        return None
    return row.get("project") if isinstance(row, dict) else None


def _scan_ai_log(folder: Path, dd: Path) -> tuple[list[Path], list[Path], int]:
    """(files, dirs bottom-up, row count) under the slug folder; refuses on any link inside it."""
    files: list[Path] = []
    dirs: list[Path] = []
    rows = 0
    if not os.path.lexists(folder):
        return files, dirs, rows
    stack = [folder]
    while stack:
        current = stack.pop()
        dirs.append(current)
        try:
            entries = list(os.scandir(current))
        except OSError as exc:
            raise Refused(f"cannot read a data folder ({type(exc).__name__})") from None
        for entry in entries:
            path = Path(entry.path)
            _refuse_links([path], dd)
            if entry.is_dir(follow_symlinks=False):
                stack.append(path)
            elif entry.is_file(follow_symlinks=False):
                files.append(path)
                try:
                    rows += sum(1 for ln in _split_lines(path.read_bytes()) if ln.strip())
                except OSError as exc:
                    raise Refused(f"cannot read a data file ({type(exc).__name__})") from None
    return files, dirs[::-1], rows


def _scan_worklog(folder: Path, dd: Path, slug: str) -> list[tuple[Path, bytes, int, int]]:
    """[(file, bytes kept, rows removed, size read)] for worklog/<YYYY-MM>.jsonl files holding a `slug` row."""
    hits: list[tuple[Path, bytes, int, int]] = []
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except FileNotFoundError:
        return hits
    except OSError as exc:
        raise Refused(f"cannot read a data folder ({type(exc).__name__})") from None
    for entry in entries:
        if not WORKLOG_NAME.match(entry.name):
            continue
        path = Path(entry.path)
        _refuse_links([path], dd)
        if not entry.is_file(follow_symlinks=False):
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise Refused(f"cannot read a data file ({type(exc).__name__})") from None
        lines = _split_lines(data)
        kept = [ln for ln in lines if _row_project(ln) != slug]
        if len(kept) != len(lines):
            hits.append((path, b"".join(kept), len(lines) - len(kept), len(data)))
    return hits


def _rewrite(path: Path, kept: bytes, size: int) -> bool:
    """Replace `path` by `kept` via a temp file in the same folder; delete it if nothing is left.

    The rewritten file keeps the original atime/mtime, so `purge --older-than-days` ages stay right.
    Best-effort race detection only: False (file untouched) if its size changed since it was read,
    i.e. a hook appended meanwhile. A hook append landing between that size check and os.replace
    is still lost (one worklog row), and the summary does not report it; nothing guarantees
    `0 failed` means no concurrent row was dropped. Run forget when no agent is running.
    """
    if not kept.strip():
        if path.stat().st_size != size:
            return False
        path.unlink()
        return True
    fd, tmp = tempfile.mkstemp(prefix=".forget-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(kept)
            fh.flush()
            os.fsync(fh.fileno())
        st = path.stat()
        if st.st_size != size:
            os.unlink(tmp)
            return False
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmp, path)
        return True
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cmd_forget(path: str | None, delete: bool, expect_slug: str | None = None) -> int:
    if expect_slug is not None and not SLUG_RE.match(expect_slug):
        raise Refused("--expect-slug has unexpected characters; nothing was changed")
    if delete and expect_slug is None:
        raise Refused("--delete requires --expect-slug from the dry run; nothing was changed")
    slug = common.slug_for_root(_forget_root(path))
    if not SLUG_RE.match(slug):
        raise Refused("the project slug has unexpected characters; nothing was changed")
    if delete and slug != expect_slug:
        raise Refused("the resolved project differs from --expect-slug; run the dry run again;"
                      " nothing was changed")
    dd = common.data_dir()
    ai_log, worklog = dd / "ai-log", dd / "worklog"
    folder = ai_log / slug
    if folder.parent != ai_log:
        raise Refused("the project slug escapes the data dir; nothing was changed")
    _refuse_links([dd, ai_log, worklog, folder], dd)  # validate everything first, delete afterwards
    root = _check_data_dir_allowed(dd)
    if os.path.lexists(folder) and not _inside(Path(os.path.realpath(folder)), root):
        raise Refused("a path under the data dir resolves outside it; nothing was changed")
    files, dirs, ai_rows = _scan_ai_log(folder, dd)
    hits = _scan_worklog(worklog, dd, slug)
    wl_rows = sum(hit[2] for hit in hits)
    if not delete:
        print(f"project: {slug}")
        print(f"ai-log: {len(files)} files, {ai_rows} rows")
        print(f"worklog: {wl_rows} rows in {len(hits)} files")
        print("use --delete to remove")
        return EXIT_OK
    failed = 0
    for p in files:
        try:
            p.unlink()
        except OSError:
            failed += 1
    for d in dirs:
        try:
            d.rmdir()
        except OSError:
            pass  # not empty (a failed delete): keep it
    for p, kept, _, size in hits:
        try:
            if not _rewrite(p, kept, size):
                failed += 1  # appended to meanwhile: left untouched, run forget again
        except OSError:
            failed += 1
    print(f"project: {slug}")
    print(f"deleted ai-log: {len(files)} files, {ai_rows} rows; worklog: {wl_rows} rows in {len(hits)} files;"
          f" {failed} failed")
    return EXIT_OK


def cmd_off() -> int:
    dd = common.data_dir()
    dd.mkdir(parents=True, exist_ok=True)
    (dd / common.KILL_FILE).touch()
    print("logging off (OFF file created)")
    return EXIT_OK


def cmd_on() -> int:
    try:
        (common.data_dir() / common.KILL_FILE).unlink()
    except FileNotFoundError:
        pass
    msg = "logging on (OFF file removed)"
    if os.environ.get(common.ENV_LOG, "").strip().lower() == "off":
        msg += f"; note: {common.ENV_LOG}=off is still set in the environment"
    print(msg)
    return EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent_stack_cli", description="Manage the agent-stack data dir.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="show data dir, logging state, sizes and counts (never content)")
    purge = sub.add_parser("purge", help="delete old files under ai-log, worklog, reports")
    purge.add_argument("--older-than-days", type=int, required=True, metavar="N")
    purge.add_argument("--dry-run", action="store_true", help="only print counts")
    exclude = sub.add_parser("exclude", help="manage projects excluded from logging")
    exclude.add_argument("action", choices=("add", "list", "remove"))
    exclude.add_argument("root", nargs="?", help="project root (add/remove); default: the current project root")
    forget = sub.add_parser("forget", help="erase one project's ai-log files and worklog rows (dry run by default)")
    forget.add_argument("path", nargs="?", help="project root; default: the current project root")
    forget.add_argument("--delete", action="store_true",
                        help="actually delete (default: print the project slug and counts only)")
    forget.add_argument("--expect-slug", metavar="SLUG",
                        help="required with --delete: the `project:` slug the dry run printed")
    sub.add_parser("off", help="create the OFF kill-switch file")
    sub.add_parser("on", help="remove the OFF kill-switch file")
    setup = sub.add_parser("setup", help="first-run flag: status prints pending|done; done/reset set/clear it")
    setup.add_argument("action", choices=("status", "done", "reset"))
    return parser


def main(argv: list[str]) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as exc:  # argparse usage error -> 2, --help -> 0
        return exc.code if isinstance(exc.code, int) else EXIT_REFUSED
    try:
        if args.command == "status":
            return cmd_status()
        if args.command == "purge":
            return cmd_purge(args.older_than_days, args.dry_run)
        if args.command == "exclude":
            return cmd_exclude(args.action, args.root)
        if args.command == "forget":
            return cmd_forget(args.path, args.delete, args.expect_slug)
        if args.command == "off":
            return cmd_off()
        if args.command == "setup":
            return cmd_setup(args.action)
        return cmd_on()
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    # A piped stdout uses the ANSI code page on Windows (e.g. cp1251), which cannot encode every path
    # character; print UTF-8 instead of crashing (same as retro_digest.py).
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    sys.exit(main(sys.argv[1:]))
