"""Reading, merging and writing the user-level Claude Code `settings.json`.

Decisions:
- Hooks use the exec form: `command` is the python.exe path, `args` the argument list. Claude Code
  spawns it without a shell (needs Claude Code 2.1.139+, which added `args`), so the hooks also run
  where shell-form commands would go through PowerShell. A hook without `args` is shell form; the
  words of its `command` are read with simple quote rules, only to recognise our older entries.
- The only source of hook entries is `common/settings.example.json` (`hooks_from_example`), which
  must be exec form. Tokens are substituted as plain strings (no quoting needed; control characters
  are refused). The part of an entry follows from its script name (SCRIPT_PARTS); an unknown script
  raises, so a new hook in the example cannot be installed under the wrong part.
- Identity of a hook ("already connected"): event + matcher + script path + arguments, in either
  form. The Python path is not part of it, so a manual install with another python.exe is not
  duplicated. Paths are compared with `\\` -> `/`, repeated slashes collapsed and case folded.
- `merge` appends one group per new entry. An existing exec-form entry with the same identity counts
  as connected. A shell-form one is ours from an older install or the older manual docs: the first
  is converted in place (installer's python.exe and args; matcher, timeout and other keys kept), any
  further shell-form copy is dropped. Nothing else is edited or reordered.
- `onFailure` (Claude Code 2.1.295+; "block" makes a hook that cannot start, crashes, times out or
  prints invalid output block the call instead of letting it through): copied from the example into
  new entries; `apply_on_failure` adds it to already-connected ones that lack it and reports, but
  never changes, a different value the user set. `hooks_from_example(..., on_failure=False)` drops it.
  It is not part of a hook's identity, so `remove` and `stale_entries` ignore it.
- `remove` deletes hooks whose event, matcher and whole word list (python, script, arguments;
  normalized) match a listed entry, in either form, then drops groups it emptied, then empty event
  arrays, then an empty `hooks` object.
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
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SCRIPT_PARTS = {"agent_log.py": "logging", "github_guard.py": "guard", "explain_guard.py": "guard",
                "usage_report.py": "tokens"}
# Hook tokens of the example; the other render tokens never appear in settings.json.
HOOK_TOKENS = ("<PY>", "<HOOKS_DIR>")

_WORD = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')


class SettingsError(ValueError):
    """settings.json (or the example) is unreadable or has an unexpected shape."""


def _str_list(value) -> bool:
    return isinstance(value, (list, tuple)) and all(isinstance(x, str) for x in value)


@dataclass(frozen=True)
class HookEntry:
    """One hook. `args` None = shell form (only in manifests of older installs); else exec form."""

    part: str
    event: str
    matcher: str | None
    command: str
    timeout: int
    args: tuple[str, ...] | None = None
    # Value of the hook's `onFailure` key as the example asks for it (None = leave the key out).
    # Not part of a hook's identity or of the manifest record.
    on_failure: str | None = field(default=None, compare=False)

    def words(self) -> list[str]:
        return hook_words(self.command, self.args) or []

    def shown(self) -> str:
        """Readable one-line form for the plan output."""
        return self.command if self.args is None else subprocess.list2cmdline([self.command, *self.args])

    def to_dict(self) -> dict:
        record = {"part": self.part, "event": self.event, "matcher": self.matcher, "command": self.command}
        if self.args is not None:
            record["args"] = list(self.args)
        record["timeout"] = self.timeout
        return record

    @classmethod
    def from_dict(cls, data: dict) -> "HookEntry":
        try:
            args = data.get("args")
            if args is not None and not _str_list(args):
                raise TypeError("args")
            entry = cls(str(data["part"]), str(data["event"]),
                        None if data.get("matcher") is None else str(data["matcher"]),
                        str(data["command"]), int(data["timeout"]), None if args is None else tuple(args))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SettingsError(f"bad hook record ({type(exc).__name__})") from None
        return entry


def _words(command: str) -> list[str]:
    return [next(g for g in m.groups() if g is not None) for m in _WORD.finditer(command)]


def hook_words(command, args=None) -> list[str] | None:
    """Program and arguments of a hook: exec form as given, shell form split into words.
    None if the hook has no usable command (not a string, or `args` not a list of strings)."""
    if not isinstance(command, str):
        return None
    if args is None:
        return _words(command)
    return [command, *args] if _str_list(args) else None


def _hook_words(hook: dict) -> list[str] | None:
    return hook_words(hook.get("command"), hook.get("args") if "args" in hook else None)


def _is_exec(hook: dict) -> bool:
    return "args" in hook


def _norm_path(path: str) -> str:
    return re.sub(r"/+", "/", path.replace("\\", "/")).casefold()


def _script_and_args(words: list[str] | None) -> tuple[str, tuple[str, ...]] | None:
    for i, word in enumerate(words or []):
        if word.lower().endswith(".py"):
            return _norm_path(word), tuple(words[i + 1:])
    return None


def script_path(words: list[str] | None) -> str | None:
    """Normalized path of the first `.py` word of a hook (forward slashes, case folded)."""
    found = _script_and_args(words)
    return found[0] if found else None


def norm_path(path: str) -> str:
    return _norm_path(path)


def script_name(words: list[str] | None) -> str | None:
    found = script_path(words)
    return found.rsplit("/", 1)[-1] if found else None


def _norm_matcher(matcher) -> str:
    return matcher or ""


def _identity(event: str, matcher, words: list[str] | None):
    found = _script_and_args(words)
    if found is None:
        return (event, _norm_matcher(matcher), "cmd", tuple(words or ()))
    return (event, _norm_matcher(matcher), "py", found)


def _exact(event: str, matcher, words: list[str] | None):
    """Key for `remove`: the whole word list, normalized, so both forms of one hook match."""
    if not words:
        return None
    return (event, _norm_matcher(matcher), tuple(_norm_path(w) for w in words))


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


def _substitute(text: str, tokens: dict[str, str]) -> str:
    for token in HOOK_TOKENS:
        if token in tokens:
            text = text.replace(token, tokens[token])
    return text


def hooks_from_example(example: dict, parts: set[str], tokens: dict[str, str],
                       on_failure: bool = True) -> list[HookEntry]:
    """Entries of the selected parts. `on_failure=False` drops the example's `onFailure` values
    (Claude Code too old for the key, or its version unknown)."""
    check_shape(example)
    subst = {k: v for k, v in tokens.items() if k in HOOK_TOKENS}
    for value in subst.values():
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise SettingsError("a hook path contains a control character")
    entries: list[HookEntry] = []
    for event, groups in example.get("hooks", {}).items():
        for group in groups:
            matcher = group.get("matcher")
            for hook in group.get("hooks", []):
                if (hook.get("type") != "command" or not isinstance(hook.get("command"), str)
                        or not isinstance(hook.get("args"), list) or not _str_list(hook["args"])):
                    raise SettingsError(f"example hook under {event} is not an exec-form command hook "
                                        "(`command` string and `args` list of strings)")
                name = script_name(_hook_words(hook))
                part = SCRIPT_PARTS.get(name or "")
                if part is None:
                    raise SettingsError(f"example hook under {event} runs an unknown script: {name}")
                if part not in parts:
                    continue
                failure = hook.get("onFailure")
                if failure is not None and not isinstance(failure, str):
                    raise SettingsError(f"example hook under {event}: onFailure must be a string")
                command = _substitute(hook["command"], subst)
                args = tuple(_substitute(a, subst) for a in hook["args"])
                entries.append(HookEntry(part, event, matcher, command, int(hook.get("timeout", 10)), args,
                                         failure if on_failure else None))
    return entries


def _timeout(hook: dict, default: int) -> int:
    value = hook.get("timeout", default)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _drop_hooks(hooks: dict, doomed: list[dict]) -> None:
    """Remove the given hook objects (by identity); drop groups and event arrays this empties."""
    ids = {id(h) for h in doomed}
    if not ids:
        return
    for event in list(hooks):
        kept_groups = []
        for group in hooks[event]:
            inner = group.get("hooks", [])
            kept = [h for h in inner if id(h) not in ids]
            if inner and not kept:
                continue
            if len(kept) != len(inner):
                group["hooks"] = kept
            kept_groups.append(group)
        if kept_groups:
            hooks[event] = kept_groups
        elif hooks[event]:
            del hooks[event]


def merge(settings: dict, entries: list[HookEntry]
          ) -> tuple[dict, list[HookEntry], list[HookEntry], list[HookEntry]]:
    """Returns (new settings, added, already connected, upgraded from shell form)."""
    check_shape(settings)
    out = copy.deepcopy(settings)
    hooks = out.setdefault("hooks", {})
    added: list[HookEntry] = []
    already: list[HookEntry] = []
    upgraded: list[HookEntry] = []
    for entry in entries:
        matches = matching_hooks(out, entry)
        exec_hooks = [h for h in matches if _is_exec(h)]
        shell_hooks = [h for h in matches if not _is_exec(h)]
        if exec_hooks:
            found = exec_hooks[0]
            record = HookEntry(entry.part, entry.event, entry.matcher, found["command"],
                               _timeout(found, entry.timeout), tuple(found["args"]))
            _drop_hooks(hooks, shell_hooks)
            (upgraded if shell_hooks else already).append(record)
        elif shell_hooks:
            found = shell_hooks[0]
            found["command"] = entry.command
            found["args"] = list(entry.args or ())
            _drop_hooks(hooks, shell_hooks[1:])
            upgraded.append(HookEntry(entry.part, entry.event, entry.matcher, entry.command,
                                      _timeout(found, entry.timeout), entry.args))
        else:
            hook = {"type": "command", "command": entry.command}
            if entry.args is not None:
                hook["args"] = list(entry.args)
            hook["timeout"] = entry.timeout
            if entry.on_failure is not None:
                hook["onFailure"] = entry.on_failure
            group = {"hooks": [hook]} if entry.matcher is None else {"matcher": entry.matcher, "hooks": [hook]}
            hooks.setdefault(entry.event, []).append(group)
            added.append(entry)
    if not hooks and "hooks" not in settings:
        del out["hooks"]
    return out, added, already, upgraded


def matching_hooks(settings: dict, entry: HookEntry) -> list[dict]:
    """Hook objects in `settings` with the identity of `entry` (either form), in file order."""
    key = _identity(entry.event, entry.matcher, entry.words())
    return [hook for group in settings.get("hooks", {}).get(entry.event, []) for hook in group.get("hooks", [])
            if _identity(entry.event, group.get("matcher"), _hook_words(hook)) == key]


def apply_on_failure(settings: dict, entries: list[HookEntry]
                     ) -> tuple[dict, list[HookEntry], list[tuple[HookEntry, object]]]:
    """Add `onFailure` to already-present hooks of entries that ask for it.

    Returns (new settings, entries whose hooks got the key, (entry, value) for hooks that already
    hold another value: the user's own choice, kept and reported, never changed)."""
    check_shape(settings)
    out = copy.deepcopy(settings)
    added: list[HookEntry] = []
    kept: list[tuple[HookEntry, object]] = []
    for entry in entries:
        if entry.on_failure is None:
            continue
        changed = False
        for hook in matching_hooks(out, entry):
            if "onFailure" not in hook:
                hook["onFailure"] = entry.on_failure
                changed = True
            elif hook["onFailure"] != entry.on_failure:
                kept.append((entry, hook["onFailure"]))
        if changed:
            added.append(entry)
    return out, added, kept


def stale_entries(recorded: list[HookEntry], desired: list[HookEntry]) -> list[HookEntry]:
    """Manifest entries no desired entry covers (dropped part, other python.exe or hooks folder).
    An old shell-form record of a desired hook is not stale: `merge` upgrades it in place."""
    keys = {_exact(e.event, e.matcher, e.words()) for e in desired}
    return [h for h in recorded if _exact(h.event, h.matcher, h.words()) not in keys]


def remove(settings: dict, entries: list[HookEntry]) -> dict:
    check_shape(settings)
    out = copy.deepcopy(settings)
    hooks = out.get("hooks")
    if not hooks:
        return out
    targets = {_exact(e.event, e.matcher, e.words()) for e in entries} - {None}
    doomed = [hook for event, groups in hooks.items() for group in groups for hook in group.get("hooks", [])
              if _exact(event, group.get("matcher"), _hook_words(hook)) in targets]
    _drop_hooks(hooks, doomed)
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
