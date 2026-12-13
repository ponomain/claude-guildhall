"""Reading, merging and writing the user-level Claude Code `settings.json`.

Decisions:
- The only source of hook entries is `common/settings.example.json` (`hooks_from_example`). The part
  of an entry follows from its script name (SCRIPT_PARTS); an unknown script raises, so a new hook
  in the example cannot be installed under the wrong part.
- Identity of a hook ("already connected"): event + matcher + script path + arguments. The Python
  path is not part of it, so a manual install with another python.exe is not duplicated. Paths are
  compared with `\\` -> `/`, repeated slashes collapsed and case folded (Windows).
- `merge` never edits or reorders existing entries; it appends one group per new entry. `remove`
  deletes only hooks whose event, matcher and exact command are listed, then drops groups it
  emptied, then empty event arrays, then an empty `hooks` object.
- Unexpected shapes (`hooks` not an object, an event not a list, ...) raise SettingsError before any
  change. `load` accepts a UTF-8 byte-order mark; `write_atomic` writes UTF-8 without one via a
  temp file in the same folder and `os.replace`, and refuses a settings file that is a link.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from .render import render

SCRIPT_PARTS = {"agent_log.py": "logging", "github_guard.py": "guard", "explain_guard.py": "guard",
                "usage_report.py": "tokens"}

_WORD = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')


class SettingsError(ValueError):
    """settings.json (or the example) is unreadable or has an unexpected shape."""


@dataclass(frozen=True)
class HookEntry:
    part: str
    event: str
    matcher: str | None
    command: str
    timeout: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "HookEntry":
        try:
            entry = cls(str(data["part"]), str(data["event"]),
                        None if data.get("matcher") is None else str(data["matcher"]),
                        str(data["command"]), int(data["timeout"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise SettingsError(f"bad hook record ({type(exc).__name__})") from None
        return entry


def _words(command: str) -> list[str]:
    return [next(g for g in m.groups() if g is not None) for m in _WORD.finditer(command)]


def _norm_path(path: str) -> str:
    return re.sub(r"/+", "/", path.replace("\\", "/")).casefold()


def _script_and_args(command: str) -> tuple[str, tuple[str, ...]] | None:
    words = _words(command)
    for i, word in enumerate(words):
        if word.lower().endswith(".py"):
            return _norm_path(word), tuple(words[i + 1:])
    return None


def script_path(command: str) -> str | None:
    """Normalized path of the first `.py` word in a hook command (forward slashes, case folded)."""
    found = _script_and_args(command)
    return found[0] if found else None


def norm_path(path: str) -> str:
    return _norm_path(path)


def script_name(command: str) -> str | None:
    found = script_path(command)
    return found.rsplit("/", 1)[-1] if found else None


def _norm_matcher(matcher) -> str:
    return matcher or ""


def _identity(event: str, matcher, command: str):
    found = _script_and_args(command)
    if found is None:
        return (event, _norm_matcher(matcher), "cmd", command.strip())
    return (event, _norm_matcher(matcher), "py", found)


def check_shape(data) -> None:
    if not isinstance(data, dict):
        raise SettingsError("settings.json must hold a JSON object")
    hooks = data.get("hooks")
    if hooks is None:
        return
    if not isinstance(hooks, dict):
        raise SettingsError("`hooks` must be a JSON object")
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            raise SettingsError(f"hooks.{event} must be a list")
        for group in groups:
            if not isinstance(group, dict):
                raise SettingsError(f"hooks.{event} holds a non-object entry")
            if "matcher" in group and not isinstance(group["matcher"], (str, type(None))):
                raise SettingsError(f"hooks.{event}: matcher must be a string")
            inner = group.get("hooks", [])
            if not isinstance(inner, list) or not all(isinstance(h, dict) for h in inner):
                raise SettingsError(f"hooks.{event}: `hooks` must be a list of objects")
            for hook in inner:
                if "command" in hook and not isinstance(hook["command"], str):
                    raise SettingsError(f"hooks.{event}: command must be a string")


def load(path: Path) -> dict:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise SettingsError(f"cannot read {path.name} ({type(exc).__name__})") from None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SettingsError(f"{path.name} is not valid UTF-8 JSON ({type(exc).__name__})") from None
    check_shape(data)
    return data


def hooks_from_example(example: dict, parts: set[str], tokens: dict[str, str]) -> list[HookEntry]:
    check_shape(example)
    subst = {k: v for k, v in tokens.items() if k in ("<PY>", "<HOOKS_DIR>")}
    entries: list[HookEntry] = []
    for event, groups in example.get("hooks", {}).items():
        for group in groups:
            matcher = group.get("matcher")
            for hook in group.get("hooks", []):
                if hook.get("type") != "command" or not isinstance(hook.get("command"), str):
                    raise SettingsError(f"example hook under {event} is not a command hook")
                name = script_name(hook["command"])
                part = SCRIPT_PARTS.get(name or "")
                if part is None:
                    raise SettingsError(f"example hook under {event} runs an unknown script: {name}")
                if part not in parts:
                    continue
                command = render(hook["command"], subst, set())
                entries.append(HookEntry(part, event, matcher, command, int(hook.get("timeout", 10))))
    return entries


def merge(settings: dict, entries: list[HookEntry]) -> tuple[dict, list[HookEntry], list[HookEntry]]:
    check_shape(settings)
    out = copy.deepcopy(settings)
    hooks = out.setdefault("hooks", {})
    present: dict[tuple, dict] = {}
    for event, groups in hooks.items():
        for group in groups:
            for hook in group.get("hooks", []):
                if isinstance(hook.get("command"), str):
                    present.setdefault(_identity(event, group.get("matcher"), hook["command"]), hook)
    added: list[HookEntry] = []
    already: list[HookEntry] = []
    for entry in entries:
        key = _identity(entry.event, entry.matcher, entry.command)
        found = present.get(key)
        if found is not None:
            timeout = found.get("timeout", entry.timeout)
            already.append(HookEntry(entry.part, entry.event, entry.matcher, found["command"],
                                     timeout if isinstance(timeout, int) else entry.timeout))
            continue
        hook = {"type": "command", "command": entry.command, "timeout": entry.timeout}
        group = {"hooks": [hook]} if entry.matcher is None else {"matcher": entry.matcher, "hooks": [hook]}
        hooks.setdefault(entry.event, []).append(group)
        present[key] = hook
        added.append(entry)
    if not hooks and "hooks" not in settings:
        del out["hooks"]
    return out, added, already


def remove(settings: dict, entries: list[HookEntry]) -> dict:
    check_shape(settings)
    out = copy.deepcopy(settings)
    hooks = out.get("hooks")
    if not hooks:
        return out
    targets = {(e.event, _norm_matcher(e.matcher), e.command) for e in entries}
    for event in list(hooks):
        kept_groups = []
        for group in hooks[event]:
            inner = group.get("hooks", [])
            kept = [h for h in inner if (event, _norm_matcher(group.get("matcher")), h.get("command")) not in targets]
            if inner and not kept:
                continue  # a group this removal emptied
            if len(kept) != len(inner):
                group["hooks"] = kept
            kept_groups.append(group)
        if kept_groups:
            hooks[event] = kept_groups
        else:
            del hooks[event]
    if not hooks:
        del out["hooks"]
    return out


def is_link(path: Path) -> bool:
    try:
        return path.is_symlink() or os.path.isjunction(path)
    except OSError:
        return True


def backup(path: Path, stamp: str) -> Path:
    target = path.with_name(f"{path.name}.{stamp}.bak")
    n = 1
    while target.exists():
        target = path.with_name(f"{path.name}.{stamp}-{n}.bak")
        n += 1
    shutil.copy2(path, target)
    return target


def dumps(data: dict) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_bytes_atomic(path: Path, raw: bytes) -> None:
    if is_link(path):
        raise SettingsError(f"{path.name} is a symlink or junction; refusing to replace it")
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_atomic(path: Path, data: dict) -> None:
    check_shape(data)
    write_bytes_atomic(path, dumps(data))
