"""What an install or update will do to the files under `.claude`, and doing it with rollback.

- build_plan only reads. Each wanted file is `create` (absent), `unchanged` (same bytes),
  `update` (ours per the manifest and not edited since) or `conflict` (someone else's file, or ours
  edited after install). Manifest files no longer wanted are `remove` when unedited, else `kept`.
- Every destination is checked against the manifest rules and must not have a symlink or junction
  on its way below `.claude` (PlanError), so nothing is written through a link to another place.
- apply writes through a Journal that records the previous bytes of every path it touches and
  every folder it creates. On any error, including Ctrl+C, it restores them and re-raises.
  `apply_with_journal` hands the journal to the caller, so install.py can also undo the files when
  a later step (exclusions, hooks, manifest) fails.
- A replaced conflict is first copied to `agent-stack/backup/<stamp>/<dest>` and listed in the
  manifest; removing the file later (dropped part or uninstall) moves that copy back.
- Folders emptied by a removal are deleted up to, not including, the top-level folders
  (`agents`, `skills`, `commands`, `agent-stack`). Data under `agent-stack` is never touched.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from . import parts as parts_mod
from .manifest import VERSION, Manifest, ManifestError, check_dest
from .render import RenderError, UnsafePathError, render
from .settings import is_link

PROTECTED = {"agents", "skills", "commands", "agent-stack"}


class PlanError(Exception):
    """The plan cannot be built or applied safely; nothing was changed."""


@dataclass
class Action:
    dest: str
    content: bytes | None = None
    reason: str = ""


@dataclass
class Plan:
    parts: list[str]
    previous: Manifest | None
    create: list[Action] = field(default_factory=list)
    update: list[Action] = field(default_factory=list)
    unchanged: list[Action] = field(default_factory=list)
    conflict: list[Action] = field(default_factory=list)
    remove: list[Action] = field(default_factory=list)
    kept: list[Action] = field(default_factory=list)


@dataclass
class UninstallReport:
    removed: list[str] = field(default_factory=list)
    kept_modified: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def target(claude_home: Path, dest: str) -> Path:
    """Absolute path for `dest`; PlanError if the name is not allowed or a link lies on the way."""
    try:
        check_dest(dest)
    except ManifestError as exc:
        raise PlanError(str(exc)) from None
    cur = claude_home
    for seg in dest.split("/"):
        cur = cur / seg
        if is_link(cur):
            raise PlanError(f"a symlink or junction lies on the path of {dest}; refusing to write through it")
    if cur.is_dir():
        raise PlanError(f"{dest} is a folder, expected a file")
    return cur


def _raw_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_file(path: Path, data: bytes) -> None:
    """Every installer write of a file under .claude goes through here (tests patch it)."""
    _raw_write(path, data)


class Journal:
    def __init__(self) -> None:
        self._saved: dict[Path, bytes | None] = {}
        self._order: list[Path] = []
        self._dirs: list[Path] = []

    def touch(self, path: Path) -> None:
        if path not in self._saved:
            self._saved[path] = path.read_bytes() if path.is_file() else None
            self._order.append(path)

    def mkdirs(self, folder: Path) -> None:
        missing = []
        cur = folder
        while not cur.exists():
            missing.append(cur)
            cur = cur.parent
        for d in reversed(missing):
            d.mkdir()
            self._dirs.append(d)

    def rollback(self) -> list[str]:
        """Best effort: restore every touched path; returns the paths that could not be restored."""
        failed = []
        for path in reversed(self._order):
            before = self._saved[path]
            try:
                if before is None:
                    path.unlink(missing_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _raw_write(path, before)
            except OSError:
                failed.append(str(path))
        for d in reversed(self._dirs):
            try:
                d.rmdir()
            except OSError:
                pass
        self._saved.clear()
        self._order.clear()
        self._dirs.clear()
        return failed


def _drop_pycache(py: Path) -> None:
    if py.suffix != ".py":
        return
    cache = py.parent / "__pycache__"
    if is_link(cache) or not cache.is_dir():
        return
    for f in cache.glob(f"{py.stem}.*.pyc"):
        try:
            f.unlink()
        except OSError:
            pass
    try:
        cache.rmdir()
    except OSError:
        pass


def _prune(folder: Path, claude_home: Path) -> None:
    cur = folder
    while cur != claude_home and cur.is_relative_to(claude_home):
        if cur.relative_to(claude_home).as_posix() in PROTECTED:
            return
        try:
            cur.rmdir()
        except OSError:
            return
        cur = cur.parent


def build_plan(repo: Path, claude_home: Path, parts: set[str], manifest: Manifest | None,
               tokens: dict[str, str]) -> Plan:
    parts = parts_mod.resolve(parts)
    prev = manifest.files if manifest else {}
    plan = Plan(sorted(parts), manifest)
    wanted = set()
    for spec in parts_mod.files_for(repo, parts):
        wanted.add(spec.dest)
        try:
            raw = spec.src.read_bytes()
            content = render(raw.decode("utf-8-sig"), tokens, parts).encode("utf-8") if spec.render else raw
        except FileNotFoundError:
            raise PlanError(f"missing source file in the repository: {spec.src.relative_to(repo).as_posix()}") from None
        except (UnicodeDecodeError, RenderError, UnsafePathError, OSError) as exc:
            raise PlanError(f"cannot prepare {spec.dest}: {exc}") from None
        path = target(claude_home, spec.dest)
        action = Action(spec.dest, content)
        if not path.exists():
            plan.create.append(action)
            continue
        current = sha256(path.read_bytes())
        if current == sha256(content):
            plan.unchanged.append(action)
        elif prev.get(spec.dest) == current:
            plan.update.append(action)
        else:
            action.reason = "edited after install" if spec.dest in prev else "not installed by this installer"
            plan.conflict.append(action)
    for dest in sorted(set(prev) - wanted):
        path = target(claude_home, dest)
        if path.is_file() and sha256(path.read_bytes()) != prev[dest]:
            plan.kept.append(Action(dest, reason="edited after install"))
        elif path.is_file() or (manifest and dest in manifest.backups):
            plan.remove.append(Action(dest))
    return plan


def _backup_root(claude_home: Path, stamp: str) -> str:
    base = f"agent-stack/backup/{stamp}"
    rel, n = base, 1
    while (claude_home / rel).exists():
        rel = f"{base}-{n}"
        n += 1
    return rel


def apply_with_journal(plan: Plan, claude_home: Path, on_conflict: Literal["skip", "replace"],
                       stamp: str) -> tuple[Manifest, Journal]:
    if on_conflict not in ("skip", "replace"):
        raise ValueError("on_conflict must be 'skip' or 'replace'")
    prev = plan.previous or Manifest()
    journal = Journal()
    files: dict[str, str] = {}
    backups = dict(prev.backups)
    try:
        for a in plan.unchanged:
            files[a.dest] = sha256(a.content)
        replacing = plan.conflict if on_conflict == "replace" else []
        broot = _backup_root(claude_home, stamp) if replacing else ""
        for a in plan.create + plan.update + replacing:
            path = target(claude_home, a.dest)
            if a in replacing and path.is_file():
                rel = f"{broot}/{a.dest}"
                bpath = target(claude_home, rel)
                journal.mkdirs(bpath.parent)
                journal.touch(bpath)
                _write_file(bpath, path.read_bytes())
                backups.setdefault(a.dest, rel)
            journal.mkdirs(path.parent)
            journal.touch(path)
            _write_file(path, a.content)
            files[a.dest] = sha256(a.content)
        if on_conflict == "skip":
            for a in plan.conflict:
                if a.dest in prev.files:
                    files[a.dest] = prev.files[a.dest]  # still ours, edited by the user
        for a in plan.remove:
            path = target(claude_home, a.dest)
            rel = backups.pop(a.dest, None)
            if path.is_file():
                journal.touch(path)
                path.unlink()
                _drop_pycache(path)
            if rel:
                _restore(claude_home, rel, path, journal)
            _prune(path.parent, claude_home)
    except BaseException:
        journal.rollback()
        raise
    backups = {d: r for d, r in backups.items() if d in files}
    m = Manifest(VERSION, list(plan.parts), dict(sorted(files.items())), list(prev.hooks), backups)
    return m, journal


def apply(plan: Plan, claude_home: Path, on_conflict: Literal["skip", "replace"], stamp: str) -> Manifest:
    return apply_with_journal(plan, claude_home, on_conflict, stamp)[0]


def _restore(claude_home: Path, rel: str, path: Path, journal: Journal) -> bool:
    bpath = target(claude_home, rel)
    if not bpath.is_file() or path.exists():
        return False
    journal.touch(bpath)
    journal.touch(path)
    journal.mkdirs(path.parent)
    _write_file(path, bpath.read_bytes())
    bpath.unlink()
    _prune(bpath.parent, claude_home)
    return True


def uninstall(claude_home: Path, manifest: Manifest) -> UninstallReport:
    report = UninstallReport()
    journal = Journal()
    try:
        for dest, sha in sorted(manifest.files.items()):
            path = target(claude_home, dest)
            if path.is_file():
                if sha256(path.read_bytes()) != sha:
                    report.kept_modified.append(dest)
                    continue
                journal.touch(path)
                path.unlink()
                _drop_pycache(path)
            rel = manifest.backups.get(dest)
            if rel and _restore(claude_home, rel, path, journal):
                report.restored.append(dest)
            elif not path.exists():
                report.removed.append(dest)
            _prune(path.parent, claude_home)
    except BaseException:
        journal.rollback()
        raise
    return report
