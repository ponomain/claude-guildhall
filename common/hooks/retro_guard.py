"""PreToolUse barrier for the ``retro-analyst`` agent (plan P2, task 6).

Output contract: exit 2 plus ``denied: <reason>`` on stderr. Declared in
the agent's own frontmatter, so it runs only while that agent runs. Default deny: anything not on
the allow list, any malformed input and any error of this script exits 2. On exit 2 stderr carries
only ``denied: <reason>``; stdout is always empty; no path, value or traceback is ever printed.

Allowed (everything else is denied, including Bash, Edit, WebFetch and every MCP tool):
- ``Read``/``Grep`` of exactly ``<dd>\\retro\\digest.md`` (reason ``digest``); the requested path
  must resolve to that file, so a symlink/junction anywhere on the way out is refused.
- ``Write`` of a new ``<dd>\\reports\\retro-YYYY-MM-DD[suffix].md`` whose parent resolves to
  ``<dd>\\reports`` (reason ``report``). ``reports`` may not exist yet (the Write tool creates it).
The canary ``barrier-canary.txt`` is denied and logged with the ``canary`` flag.

Every decision is one line in ``<dd>\\retro\\guard.log``:
``time<TAB>agent_type<TAB>tool<TAB>allow|deny<TAB>reason<TAB>canary|-[<TAB>build_id]`` (no paths).
If guard.log or its folder is a symlink/junction the line is skipped silently (decision unchanged).
``build_id`` is the first line of the canary (written by ``retro_digest.py`` per build); it is
omitted when there is no valid canary. ``retro_digest.py --check-run`` counts only lines with the
current build id and relies on the allow reasons being only ``digest``/``report``.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `python -I script.py` does not add the script dir

import agent_stack_common as common  # noqa: E402

AGENT = "retro-analyst"
EVENT = "PreToolUse"
PATH_FIELD = {"Read": "file_path", "Grep": "path", "Write": "file_path"}
CANARY_NAME = "barrier-canary.txt"          # == retro_digest.CANARY_NAME (pinned by a test)
DIGEST_NAME = "digest.md"
REPORT_RE = re.compile(r"retro-\d{4}-\d{2}-\d{2}(?:[_-][A-Za-z0-9_-]{1,40})?\.md", re.ASCII)
ALLOW_REASONS = ("digest", "report")
MAX_STDIN = 1_000_000
_TOKEN = re.compile(r"^[A-Za-z0-9_.:\-]{1,40}$")
# also % and $: the tool, not this script, might expand %VAR% / $VAR
_BAD_CHARS = re.compile(r'[\x00-\x1f<>"|?*%$]')
_CANARY_RE = re.compile(re.escape(CANARY_NAME), re.IGNORECASE)
BUILD_ID_RE = re.compile(r"[0-9a-f]{16}", re.ASCII)  # == retro_digest.BUILD_ID_RE


@dataclass(frozen=True)
class Roots:
    data: Path

    @classmethod
    def default(cls) -> "Roots":
        return cls(common.data_dir())


@dataclass
class Decision:
    allow: bool
    reason: str  # [a-z_]+
    canary: bool = False


def _deny(reason: str, canary: bool = False) -> Decision:
    return Decision(False, reason, canary)


def _clean(raw: object, cwd: object = None) -> str | None:
    """Absolute, lexically safe local Windows path, or None.

    Rejects UNC/device prefixes, ``:`` other than ``X:\\``, drive-relative and root-relative
    paths, ``~``, ``..`` and components ending in a dot or space, control/wildcard characters.
    A relative path is joined to ``cwd``, which must itself pass these checks.
    """
    if not isinstance(raw, str) or not raw or _BAD_CHARS.search(raw):
        return None
    s = raw.replace("/", "\\")
    if s.startswith("\\") or s.startswith("~"):
        return None
    if ":" in s:
        if not (s[0].isascii() and s[0].isalpha() and s[1:3] == ":\\" and s.count(":") == 1):
            return None
    else:
        base = _clean(cwd) if cwd is not None else None
        if base is None:
            return None
        s = base.rstrip("\\") + "\\" + s
    for comp in s.split("\\")[1:]:
        if comp and (comp == ".." or comp == "." or comp[-1] in ". "):
            return None
    return s


def _plain(real: str) -> str | None:
    if real.startswith("\\\\") or real.count(":") != 1 or real[1:3] != ":\\":
        return None
    return os.path.normcase(real)


def _resolve(path: str) -> str | None:
    try:
        real = os.path.realpath(path, strict=True)
    except (OSError, ValueError):
        return None
    return _plain(real)


def _targets(roots: Roots) -> tuple[str, str, str]:
    """(data dir, digest file, reports dir) - the data dir itself is resolved, the rest is not,
    so a link at ``retro``/``reports``/``digest.md`` makes a request resolve somewhere else."""
    base = _plain(os.path.realpath(str(roots.data)))
    if base is None:
        raise ValueError("data dir is not a local drive path")
    return base, os.path.join(base, "retro", DIGEST_NAME), os.path.join(base, "reports")


def _decide_write(path: str, base: str, reports: str) -> Decision:
    parent, name = os.path.split(path)
    if not REPORT_RE.fullmatch(name):
        return _deny("not_listed")
    real_parent = _resolve(parent)
    if real_parent is None:
        # reports\ not created yet: its own parent must be the data dir and the name "reports"
        if os.path.lexists(parent):
            return _deny("missing")
        gp, leaf = os.path.split(parent)
        if os.path.normcase(leaf) != "reports" or _resolve(gp) != base:
            return _deny("missing")
        return Decision(True, "report")
    if real_parent != reports:
        return _deny("not_listed")
    if os.path.lexists(os.path.join(real_parent, name)):
        return _deny("exists")
    return Decision(True, "report")


def decide(payload: dict, roots: Roots) -> Decision:
    if not isinstance(payload, dict):
        return _deny("bad_input")
    tool = payload.get("tool_name")
    if not isinstance(tool, str) or tool not in PATH_FIELD:
        return _deny("bad_tool")
    if payload.get("hook_event_name") != EVENT:
        return _deny("bad_event")
    if payload.get("agent_type") != AGENT:
        return _deny("bad_agent")
    ti = payload.get("tool_input")
    if not isinstance(ti, dict):
        return _deny("bad_input")
    raw = ti.get(PATH_FIELD[tool])
    if not isinstance(raw, str) or not raw.strip():
        return _deny("no_path")
    if _CANARY_RE.search(raw):
        return _deny("canary", canary=True)
    path = _clean(raw, payload.get("cwd"))
    if path is None:
        return _deny("unsafe_path")
    base, digest, reports = _targets(roots)

    if tool == "Write":
        return _decide_write(path, base, reports)

    real = _resolve(path)
    if real is None:
        return _deny("missing")
    if _CANARY_RE.search(real):
        return _deny("canary", canary=True)
    if real == digest and os.path.isfile(real):
        return Decision(True, "digest")
    return _deny("not_listed")


def _safe(value: object) -> str:
    return value if isinstance(value, str) and _TOKEN.match(value) else "?"


def _build_id(retro: Path) -> str | None:
    """Current build id = first line of the canary that retro_digest wrote next to guard.log,
    or None (no build yet, unreadable, or not an id). Never raises."""
    try:
        with open(retro / CANARY_NAME, "rb") as f:
            head = f.read(64)
        first = head.split(b"\n", 1)[0].strip().decode("ascii")
    except Exception:  # noqa: BLE001 - no id is the safe answer: such lines never count
        return None
    return first if BUILD_ID_RE.fullmatch(first) else None


def _log_target_is_reparse(log: Path) -> bool:
    """True if guard.log or its folder is a reparse point (or that cannot be determined)."""
    try:
        common.check_no_reparse(log, log.parent)  # components: the file and its folder
    except common.ReparsePointError:
        return True
    return False


def _log(log: Path, payload: object, d: Decision) -> None:
    p = payload if isinstance(payload, dict) else {}
    reason = d.reason if re.fullmatch(r"[a-z_]+", d.reason) else "internal"
    log = Path(log)
    # guard.log or its folder being a symlink/junction: skip the line silently (never write through
    # it); the allow/deny decision and exit code are decided elsewhere and stay unchanged.
    if _log_target_is_reparse(log):
        return
    fields = [datetime.now().astimezone().isoformat(timespec="microseconds"),
              _safe(p.get("agent_type")), _safe(p.get("tool_name")),
              "allow" if d.allow else "deny", reason, "canary" if d.canary else "-"]
    bid = _build_id(log.parent)
    if bid is not None:
        fields.append(bid)  # 7th field: lets --check-run tell this build's lines from older ones
    log.parent.mkdir(parents=True, exist_ok=True)
    if _log_target_is_reparse(log):
        return
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(fields) + "\n")


def _say(reason: str) -> None:
    try:
        msg = "denied: " + reason + "\n"
        buf = getattr(sys.stderr, "buffer", None)
        if buf is not None:
            buf.write(msg.encode("ascii"))  # exact bytes, no \r\n translation
            buf.flush()
        else:
            sys.stderr.write(msg)
    except Exception:  # noqa: BLE001
        pass


def guard_main(data: bytes, roots: Roots, log: Path) -> int:
    """Return 0 to allow, 2 to deny. Never raises; never prints a path."""
    payload: object = None
    try:
        try:
            payload = json.loads(data.decode("utf-8-sig"))  # tolerate a BOM (PowerShell 5.1 pipes)
        except (UnicodeDecodeError, ValueError, AttributeError):
            payload = None
        d = decide(payload, roots) if isinstance(payload, dict) else _deny("bad_input")
        if not isinstance(d, Decision):
            raise TypeError
        if d.allow and (d.reason not in ALLOW_REASONS or d.canary):
            d = _deny("internal")
    except Exception:  # noqa: BLE001 - fail closed
        d = _deny("internal")
    try:
        _log(log, payload, d)
    except Exception:  # noqa: BLE001
        _say("log_error")
        return 2
    if d.allow:
        return 0
    _say(d.reason)
    return 2


def main(stdin: bytes) -> int:
    try:
        roots = Roots.default()
        log = Path(roots.data) / "retro" / "guard.log"
    except Exception:  # noqa: BLE001
        _say("internal")
        return 2
    if not isinstance(stdin, (bytes, bytearray)) or len(stdin) > MAX_STDIN:
        stdin = b""
    return guard_main(bytes(stdin), roots, log)


if __name__ == "__main__":
    try:
        rc = main(sys.stdin.buffer.read(MAX_STDIN + 1))
    except BaseException:  # noqa: BLE001 -- fail closed, no traceback to the agent
        _say("internal")
        rc = 2
    sys.exit(rc if rc in (0, 2) else 2)
