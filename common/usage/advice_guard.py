"""PreToolUse barrier for the ``token-analyst`` agent (token-review spec 8a; agent-stack P4 task 5a).

Declared in the agent's own frontmatter (``matcher: Read|Grep|Write``,
``onFailure: block``), so it only runs while that agent runs. Default deny:
anything not on the allow list, any malformed input and any error of this
script exits 2. On exit 2 stderr carries only ``denied: <reason>`` -- the
hook's stderr is shown to the agent, so no path, value or traceback may
appear there.

``<dd>`` is the agent-stack data dir, resolved by ``agent_stack_common.data_dir()`` exactly as
the hooks resolve it; ``<home>`` is the user's home folder. Allowed (everything else is denied):
- ``Read`` of any plain file directly in ``<dd>\\usage\\advice`` (digest, decisions, own reports);
- ``Read`` of ``<home>\\.claude\\CLAUDE.md`` and ``<home>\\.claude\\commands\\*.md`` (no agent
  definition is readable);
- ``Grep`` of one of those files, or of the advice folder itself when every entry in it is a plain
  readable file (no subfolder, link or canary);
- ``Write`` of a new ``<YYYY-MM-DD_HHMM>.md`` directly in ``<dd>\\usage\\advice`` (which must exist).
Each allowed folder is compared after resolving the request, so a symlink/junction anywhere on
the way makes the request resolve elsewhere and be denied.

The canary ``<dd>\\usage\\barrier-canary.txt`` is denied by name (any spelling, any folder) and
logged with the ``canary`` flag. It is created by this script, never shipped: ``--ensure-canary``
at setup, and lazily on every hook run (a failure there never changes a decision). It sits
outside the advice folder, so an agent without this barrier reads its text instead of a deny.

Every decision is one line in ``<dd>\\usage\\advice\\guard.log``:
``time<TAB>agent_type<TAB>tool<TAB>allow|deny<TAB>reason<TAB>canary|-``.
No path or argument is logged; ``agent_type``/``tool`` only if they look like
a plain token, else ``?``. If the log, its folder or any folder up to ``<dd>`` is a reparse
point, nothing is written and the call is denied (``log_error``).

Needs ``agent_stack_common`` (sibling ``hooks`` folder or next to this script); without it every
call is denied (``no_common``) and nothing is written. Independent of ``token_digest`` /
``usage_report`` on purpose: shared constants (report-name format, log location) are duplicated
and pinned by a test; the canary name is pinned against ``commands/token-review.md``.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent


def _import_common():
    """agent_stack_common from the sibling hooks folder (repo / install layout) or next to us."""
    for d in (SCRIPT_DIR.parent / "hooks", SCRIPT_DIR):
        if (d / "agent_stack_common.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))  # -I drops the script dir from sys.path
            break
    try:
        import agent_stack_common as mod
        return mod
    except Exception:  # noqa: BLE001 - every caller fails closed when it is missing
        return None


common = _import_common()

AGENT = "token-analyst"
EVENT = "PreToolUse"
# Field names confirmed by the hook probe (plan task 3).
PATH_FIELD = {"Read": "file_path", "Grep": "path", "Write": "file_path"}
CANARY_NAME = "barrier-canary.txt"          # named in commands/token-review.md (test-pinned)
CANARY_TEXT = (b"agent-stack barrier canary. An agent that can read this file is running "
               b"WITHOUT its hook barrier.\n")
REPORT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{4}\.md$")  # report "<YYYY-MM-DD_HHMM>.md"
MAX_STDIN = 1_000_000
_TOKEN = re.compile(r"^[A-Za-z0-9_.:\-]{1,40}$")  # mirrors usage_report.TOKEN_RE
# also % and $: the tool, not this script, might expand %VAR% / $VAR (none of the listed paths use them)
_BAD_CHARS = re.compile(r'[\x00-\x1f<>"|?*%$]')
_CANARY_RE = re.compile(re.escape(CANARY_NAME), re.IGNORECASE)


class NoCommon(RuntimeError):
    """agent_stack_common could not be imported: the data dir and link checks are unknown."""


@dataclass(frozen=True)
class Roots:
    data: Path   # agent-stack data dir
    home: Path   # user's home folder

    @classmethod
    def default(cls) -> "Roots":
        if common is None:
            raise NoCommon
        return cls(common.data_dir(), Path.home())


def advice_dir(roots: Roots) -> Path:
    return Path(roots.data) / "usage" / "advice"


def canary_path(roots: Roots) -> Path:
    return Path(roots.data) / "usage" / CANARY_NAME


@dataclass
class Decision:
    allow: bool
    reason: str  # [a-z_]+
    canary: bool = False


def _deny(reason: str, canary: bool = False) -> Decision:
    return Decision(False, reason, canary)


def _clean(raw: object, cwd: object = None) -> str | None:
    """Return an absolute, lexically safe Windows path, or None.

    Rejects (before any filesystem access): UNC/device prefixes, ``:`` other
    than ``X:\\``, drive-relative ``X:name`` and root-relative ``\\name``,
    ``..`` and any component ending in a dot or space (Win32 strips those),
    control and wildcard characters. A relative path is joined to ``cwd``,
    which must itself pass these checks.
    """
    if not isinstance(raw, str) or not raw or _BAD_CHARS.search(raw):
        return None
    s = raw.replace("/", "\\")
    if s.startswith("\\"):
        return None  # UNC, \\?\, \\.\, or root-relative
    if s.startswith("~"):
        return None  # the tool may expand "~" to the home folder; never check "<cwd>\~" instead
    if ":" in s:
        if not (s[0].isascii() and s[0].isalpha() and s[1:3] == ":\\" and s.count(":") == 1):
            return None
    else:
        base = _clean(cwd) if cwd is not None else None
        if base is None:
            return None
        s = base.rstrip("\\") + "\\" + s
    for comp in s.split("\\")[1:]:
        if comp and (comp == ".." or comp[-1] in ". "):
            return None
    return s


def _resolve(path: str) -> str | None:
    try:
        real = os.path.realpath(path, strict=True)
    except (OSError, ValueError):
        return None
    return _norm_checked(real)


def _norm_checked(real: str) -> str | None:
    # A resolved path must still be a plain local drive path.
    if real.startswith("\\\\") or real.count(":") != 1 or real[1:3] != ":\\":
        return None
    return os.path.normcase(real)


class _Lists:
    def __init__(self, roots: Roots):
        def root(p: Path) -> str:
            real = _norm_checked(os.path.realpath(str(p)))
            if real is None:
                raise ValueError("root is not a local drive path")
            return real

        j = os.path.join
        data, home = root(roots.data), root(roots.home)
        hc = j(home, ".claude")
        self.advice = j(data, "usage", "advice")  # unresolved below the data dir on purpose
        # directory -> allowed names (normcased); "*.md" = any single .md name, "*" = any name
        self.read: dict[str, tuple[str, ...]] = {
            self.advice: ("*",),
            hc: ("claude.md",),
            j(hc, "commands"): ("*.md",),
        }
        self.grep_dirs = {self.advice}

    def readable(self, real: str) -> bool:
        parent, name = os.path.split(real)
        if not name:
            return False
        allowed = self.read.get(parent, ())
        return "*" in allowed or name in allowed or ("*.md" in allowed and name.endswith(".md"))

    def grep_dir_ok(self, real: str) -> bool:
        """Grep searches a folder recursively, so a folder is allowed only if everything in it
        is a plain file that Read would allow: no subfolder, junction, link or canary."""
        try:
            with os.scandir(real) as it:
                for e in it:
                    if e.is_symlink() or e.is_junction() or not e.is_file(follow_symlinks=False):
                        return False
                    full = os.path.normcase(os.path.join(real, e.name))
                    if _CANARY_RE.search(e.name) or not self.readable(full):
                        return False
        except OSError:
            return False
        return True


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
    lists = _Lists(roots)

    if tool == "Write":
        parent, name = os.path.split(path)
        if not REPORT_RE.match(name):
            return _deny("not_listed")
        real_parent = _resolve(parent)
        if real_parent is None:
            return _deny("missing")
        if real_parent != lists.advice:
            return _deny("not_listed")
        if os.path.lexists(os.path.join(real_parent, name)):
            return _deny("exists")
        return Decision(True, "ok")

    real = _resolve(path)
    if real is None:
        return _deny("missing")
    if _CANARY_RE.search(real):
        return _deny("canary", canary=True)
    if tool == "Grep" and real in lists.grep_dirs and os.path.isdir(real):
        return Decision(True, "ok") if lists.grep_dir_ok(real) else _deny("not_listed")
    if os.path.isfile(real) and lists.readable(real):
        return Decision(True, "ok")
    return _deny("not_listed")


def ensure_canary(data: Path) -> bool:
    """Create ``<data>\\usage\\barrier-canary.txt`` if missing (never overwrite). True if a plain
    canary file exists afterwards. Refuses links on the way (checked before and after mkdir, as
    the hooks do) and non-local data dirs. Never raises."""
    if common is None:
        return False
    try:
        data = Path(data)
        if _norm_checked(os.path.abspath(data)) is None:
            return False
        canary = data / "usage" / CANARY_NAME
        common.check_no_reparse(canary, data)
        canary.parent.mkdir(parents=True, exist_ok=True)
        common.check_no_reparse(canary, data)
        try:
            fd = os.open(canary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            return os.path.isfile(canary) and not common.is_reparse_point(canary)
        with os.fdopen(fd, "wb") as f:
            f.write(CANARY_TEXT)
        return True
    except Exception:  # noqa: BLE001 - setup helper: report failure, never raise
        return False


def _safe(value: object) -> str:
    return value if isinstance(value, str) and _TOKEN.match(value) else "?"


def _log(log: Path, payload: object, d: Decision, roots: Roots) -> None:
    p = payload if isinstance(payload, dict) else {}
    fields = [datetime.now().astimezone().isoformat(timespec="microseconds"),
              _safe(p.get("agent_type")), _safe(p.get("tool_name")),
              "allow" if d.allow else "deny", d.reason if re.fullmatch(r"[a-z_]+", d.reason) else "internal",
              "canary" if d.canary else "-"]
    # Never write through a symlink/junction: the log, its folder and every folder up to the data
    # dir are checked (ReparsePointError -> caller denies with log_error). No mkdir.
    common.check_no_reparse(Path(log), Path(roots.data))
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
    except Exception:
        pass


def guard_main(data: bytes, roots: Roots, log: Path) -> int:
    """Return 0 to allow, 2 to deny. Never raises; never prints a path."""
    if common is None:  # no data dir / link checks: deny and write nothing
        _say("no_common")
        return 2
    payload: object = None
    try:
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            payload = None
        d = decide(payload, roots) if isinstance(payload, dict) else _deny("bad_input")
        if not isinstance(d, Decision):
            raise TypeError
        if d.allow and (d.reason != "ok" or d.canary):
            d = _deny("internal")
    except Exception:
        d = _deny("internal")
    try:
        _log(log, payload, d, roots)
    except Exception:
        _say("log_error")
        return 2
    if d.allow:
        return 0
    _say(d.reason)
    return 2


def main(argv: list[str]) -> int:
    if argv == []:
        mode = "hook"
    elif len(argv) == 3 and argv[0] == "--test-roots":  # tests only; hook args are fixed in the agent header
        mode = "hook"
    elif argv == ["--ensure-canary"]:  # setup step: create the canary in the data dir
        mode = "canary"
    else:
        _say("bad_args")
        return 2
    if common is None:
        _say("no_common")
        return 2
    roots = Roots(Path(argv[1]), Path(argv[2])) if len(argv) == 3 else Roots.default()
    if mode == "canary":
        if ensure_canary(roots.data):
            return 0
        _say("canary_setup")
        return 2
    ensure_canary(roots.data)  # lazy self-heal; the decision below never depends on it
    data = sys.stdin.buffer.read(MAX_STDIN + 1)
    if len(data) > MAX_STDIN:
        data = b""
    return guard_main(data, roots, advice_dir(roots) / "guard.log")


if __name__ == "__main__":
    try:
        rc = main(sys.argv[1:])
    except BaseException:  # noqa: BLE001 -- fail closed, no traceback to the agent
        _say("internal")
        rc = 2
    sys.exit(rc if rc in (0, 2) else 2)
