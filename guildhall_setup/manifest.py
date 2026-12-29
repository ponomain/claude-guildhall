"""The install manifest: `<CLAUDE_HOME>/agent-stack/install-manifest.json`.

It lists the installed parts, each file with the SHA-256 of what was written, the owned hook entries,
backups, and the answers about the skill settings and the danger card with the values they added;
update and uninstall touch only what it lists. Because uninstall deletes those files, `load` refuses
a path outside the installer's folders and a backup outside `agent-stack/backup/`.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .parts import DANGER_BAND, PART_NAMES
from .settings import HookEntry, SettingsError, dumps, write_bytes_atomic

VERSION = 1
MANIFEST = "agent-stack/install-manifest.json"
ROOTS = ("agents", "skills", "commands", "agent-stack", "jvm-backend", "local-ai")
_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_. -]*$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_CARD_JSON = f"{DANGER_BAND}/.claude-plugin/plugin.json".split("/")


class ManifestError(ValueError):
    """The manifest is unreadable or lists a path the installer would never write."""


@dataclass
class Manifest:
    version: int = VERSION
    parts: list[str] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)
    hooks: list[dict] = field(default_factory=list)
    backups: dict[str, str] = field(default_factory=dict)
    skill_limits: bool | None = None  # None: never asked
    # `owned` of settings.apply_skill_limits, plus "plugin_dir": `owned` of settings.apply_plugin_dir
    settings: dict = field(default_factory=dict)
    danger_band: bool | None = None  # None: never asked

    def hook_entries(self) -> list[HookEntry]:
        return [HookEntry.from_dict(h) for h in self.hooks]


def manifest_path(claude_home: Path) -> Path:
    return claude_home / MANIFEST


def check_dest(dest: str) -> None:
    parts = dest.split("/")
    # The card's plugin.json, installed or backed up, is the only path with a segment that starts with a dot.
    is_card_json = parts == _CARD_JSON or parts[:2] == ["agent-stack", "backup"] and parts[3:] == _CARD_JSON
    if (not dest or "\\" in dest or ":" in dest or len(parts) < 2 or parts[0] not in ROOTS
            or not all(is_card_json and p == ".claude-plugin" or _SEGMENT.match(p) and not p.endswith((".", " "))
                       for p in parts)):
        raise ManifestError(f"not an installable destination: {dest!r}")


def _check_backup(rel: str) -> None:
    check_dest(rel)
    if not rel.startswith("agent-stack/backup/"):
        raise ManifestError(f"backup outside agent-stack/backup: {rel!r}")


def validate(m: Manifest) -> None:
    if m.version != VERSION:
        raise ManifestError(f"unsupported manifest version {m.version}")
    unknown = set(m.parts) - set(PART_NAMES)
    if unknown:
        raise ManifestError(f"unknown part(s) in the manifest: {', '.join(sorted(unknown))}")
    for dest, sha in m.files.items():
        check_dest(dest)
        if not isinstance(sha, str) or not _SHA.match(sha):
            raise ManifestError(f"bad checksum for {dest}")
    for dest, rel in m.backups.items():
        check_dest(dest)
        _check_backup(rel)
    if (m.skill_limits not in (None, True, False) or not isinstance(m.settings, dict)
            or not isinstance(m.settings.get("ask", []), list)):
        raise ManifestError("bad skill settings record")
    if m.danger_band not in (None, True, False) or not isinstance(m.settings.get("plugin_dir", ""), str):
        raise ManifestError("bad danger card record")
    try:
        m.hook_entries()
    except SettingsError as exc:
        raise ManifestError(str(exc)) from None


def load(claude_home: Path) -> Manifest | None:
    path = manifest_path(claude_home)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ManifestError(f"cannot read the manifest ({type(exc).__name__})") from None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        m = Manifest(int(data["version"]), [str(p) for p in data["parts"]], dict(data["files"]),
                     list(data["hooks"]), dict(data["backups"]),
                     data.get("skill_limits"), data.get("settings", {}), data.get("danger_band"))
    except (UnicodeDecodeError, ValueError, KeyError, TypeError) as exc:
        raise ManifestError(f"the manifest is damaged ({type(exc).__name__})") from None
    validate(m)
    return m


def to_bytes(m: Manifest) -> bytes:
    validate(m)
    return dumps(asdict(m))


def save(claude_home: Path, m: Manifest) -> None:
    path = manifest_path(claude_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(path, to_bytes(m))
