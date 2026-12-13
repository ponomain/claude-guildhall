"""Shared core for agent-stack hooks: paths, kill switch, slugs, redaction, JSONL append.

Decisions (stdlib only, no hard Windows-only calls):
- redact: PEM keys, hf_, github_pat_, gh[pousr]_, sk-, AKIA, password=/:
  plus profile paths. Windows `X:\\Users\\<name>` (either slash) allows spaces/non-ASCII in <name>
  and masks up to the next separator/quote (so prose with no separator after it over-masks the
  rest of the line, capped at 64 chars: fail-safe). `/Users/<name>` and `/home/<name>` mask one
  whitespace-free segment. The path tail after the name is kept.
- project_slug: nearest ancestor with `.git` (dir or file) else cwd; `<name>-<sha1[:6]>`, name
  sanitized+lowercased to [a-z0-9._-], max 40 chars, fallback "project"; hash is over the lowercased,
  normalized absolute path (no symlink resolution), the path itself never appears in the slug.
- is_agent_generated: the prompt (leading whitespace ignored) STARTS with a known marker.
- is_excluded: roots match by path prefix on segment boundary; unreadable list => excluded.
- append_jsonl: one os.write on an append fd (Windows: FILE_APPEND_DATA handle via guarded ctypes,
  since CRT O_APPEND lost lines); shrinks the longest top-level string field (adds "truncated":
  true); never raises. log_error: JSON line in errors.log, class+where only.
- redact also masks Authorization headers (plain or JSON/dict-quoted), Cookie/Set-Cookie values (to
  end of line), URL userinfo (user:pass or a bare token), key=value secrets (see the rule comment
  for its limits), JWTs, Slack xox?- tokens and webhook URLs, GitLab glpat- and Google AIza keys;
  every rule is linear-time. Not covered: lookalike-letter keys, URL/base64-encoded secrets, a
  value on the next line.
- data_dir: AGENT_STACK_DATA is honoured only if absolute, not inside the cwd, and listed in the
  user's `~/.claude/agent-stack/data-dir.txt` (resolved, case-folded); otherwise the default folder.
  Not defended: a project `env` that overrides USERPROFILE/HOME itself (see docs/hook-schema.md).
- append_jsonl refuses (log_error, class only) when the file, its folder or any component up to the
  data dir is a reparse point (symlink/junction), checked before and after mkdir.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

ENV_DATA = "AGENT_STACK_DATA"
ENV_LOG = "AGENT_STACK_LOG"
ALLOW_FILE = "data-dir.txt"
ALLOW_MAX_BYTES = 64_000
KILL_FILE = "OFF"
EXCLUDE_FILE = "ai-log-exclude.txt"
ERROR_LOG = "errors.log"
REDACTED = "[REDACTED]"

_AGENT_MARKERS = ("<task-notification", "<side-sessions-event", "<ci-monitor-event", "<system-reminder")

_SECRET_RULES = (
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"), REDACTED),
    (re.compile(r"hf_[A-Za-z0-9]{20,}"), REDACTED),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), REDACTED),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),
    (re.compile(r"sk-[A-Za-z0-9_-]{20,}"), REDACTED),
    (re.compile(r"AKIA[0-9A-Z]{16}"), REDACTED),
    (re.compile(r"(password\s*[=:]\s*)\S+", re.IGNORECASE), r"\g<1>" + REDACTED),
    # The lookbehinds below make each candidate run start only once, so a failing match cannot be
    # retried from every character of a long run (linear time on adversarial input; pinned by a test).
    # JWT: header.payload.signature (the signature part may be empty: alg=none).
    (re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"), REDACTED),
    (re.compile(r"(?<![A-Za-z0-9-])xox[abprs]-[A-Za-z0-9-]{10,}"), REDACTED),  # Slack
    (re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}"), REDACTED),  # Google API key
    (re.compile(r"glpat-[0-9A-Za-z_-]{20,}"), REDACTED),  # GitLab personal access token
    # Slack incoming webhook: keep the host prefix, mask the T.../B.../secret path.
    (re.compile(r"(?<![A-Za-z0-9.-])(hooks\.slack\.com/services/)[^\s\"'<>]+", re.IGNORECASE),
     r"\g<1>" + REDACTED),
    # HTTP Authorization header, plain or JSON/dict-quoted (`"Authorization": "Bearer x"`): keep the
    # header name and scheme word, mask the credential.
    (re.compile(r"(?<![A-Za-z0-9])(authorization[\"']?[ \t]*[:=][ \t]*[\"']?"
                r"(?:(?:bearer|basic|token|digest)[ \t]+)?)[^\s\"',;]+", re.IGNORECASE), r"\g<1>" + REDACTED),
    # Cookie / Set-Cookie header (plain or quoted key): the whole value up to the end of the line.
    # Fail-safe: prose like "the Cookie: header ..." loses the rest of that line.
    (re.compile(r"(?<![A-Za-z0-9])((?:set-)?cookie[\"']?[ \t]*:[ \t]*)[^\r\n]+", re.IGNORECASE),
     r"\g<1>" + REDACTED),
    # URL userinfo `scheme://user:pass@host` or `scheme://token@host`: keep scheme and host. The
    # password may contain '@' (greedy up to the last '@' before the path); no '/' or whitespace
    # inside userinfo. A bare user name (`ssh://git@host`) is masked too (fail-safe).
    (re.compile(r"(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]{0,30}://)[^\s/@:\"'<>]+(?::[^\s/\"'<>]*)?@"),
     r"\g<1>" + REDACTED + "@"),
    # key=value / key: value. Keeps the key name (and an opening quote), masks the value up to
    # whitespace, quote, comma or semicolon. Limits (by design, fail-safe): a key word followed
    # by '='/':' in prose masks the next word ("token: the count" -> "token: [REDACTED] count");
    # a key with no '='/':' right after it ("the token count is 5", "password policy") is untouched;
    # a value that contains spaces is only masked up to the first space; other syntaxes such as
    # `--token abc` or `token abc` are not covered. JSON/YAML-quoted keys (`"token": "abc"`) are.
    # Known limits of ALL rules (not fixed): lookalike keys (fullwidth or Cyrillic letters, e.g.
    # "раssword=x"), URL-encoded or base64-encoded secrets, and a value on the line after its key.
    (re.compile(
        r"(?<![A-Za-z0-9])((?:api[_-]?key|apikey|token|secret|passwd|password|pwd|access[_-]?key"
        r"|client[_-]?secret)(?:[_-][A-Za-z0-9]{1,20}){0,3}[\"']?[ \t]*[=:][ \t]*[\"']?)[^\s\"',;]+",
        re.IGNORECASE), r"\g<1>" + REDACTED),
    # Windows profile: the name may contain spaces / non-ASCII; stops at a separator or quote.
    (re.compile(r"\b[A-Za-z]:[\\/]+Users[\\/]+[^\\/\"'<>|\r\n]{1,64}", re.IGNORECASE), REDACTED),
    (re.compile(r"(?<![\w.])/(?:Users|home)/[^/\\\s\"'<>|]+"), REDACTED),
)


def is_within(child: str, parent: str) -> bool:
    """True if `child` equals or lies under `parent` (both realpath'ed, normcase'd)."""
    c = os.path.normcase(os.path.realpath(child)).rstrip("\\/")
    p = os.path.normcase(os.path.realpath(parent)).rstrip("\\/")
    return c == p or c.startswith(p + os.sep)


def default_data_dir() -> Path:
    return Path.home() / ".claude" / "agent-stack"


def _path_key(path) -> str:
    return os.path.normcase(os.path.realpath(path)).rstrip("\\/").casefold()


def override_allowed(path, default: Path | None = None) -> bool:
    """True if `<default>/data-dir.txt` has a line naming `path` (resolved, case-folded).

    Lines: one absolute path each; blank lines, `#` comments and surrounding double quotes are
    ignored. A missing, unreadable or linked allow file allows nothing (fail closed)."""
    allow = Path(default if default is not None else default_data_dir()) / ALLOW_FILE
    try:
        if is_reparse_point(allow):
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


def resolve_data_dir() -> tuple[Path, str | None]:
    """(data dir, why AGENT_STACK_DATA was ignored or None).

    The override counts only if it is absolute, not inside the current working directory, and
    listed in `~/.claude/agent-stack/data-dir.txt`. A project's `.claude/settings.json` `env` block
    reaches the hooks, so without the allow file a repository could move the logs away from the
    user's exclude list and off switch; the allow file lives in the user's own folder.
    """
    default = default_data_dir()
    override = os.environ.get(ENV_DATA)
    if not override:
        return default, None
    path = Path(override).expanduser()
    if not path.is_absolute():
        return default, "not an absolute path"
    try:
        if is_within(str(path), os.getcwd()):
            return default, "inside the current folder"
    except (OSError, ValueError):
        return default, "cannot be checked"
    if not override_allowed(path, default):
        return default, f"not listed in {default / ALLOW_FILE}"
    return path, None


def data_dir() -> Path:
    """The honoured `AGENT_STACK_DATA` (see resolve_data_dir), else `~/.claude/agent-stack`."""
    return resolve_data_dir()[0]


FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class ReparsePointError(OSError):
    """A path component is a symlink/junction; the write was refused."""


def is_reparse_point(path) -> bool:
    """True for a symlink, junction or other reparse point; False if missing; True if unknowable."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True  # fail closed
    if os.path.islink(path):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def _components(path: Path, stop: Path) -> list[Path]:
    """`path` and its ancestors up to and including `stop` if `path` is under it, else path + parent.

    No realpath here: resolving would follow the very junctions this is meant to detect.
    """
    cur = Path(os.path.abspath(path))
    out = [cur]
    stop_n = os.path.normcase(os.path.abspath(stop)).rstrip("\\/")
    if not os.path.normcase(str(cur)).startswith(stop_n + os.sep):
        return [cur, cur.parent]
    while True:
        if os.path.normcase(str(cur)).rstrip("\\/") == stop_n:
            return out
        parent = cur.parent
        if parent == cur:
            return out
        cur = parent
        out.append(cur)


def check_no_reparse(path: Path, dd: Path | None = None) -> None:
    """Raise ReparsePointError if `path` or a component between it and the data dir is a reparse point."""
    dd = data_dir() if dd is None else Path(dd)
    for comp in _components(Path(path), dd):
        if is_reparse_point(comp):
            raise ReparsePointError("reparse point in path")


def logging_enabled(dd: Path) -> bool:
    if os.environ.get(ENV_LOG, "").strip().lower() == "off":
        return False
    try:
        return not (Path(dd) / KILL_FILE).exists()
    except OSError:
        return False  # cannot tell -> do not log


def _norm(path: str) -> str:
    p = os.path.abspath(path) if path else ""
    return p.replace("\\", "/").rstrip("/").lower()


def excluded_roots(dd: Path) -> list[str] | None:
    """Exclude-list entries normalized with _norm ([] when there is no list); None when the list
    exists but cannot be read (callers fail closed)."""
    try:
        raw = (Path(dd) / EXCLUDE_FILE).read_text(encoding="utf-8-sig", errors="replace")
    except FileNotFoundError:
        return []
    except OSError:
        return None
    roots = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        root = _norm(line)
        if root:
            roots.append(root)
    return roots


def folder_keys(cwd: str) -> set[str]:
    """`cwd` and every parent of it, normalized with _norm: is_excluded(dd, cwd) is True exactly
    when one of these keys equals an entry of excluded_roots(dd)."""
    target = _norm(cwd)
    keys = {target[:i] for i, ch in enumerate(target) if ch == "/" and i > 0}
    if target:
        keys.add(target)
    return keys


def is_excluded(dd: Path, cwd: str) -> bool:
    roots = excluded_roots(dd)
    if roots is None:
        return True  # list exists but unreadable: fail closed (do not log)
    target = _norm(cwd)
    return any(target == root or target.startswith(root + "/") for root in roots)


def _project_root(cwd: str) -> str:
    if not cwd:
        return ""
    start = os.path.abspath(cwd)
    current = start
    while True:
        try:
            if os.path.exists(os.path.join(current, ".git")):
                return current
        except OSError:
            pass
        parent = os.path.dirname(current)
        if parent == current:
            return start
        current = parent


def project_slug(cwd: str) -> str:
    return slug_for_root(_project_root(cwd))


def slug_for_root(root: str) -> str:
    """Slug of an already-resolved project root (no `.git` walk; the folder need not exist)."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(root.rstrip("\\/"))).lower()
    name = name.strip("-.")[:40].strip("-.") or "project"
    digest = hashlib.sha1(_norm(root).encode("utf-8", errors="replace")).hexdigest()[:6]
    return f"{name}-{digest}"


def redact(text: str) -> str:
    for pattern, repl in _SECRET_RULES:
        text = pattern.sub(repl, text)
    return text


def is_agent_generated(prompt: str) -> bool:
    if not isinstance(prompt, str):
        return False
    head = prompt.lstrip()
    return any(head.startswith(m) for m in _AGENT_MARKERS)


def _encode(row: dict) -> bytes:
    line = json.dumps(row, ensure_ascii=False, default=str) + "\n"
    return line.encode("utf-8", errors="replace")


def _open_append(path: Path) -> int:
    """Open `path` for atomic appends and return a CRT fd.

    POSIX: O_APPEND is atomic per write. Windows: the CRT emulates O_APPEND with
    seek-to-end + WriteFile, which is NOT atomic across processes (measured: lost lines),
    so open the handle with FILE_APPEND_DATA only; NTFS then always writes at EOF.
    """
    if os.name != "nt":
        return os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    import ctypes
    import msvcrt

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    FILE_APPEND_DATA, SHARE_ALL, OPEN_ALWAYS, ATTR_NORMAL = 0x4, 0x7, 4, 0x80
    handle = k32.CreateFileW(str(path), FILE_APPEND_DATA, SHARE_ALL, None, OPEN_ALWAYS, ATTR_NORMAL, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return msvcrt.open_osfhandle(handle, os.O_APPEND | os.O_BINARY)
    except Exception:
        k32.CloseHandle(handle)
        raise


def _fit(row: dict, max_bytes: int) -> bytes | None:
    """Encode `row` as one line <= max_bytes, shrinking the longest string field; None if impossible."""
    data = _encode(row)
    while len(data) > max_bytes:
        strings = [(k, len(v)) for k, v in row.items() if isinstance(v, str) and v]
        if not strings:
            return None
        key, length = max(strings, key=lambda kv: kv[1])
        row["truncated"] = True
        original = row[key]
        lo, hi = 0, length - 1  # largest prefix length that fits (0 if none does)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            row[key] = original[:mid]
            if len(_encode(row)) <= max_bytes:
                lo = mid
            else:
                hi = mid - 1
        row[key] = original[:lo]
        data = _encode(row)
    return data


def append_jsonl(path: Path, row: dict, max_bytes: int = 64_000) -> bool:
    try:
        data = _fit(dict(row), max_bytes)
        if data is None:
            return False
        path = Path(path)
        dd = data_dir()
        # Before and after mkdir: never create folders through, or append into, a junction/symlink.
        check_no_reparse(path, dd)
        path.parent.mkdir(parents=True, exist_ok=True)
        check_no_reparse(path, dd)
        fd = _open_append(path)
        try:
            return os.write(fd, data) == len(data)
        finally:
            os.close(fd)
    except ReparsePointError as exc:
        try:
            if os.path.normcase(os.path.abspath(path)) != os.path.normcase(os.path.abspath(dd / ERROR_LOG)):
                log_error(dd, "append_jsonl", exc)  # class only; refused again if dd itself is a junction
        except Exception:  # noqa: BLE001
            pass
        return False
    except Exception:  # noqa: BLE001 - hooks must never raise
        return False


def log_error(dd: Path, where: str, exc: BaseException) -> None:
    try:
        row = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "where": re.sub(r"[^A-Za-z0-9._:/-]+", "_", str(where))[:80],
            "exc": type(exc).__name__,
        }
        append_jsonl(Path(dd) / ERROR_LOG, row)
    except Exception:  # noqa: BLE001
        pass
