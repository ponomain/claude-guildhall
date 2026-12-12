"""Per-session token usage report for Claude Code sessions of every project.

Python 3.12, standard library only, no network.

Usage:
    usage_report.py <session-id>      report for one session (searched in every project folder)
    usage_report.py --all             recompute every session of every project folder
    usage_report.py --summary         summary over index.csv, grouped by project
    usage_report.py --hook            hook mode: JSON on stdin, prints nothing, exit 0
Options (not honoured in --hook mode): --root DIR (one project's transcript folder instead of
all of them; with --summary: only that folder's project), --out DIR (output).

Transcripts: <home>/.claude/projects/<project-folder>/<session>.jsonl. In hook mode the project
folder is taken from `transcript_path` and must be a direct child of that projects folder.
Output: <DATA_DIR>/usage/, where DATA_DIR is the folder the agent-stack hooks use
(agent_stack_common.data_dir(), default <home>/.claude/agent-stack).

Privacy switches (shared with the agent-stack hooks via agent_stack_common):
- a session where any participant (main or subagent) has a working folder on the exclude list
  gets no index row and no report; if the list cannot be read, or no working folder is known
  for a session, nothing is written; a file label under an excluded root reads [excluded];
- hook mode writes nothing at all while logging is off (OFF file or AGENT_STACK_LOG=off);
- if agent_stack_common cannot be imported, the hook writes nothing and the CLI refuses.

Privacy: reads only usage numbers, model names, timestamps, tool names, result
sizes, the Read tool's file name (parent folder + base name, a user-profile folder name
replaced by [user]), subagent meta (type, description, model; reports are passed through
mask()) and every participant's working folder (only to check the
exclude list; never stored as a path). The index stores the project folder name, never a
path. The per-session state file keeps salted SHA-256 hashes of the working folders and
their parents, so --summary can re-check the exclude list after the transcript is deleted.
Message text, commands and tool results are never written anywhere.
"""
from __future__ import annotations

import bisect
import csv
import hashlib
import io
import json
import os
import re
import secrets
import stat
import sys
import threading
import time
import traceback
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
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
    except Exception:  # noqa: BLE001 - callers fail closed when it is missing
        return None


common = _import_common()


def projects_dir() -> Path:
    """Folder holding one transcript folder per project (evaluated at call time)."""
    return Path.home() / ".claude" / "projects"


# Legacy name for the folder of ALL projects (evaluated once, at import). Nothing in this
# package uses it any more: token_digest calls projects_dir() at call time. Prefer projects_dir().
DEFAULT_ROOT = projects_dir()
HOOK_DEADLINE_S = 30
MAX_STDIN = 1_000_000

TAG_RE = re.compile(r"\[wl:([A-Za-z0-9_.\-]+)\]")
SID_RE = re.compile(r"^[0-9A-Za-z\-]{8,64}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:\-]{1,40}$")
MAIN_SHARE_LIMIT = 0.30
AVG_CTX_LIMIT = 100_000
OPUS_FEW_TOOLS = 5
NO_META = "no .meta.json"
# Labels that older versions wrote into index.csv (by_agent_type) in Russian; read as their
# current English value so old rows still group with new ones. Never written any more.
LEGACY_LABELS = {"нет .meta.json": NO_META}

CSV_FIELDS = ["session_id", "start", "end", "duration_min", "main_model", "agents", "calls",
              "input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens",
              "eff_tokens", "main_eff_share", "max_context", "compactions",
              "by_agent_type", "by_tag", "report", "generated", "parent_session", "parent_calls",
              "eff_formula", "project", "cost_state_eff", "diff_pct"]
NO_PROJECT = "(not recorded)"  # summary label for index rows written before the project column
MAX_CWDS = 64  # distinct working folders collected per transcript for the exclude check

# Cross-process lock around every write to the output folder (index, reports, state).
# TIMEOUT < HOOK_DEADLINE_S so a busy lock never runs the hook into its hard exit;
# STALE > HOOK_DEADLINE_S so a lock held by a live hook never looks abandoned.
LOCK_NAME = "index.lock"
LOCK_TIMEOUT_S = 10
LOCK_STALE_S = 60
LOCK_POLL_S = 0.05
REPLACE_TRIES = 20  # Windows: os.replace fails while another process briefly holds the target
_O_FLAGS = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0) | getattr(
    os, "O_NOINHERIT", 0)  # O_EXCL: never follow or reuse an existing name (file or link)


class Rejected(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- pricing (shared with token_digest)
# Effective token = list-price cost of a call expressed in Sonnet 5.5 input tokens
# (USD / $2 per million). Bump FORMULA_VERSION whenever the formula or prices change:
# numbers of different versions must never be compared.
FORMULA_VERSION = 2
UNIT_MODEL = "claude-sonnet-5-5"
UNIT_USD_PER_M = 2.0
# USD per 1M tokens: input, output, cache write 5m, cache write 1h, cache read
# (official pricing page, checked 2026-11-26). Ids may carry a -YYYYMMDD suffix.
PRICES = {
    "claude-opus-5-5": (4, 20, 5, 8, 0.20),
    "claude-sonnet-5-5": (2, 10, 2.50, 4, 0.10),
    "claude-sonnet-5": (2, 10, 2.50, 4, 0.20),
    "claude-haiku-4-5": (1, 5, 1.25, 2, 0.10),
    "claude-fable-5-2": (8, 40, 10, 16, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.20, 0.01),
}
# model -> (prompt tokens up to which the base price applies, price above it)
PRICE_TIERS = {"claude-haiku-5-5": (100_000, (0.50, 2.50, 0.625, 1, 0.05))}
_DATE_SUFFIX = re.compile(r"-\d{8}")
EFF_UNIT_TEXT = ("eff. tokens = list-price cost of a call expressed in Sonnet 5.5 input tokens "
                 "(USD / $2 per 1M); cache write by its actual 5 min/1 h split, "
                 "without a split 5 min for agents and 1 h for the main dialog; "
                 f"formula version {FORMULA_VERSION}")


def base_model(model) -> str | None:
    """Known price-list id for a model id (date suffix allowed), else None."""
    if not isinstance(model, str):
        return None
    if model in PRICES:
        return model
    for k in PRICES:
        if model.startswith(k) and _DATE_SUFFIX.fullmatch(model[len(k):]):
            return k
    return None


def price(model, prompt: int = 0) -> tuple:
    """USD per 1M (input, output, write 5m, write 1h, read); unknown models as UNIT_MODEL."""
    k = base_model(model) or UNIT_MODEL
    tier = PRICE_TIERS.get(k)
    if tier and prompt > tier[0]:
        return tier[1]
    return PRICES[k]


def split_write(cw: int, split, main: bool) -> tuple[int, int]:
    """(5m, 1h) cache-write tokens; a missing split or an unexplained remainder of
    cache_creation_input_tokens goes to 1h for the main dialog and to 5m for subagents."""
    w5, w1 = split if split else (0, 0)
    cw = max(0, cw)
    w5 = min(max(0, w5), cw)  # a split never exceeds the record's own cache write
    w1 = min(max(0, w1), cw - w5)
    rest = cw - w5 - w1
    return (w5, w1 + rest) if main else (w5 + rest, w1)


def eff(t, model: str = UNIT_MODEL, main: bool = False, split=None, prompt=None) -> float:
    """Effective tokens of one call. t = (input, output, cache_write, cache_read).
    `prompt` overrides the prompt size that picks a price tier (0 = base tier, for sums)."""
    w5, w1 = split_write(t[2], split, main)
    p = price(model, t[0] + t[2] + t[3] if prompt is None else prompt)
    return (t[0] * p[0] + t[1] * p[1] + w5 * p[2] + w1 * p[3] + t[3] * p[4]) / UNIT_USD_PER_M


# ---------------------------------------------------------------- cost-state cross-check
# The main transcript carries `cost-state` records: the app's own cumulative per-model usage
# (undocumented format). Only numbers and model ids are read from them, never anything else.
COST_DIFF_LIMIT_PCT = 2.0
COST_START_SLACK_S = 120  # cost-state startTime vs this transcript's first timestamp
COST_FLAG = "[>2%]"
DIFF_SIGN_TEXT = ("diff_pct = (cost-state − transcripts) / transcripts × 100; plus means the app "
                  "counted more than the transcripts record")
_CS_FIELDS = ("inputTokens", "outputTokens", "cacheCreationInputTokens", "cacheReadInputTokens")
_CS_SPLIT = ("cacheCreationEphemeral5mInputTokens", "cacheCreationEphemeral1hInputTokens")
CS_NONE = "no cost-state record"
CS_FORMAT = "cost-state record format not recognized"
CS_UNKNOWN = "unknown model in cost-state"
CS_FOREIGN = "the last cost-state record belongs to another session"
CS_FORK = ("the session holds a copy of its parent's history (fork/resume); cost-state cannot "
           "be split into own and parent use")
CS_EARLY = ("cost-state started before this transcript (may include other usage, e.g. "
            "before /clear)")
CS_TIER = "the model has tiered pricing, but cost-state gives only a sum"
CS_LOST_PART = "cost-state lost part of the session's usage"
_CS_FIELD_NAMES = ("input", "output", "cache write", "cache read")


@dataclass
class CostState:
    """Numbers of one cost-state record. `error` set when the shape is not understood."""
    own: bool = False  # sessionId equals the transcript's own id
    start: datetime | None = None
    at: datetime | None = None  # latest message timestamp before the record (snapshot time)
    usage: dict = field(default_factory=dict)  # price-list model id -> (in, out, cw, cr, w5, w1)
    error: str | None = None
    pos: int = 0  # line number of the record in its transcript

    def same_numbers(self, o: "CostState") -> bool:
        return (self.own, self.start, self.usage, self.error) == (o.own, o.start, o.usage, o.error)


def _count(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def parse_cost_state(o: dict, sid: str) -> CostState:
    cs = CostState(own=o.get("sessionId") == sid)
    st = _count(o.get("startTime"))
    mu = o.get("modelUsage")
    if st is None or not isinstance(mu, dict):
        cs.error = CS_FORMAT
        return cs
    try:
        cs.start = datetime.fromtimestamp(st / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        cs.error = CS_FORMAT
        return cs
    for model, u in mu.items():
        if not isinstance(u, dict):
            cs.error = CS_FORMAT
            return cs
        vals = [_count(u.get(k)) for k in _CS_FIELDS]
        if None in vals:
            cs.error = CS_FORMAT
            return cs
        if not any(vals):
            continue  # zero entry (e.g. <synthetic>): no usage to price
        k = base_model(model)
        if k is None:
            cs.error = CS_UNKNOWN  # never priced by a guess
            return cs
        split = [_count(u.get(x)) if x in u else 0 for x in _CS_SPLIT]
        if None in split or sum(split) != vals[2]:
            cs.error = CS_FORMAT  # cache write not fully split into 5m/1h: price unknown
            return cs
        prev = cs.usage.get(k, (0,) * 6)
        cs.usage[k] = tuple(a + b for a, b in zip(prev, vals + split))
    return cs


def _usage_split(u: dict):
    """(5m, 1h) from usage.cache_creation, or None when the record has no split."""
    cc = u.get("cache_creation")
    if not isinstance(cc, dict):
        return None
    try:
        return (max(0, int(cc.get("ephemeral_5m_input_tokens") or 0)),
                max(0, int(cc.get("ephemeral_1h_input_tokens") or 0)))
    except (TypeError, ValueError, OverflowError):
        return None


def _is_synthetic_zero(model, u) -> bool:
    """A <synthetic> entry with zero usage is not a model call."""
    if model != "<synthetic>":
        return False
    if not isinstance(u, dict):
        return True
    return not any(u.get(k) for k in ("input_tokens", "output_tokens",
                                      "cache_creation_input_tokens", "cache_read_input_tokens"))


def find_tag(desc):
    if not isinstance(desc, str):
        return None
    m = TAG_RE.search(desc)
    return m.group(1) if m else None


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


EXCLUDED_LABEL = "[excluded]"  # file label of a path under an exclude-list root
PROFILE_LABEL = "[user]"  # replaces a user-profile folder name in a file label
_LOAD = object()  # _file_label default: read the exclude list itself
_DEVICE_RE = re.compile(r"^[\\/]{2}[?.][\\/](?:(UNC)[\\/])?", re.I)


def label_roots() -> list | None:
    """Exclude-list roots for file labels (common.excluded_roots); None when they cannot be
    known (module missing, unreadable list): every label is then hidden (fail closed)."""
    if common is None:
        return None
    try:
        roots = common.excluded_roots(common.data_dir())
    except Exception:  # noqa: BLE001
        return None
    return list(roots) if roots is not None else None


def _plain_path(p: str) -> str:
    r"""`\\?\C:\x` -> `C:\x`, `\\?\UNC\srv\x` -> `\\srv\x`: the form the exclude list uses."""
    m = _DEVICE_RE.match(p)
    if not m:
        return p
    return ("\\\\" if m.group(1) else "") + p[m.end():]


def _path_excluded(full: str, roots) -> bool:
    """True when the absolute path `full` lies under an exclude-list root. Lexical only (no
    file system access). Fails closed (True) when the roots or the helper are unavailable."""
    if roots is None:
        return True
    if not roots:
        return False
    try:
        return bool(common.folder_keys(full) & set(roots))
    except Exception:  # noqa: BLE001
        return True


def _profile_names(full: str | None) -> set | None:
    """Lower-cased folder names that must never appear in a label: the home folder's name and,
    for a path under the home folder's parent (e.g. the Users folder), the profile folder it
    goes through. None when the home folder cannot be determined."""
    try:
        home = os.path.abspath(Path.home()).replace("\\", "/").rstrip("/")
    except Exception:  # noqa: BLE001
        return None
    users, _, name = home.rpartition("/")
    names = {name.lower()} if name else set()
    if not full:
        return names
    # folders that hold user profiles: the home folder's parent and the usual system ones
    parents = {users}
    if os.name == "nt":
        parents.add(os.environ.get("SystemDrive", "C:") + "/Users")
        if os.environ.get("PUBLIC"):
            parents.add(os.path.dirname(os.environ["PUBLIC"]))
    else:
        parents.update(("/home", "/Users"))
    q = os.path.abspath(full).replace("\\", "/").lower()
    for par in parents:
        par = par.replace("\\", "/").rstrip("/").lower()
        if par and q.startswith(par + "/"):
            names.add(q[len(par) + 1:].split("/", 1)[0])
    names.discard("")
    return names


def _file_label(p, roots=_LOAD, base=None) -> str | None:
    """Parent folder + base name of a path, nothing else. EXCLUDED_LABEL for a path under an
    exclude-list root (a relative path is joined to `base`, the record's working folder; without
    an absolute one it is hidden whenever the list is not empty). A user-profile folder name is
    replaced by PROFILE_LABEL; never touches the file system."""
    if not isinstance(p, str) or not p:
        return None
    if roots is _LOAD:
        roots = label_roots()
    try:
        path = _plain_path(os.path.expanduser(p) if p.startswith("~") else p)
        parts = [x for x in re.split(r"[\\/]+", path) if x]
        if not parts:
            return None
        full = None
        if os.path.isabs(path):
            full = path
        elif isinstance(base, str) and os.path.isabs(base):
            full = os.path.join(_plain_path(base), path)
        if full is None:
            if roots is None or roots:
                return EXCLUDED_LABEL
        elif _path_excluded(full, roots):
            return EXCLUDED_LABEL
        names = _profile_names(full)
    except Exception:  # noqa: BLE001
        return EXCLUDED_LABEL
    tail = parts[-1:] if names is None else [
        PROFILE_LABEL if x.lower() in names else x for x in parts[-2:]]
    name = "/".join(tail)
    name = re.sub(r"[\x00-\x1f|`]", "_", name)
    return name[:120]


# ---------------------------------------------------------------- masking (reports and digest)

MASK = "<hidden>"
_PREFIX_RE = re.compile(
    r"(hf_|sk-|ghp_|gho_|ghu_|ghs_|ghr_|github_pat_|glpat-|xox[abps]-|AKIA|AIza)[A-Za-z0-9_\-]{8,}")
_HEX_RE = re.compile(r"[0-9a-fA-F]{32,}")
_RUN_RE = re.compile(r"[A-Za-z0-9_\-+/=.]{24,}")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                      r"[0-9a-fA-F]{12}$")
_CLAUDE_RE = re.compile(r"^claude-[a-z0-9.\-]+$")


def _classes(s: str) -> int:
    return (any(c.isupper() for c in s) + any(c.islower() for c in s) +
            any(c.isdigit() for c in s) + any(c in "_-+/=." for c in s))


def _token_like(s: str) -> bool:
    """3+ character classes, or letters mixed with digits (base32, lower/upper+digit keys)."""
    if _classes(s) >= 3:
        return True
    return any(c.isdigit() for c in s) and any(c.isalpha() for c in s)


# Identifier exemption: a run split on - _ . / whose every piece has a word shape.
_PIECE_SPLIT = re.compile(r"[-_./]")
_WORD_PIECE = re.compile(
    r"[0-9]{1,8}"                                  # 2026, 11, 1530, 20250929
    r"|[a-z]{1,20}|[A-Z]{1,12}"                    # lower / UPPER words
    r"|[A-Z]?[a-z]+(?:[A-Z][a-z]{2,})*", re.ASCII)  # Capitalized, camelCase, PascalCase
_MIXED_PIECE = re.compile(  # letters+digits, at most 12 chars: i18n, sm90, py312, ABC5000, 7b
    r"(?=.{2,12}$)(?:[a-z]{1,10}[0-9]{1,6}[a-z]{0,3}|[A-Z]{1,10}[0-9]{1,6}[A-Z]{0,3}"
    r"|[A-Z][a-z]{1,10}[0-9]{1,6}|[0-9]{1,6}[a-z]{1,3})", re.ASCII)
MIXED_PIECES_MAX = 3


def _is_mixed(p: str) -> bool:
    return any(c.isdigit() for c in p) and any(c.isalpha() for c in p)


def _grouped_key(pieces: list) -> bool:
    """Equal-length groups holding a letters+digits group: license/recovery-key shape.

    Consecutive equal-length groups count from 6 of length >= 2, 4 of >= 3, 3 of >= 6 or
    2 of >= 8; random groups of word-like shape (ANPZ-XTBH-DF64-...) would otherwise
    pass the piece test. Three short tags (py312-cu128-notes) stay visible.
    """
    i = 0
    while i < len(pieces):
        j = i
        while j + 1 < len(pieces) and len(pieces[j + 1]) == len(pieces[i]):
            j += 1
        n, width, run = j - i + 1, len(pieces[i]), pieces[i:j + 1]
        if ((n >= 6 and width >= 2) or (n >= 4 and width >= 3) or (n >= 3 and width >= 6)
                or (n >= 2 and width >= 8)) and any(map(_is_mixed, run)):
            return True
        i = j + 1
    return False


def _identifier(s: str) -> bool:
    """True for ordinary names (agent types, file names, section refs); never for + or =."""
    if "+" in s or "=" in s:
        return False
    pieces = _PIECE_SPLIT.split(s)
    if _grouped_key(pieces):
        return False
    mixed = 0
    for piece in pieces:
        if not piece or _WORD_PIECE.fullmatch(piece):
            continue
        if not _MIXED_PIECE.fullmatch(piece):
            return False
        mixed += 1
    return mixed <= MIXED_PIECES_MAX


def mask(text: str, safe: frozenset = frozenset()) -> str:
    """Replace token-like substrings by MASK. Prefix and hex rules ignore `safe`."""
    text = _PREFIX_RE.sub(MASK, text)
    text = _HEX_RE.sub(MASK, text)
    ok = set()
    for s in safe:
        ok.add(s)
        ok.update(_RUN_RE.findall(s))

    def repl(m):
        r = m.group(0)
        if (r in ok or _UUID_RE.match(r) or _CLAUDE_RE.match(r) or not _token_like(r)
                or _identifier(r)):
            return r
        return MASK
    return _RUN_RE.sub(repl, text)


def _result_size(content) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        n = 0
        for x in content:
            if isinstance(x, dict) and isinstance(x.get("text"), str):
                n += len(x["text"])
        return n
    return 0


@dataclass
class Participant:
    label: str
    kind: str  # "main" or "agent"
    agent_type: str = ""
    description: str = ""
    tag: str | None = None
    meta_model: str = ""
    calls: int = 0
    tokens: list = field(default_factory=lambda: [0, 0, 0, 0])
    models: Counter = field(default_factory=Counter)
    ctx_sum: int = 0
    max_ctx: int = 0
    last_ctx: int = 0
    tool_calls: int = 0
    tools: Counter = field(default_factory=Counter)
    results: list = field(default_factory=list)  # (tool, size)
    reads: list = field(default_factory=list)  # file labels
    start: datetime | None = None
    end: datetime | None = None
    bad_lines: int = 0
    compactions: list = field(default_factory=list)
    # raw data before attribution (message id based)
    raw_calls: dict = field(default_factory=dict)  # mid -> (vals, model, ts, split)
    raw_tools: list = field(default_factory=list)  # (tool_use_id, name, mid, read_label)
    raw_results: list = field(default_factory=list)  # (tool_use_id, size)
    derived: list = field(default_factory=list)  # (session id, via) from derived-from records
    parent_calls: int = 0  # calls already counted in a parent session
    parent_eff: float = 0.0
    eff_total: float = 0.0
    unknown: Counter = field(default_factory=Counter)  # unknown model id -> calls
    copied_from: str | None = None  # parent session id when the agent is a fork copy
    cost_state: CostState | None = None  # last cost-state record of the file
    cost_states: list = field(default_factory=list)  # all of them, in file order
    raw_pos: dict = field(default_factory=dict)  # mid -> line number of the row kept in raw_calls

    @property
    def eff(self) -> float:
        return self.eff_total

    @property
    def avg_ctx(self) -> float:
        return self.ctx_sum / self.calls if self.calls else 0

    @property
    def minutes(self) -> float:
        if self.start and self.end:
            return (self.end - self.start).total_seconds() / 60
        return 0.0

    @property
    def model(self) -> str:
        if self.models:
            return self.models.most_common(1)[0][0]
        return self.meta_model or "?"


@dataclass
class Session:
    sid: str
    path: Path
    main: Participant
    agents: list
    parent_sessions: list = field(default_factory=list)  # ancestors that own copied calls

    @property
    def participants(self):
        return [self.main] + self.agents

    @property
    def compactions(self):
        return self.main.compactions

    @property
    def parent_calls(self) -> int:
        return sum(p.parent_calls for p in self.participants)

    @property
    def parent_eff(self) -> float:
        return sum(p.parent_eff for p in self.participants)

    @property
    def eff(self) -> float:
        return sum(p.eff for p in self.participants)

    @property
    def unknown(self) -> Counter:
        c = Counter()
        for p in self.participants:
            c.update(p.unknown)
        return c

    @property
    def tokens(self):
        t = [0, 0, 0, 0]
        for p in self.participants:
            for i in range(4):
                t[i] += p.tokens[i]
        return t


def scan_file(path: Path, part: Participant) -> Participant:
    """Collect raw, message-id keyed data from one transcript (no aggregation)."""
    seen_tools = set()
    roots = label_roots()  # read once per file; file labels are checked against it
    with open(path, encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f):
            try:
                o = json.loads(line)
            except ValueError:
                if line.strip():
                    part.bad_lines += 1
                continue
            if not isinstance(o, dict):
                continue
            typ = o.get("type")
            if typ == "derived-from":
                for x in o.get("sessions") if isinstance(o.get("sessions"), list) else []:
                    if isinstance(x, dict) and isinstance(x.get("id"), str) and SID_RE.match(x["id"]):
                        via = x.get("via") if isinstance(x.get("via"), str) and TOKEN_RE.match(
                            x.get("via")) else "?"
                        if (x["id"], via) not in part.derived:
                            part.derived.append((x["id"], via))
                continue
            if typ == "cost-state":
                cs = parse_cost_state(o, path.stem)
                cs.at = part.end  # the record is a snapshot taken at this point
                cs.pos = lineno
                if part.cost_states and part.cost_states[-1].same_numbers(cs):
                    part.cost_states[-1] = cs  # a repeat: only the later (stricter) one matters
                else:
                    part.cost_states.append(cs)
                part.cost_state = cs
                continue
            if typ == "system" and o.get("subtype") == "compact_boundary":
                cm = o.get("compactMetadata") if isinstance(o.get("compactMetadata"), dict) else {}
                trig = cm.get("trigger")
                pre = cm.get("preTokens")
                part.compactions.append((
                    o.get("timestamp") if isinstance(o.get("timestamp"), str) else "",
                    trig if isinstance(trig, str) and TOKEN_RE.match(trig) else "?",
                    pre if isinstance(pre, int) else 0))
                continue
            if typ not in ("user", "assistant"):
                continue
            d = _ts(o.get("timestamp"))
            if d:
                part.start = d if part.start is None or d < part.start else part.start
                part.end = d if part.end is None or d > part.end else part.end
            m = o.get("message")
            if not isinstance(m, dict):
                continue
            content = m.get("content")
            if typ == "user":
                if isinstance(content, list):
                    for c in content:
                        if isinstance(c, dict) and c.get("type") == "tool_result":
                            part.raw_results.append((c.get("tool_use_id"),
                                                     _result_size(c.get("content"))))
                continue
            model = m.get("model")
            if _is_synthetic_zero(model, m.get("usage")):
                continue
            mid = m.get("id") or o.get("requestId") or o.get("uuid")
            if isinstance(content, list):
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "tool_use":
                        tid = c.get("id")
                        if tid in seen_tools:
                            continue
                        seen_tools.add(tid)
                        name = c.get("name") if isinstance(c.get("name"), str) else "?"
                        lab = None
                        if name == "Read":
                            inp = c.get("input") if isinstance(c.get("input"), dict) else {}
                            lab = _file_label(inp.get("file_path"), roots, o.get("cwd"))
                        part.raw_tools.append((tid, name, mid, lab))
            u = m.get("usage")
            if not isinstance(u, dict):
                continue
            try:
                vals = (int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0),
                        int(u.get("cache_creation_input_tokens") or 0),
                        int(u.get("cache_read_input_tokens") or 0))
            except (TypeError, ValueError):
                continue
            prev = part.raw_calls.get(mid)
            if prev is None or vals[1] >= prev[0][1]:
                part.raw_calls[mid] = (vals, model if isinstance(model, str) else "?",
                                       d or (prev[2] if prev else None), _usage_split(u))
                part.raw_pos[mid] = lineno
    return part


def aggregate(part: Participant, exclude=frozenset()) -> Participant:
    """Totals from raw data; calls whose message id is in `exclude` belong to a parent."""
    part.calls = part.ctx_sum = part.max_ctx = part.last_ctx = part.tool_calls = 0
    part.tokens = [0, 0, 0, 0]
    part.models, part.tools, part.results, part.reads = Counter(), Counter(), [], []
    part.parent_calls, part.parent_eff, part.eff_total = 0, 0.0, 0.0
    part.unknown = Counter()
    main = part.kind == "main"
    lo = datetime.min.replace(tzinfo=timezone.utc)
    own_ts = []
    for mid, (vals, model, ts, split) in sorted(part.raw_calls.items(),
                                                key=lambda kv: kv[1][2] or lo):
        e = eff(vals, model, main, split)
        if mid in exclude:
            part.parent_calls += 1
            part.parent_eff += e
            continue
        part.calls += 1
        part.eff_total += e
        if base_model(model) is None:
            part.unknown[model if model == "<synthetic>" or TOKEN_RE.match(model) else "?"] += 1
        for i in range(4):
            part.tokens[i] += vals[i]
        part.models[model] += 1
        ctx = vals[0] + vals[2] + vals[3]
        part.ctx_sum += ctx
        part.max_ctx = max(part.max_ctx, ctx)
        part.last_ctx = ctx
        if ts:
            own_ts.append(ts)
    names = {}
    all_tids = {t for t, *_ in part.raw_tools}
    for tid, name, mid, lab in part.raw_tools:
        if mid in exclude:
            continue
        names[tid] = name
        part.tool_calls += 1
        part.tools[name] += 1
        if lab:
            part.reads.append(lab)
    for tid, size in part.raw_results:
        if tid in names:
            part.results.append((names[tid], size))
        elif tid not in all_tids:
            part.results.append(("?", size))
    if part.parent_calls:
        # period of own work only, not of the copied history
        part.start = min(own_ts) if own_ts else None
        part.end = max(own_ts) if own_ts else None
    return part


def _read_meta(mp: Path) -> dict:
    if not mp.is_file():
        return {}
    try:
        meta = json.loads(mp.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return meta if isinstance(meta, dict) else {}


def _ancestors(main: Participant, sid: str, root: Path) -> list:
    """Sessions this one was derived from (resume/fork/...), existing in the same folder."""
    out, todo, seen = [], [x for x, _ in main.derived], {sid}
    while todo and len(seen) < 50:
        a = todo.pop(0)
        if a in seen:
            continue
        seen.add(a)
        p = root / f"{a}.jsonl"
        if not p.is_file():
            continue
        out.append(a)
        anc = scan_file(p, Participant("", "main"))
        todo += [x for x, _ in anc.derived]
    return out


def _session_ids(root: Path, sid: str):
    """Message ids (main + agents) and compaction timestamps of a session."""
    m = scan_file(root / f"{sid}.jsonl", Participant("", "main"))
    ids = set(m.raw_calls)
    sub = root / sid / "subagents"
    if sub.is_dir():
        for ap in sub.glob("agent-*.jsonl"):
            ids |= set(scan_file(ap, Participant("", "agent")).raw_calls)
    return ids, {t for t, _, _ in m.compactions}


def analyze_session(path: Path) -> Session:
    path = Path(path)
    sid = path.stem
    root = path.parent
    main = scan_file(path, Participant("main dialog", "main"))
    parents = _ancestors(main, sid, root)
    exclude, parent_comp = set(), set()
    for a in parents:
        ids, comp = _session_ids(root, a)
        exclude |= ids
        parent_comp |= comp
    aggregate(main, exclude)
    main.compactions = [c for c in main.compactions if not c[0] or c[0] not in parent_comp]
    agents = []
    sub = root / sid / "subagents"
    if sub.is_dir():
        for ap in sorted(sub.glob("agent-*.jsonl")):
            meta = _read_meta(ap.with_name(ap.stem + ".meta.json"))
            p = Participant("", "agent")
            scan_file(ap, p)
            aggregate(p, exclude)
            if p.parent_calls and not p.calls:
                for a in parents:  # fork copy: the parent holds the meta
                    pm = _read_meta(root / a / "subagents" / (ap.stem + ".meta.json"))
                    if pm or (root / a / "subagents" / ap.name).is_file():
                        p.copied_from = a
                        meta = meta or pm
                        break
            desc = meta.get("description") if isinstance(meta.get("description"), str) else ""
            p.agent_type = str(meta.get("agentType") or NO_META)
            p.description, p.tag = desc, find_tag(desc)
            p.meta_model = str(meta.get("model") or "")
            agents.append(p)
    far = datetime.max.replace(tzinfo=timezone.utc)
    agents.sort(key=lambda a: a.start or far)
    for i, a in enumerate(agents, 1):
        a.label = f"A{i}"
    return Session(sid, path, main, agents, parents if exclude & (
        set(main.raw_calls) | {m for a in agents for m in a.raw_calls}) else [])


COST_WINDOW_SLACK_S = 5  # a call this much before startTime still counts as inside the window


def _prefix_sums(items) -> dict:
    """{model: (sorted keys, cumulative 4-field sums)} from (key, model, vals) items."""
    by = {}
    for key, k, vals in sorted(items, key=lambda x: x[0]):
        keys, sums = by.setdefault(k, ([], []))
        prev = sums[-1] if sums else (0, 0, 0, 0)
        keys.append(key)
        sums.append(tuple(a + b for a, b in zip(prev, vals)))
    return by


def _sum_upto(by: dict, k: str, key) -> tuple:
    """Sum of the model's items whose key is <= `key`."""
    if k not in by:
        return (0, 0, 0, 0)
    keys, sums = by[k]
    i = bisect.bisect_right(keys, key)
    return sums[i - 1] if i else (0, 0, 0, 0)


def cost_state_shortfall(s: Session) -> str | None:
    """Reason text when some cost-state record of the main transcript holds LESS than this
    session's own calls up to that record, for some model and token field; else None.

    cost-state is the app's counter of transcript calls plus hidden calls, so a valid record
    is >= the transcripts in every field; a smaller one means a run's usage was lost (e.g. a
    process that never wrote a record), and the last record would understate the session.
    Calls counted for a record (cumulative, from its startTime - COST_WINDOW_SLACK_S on):
    - main transcript: usage rows written BEFORE the record line (file position), so a row
      appended after the record and a message whose final streamed row comes after it are
      never required (each message id counts once, at its final row);
    - subagents: rows timestamped at or before the record's snapshot time (`at`, the latest
      main-transcript timestamp before the record); later ones are not required.
    Calls with no timestamp or an unknown model are not placed. Bisect over prefix sums keeps
    this O((calls + records x models) log calls)."""
    recs = [r for r in s.main.cost_states if r.own and r.start and r.at and not r.error]
    for start in {r.start for r in recs}:
        lo = start.timestamp() - COST_WINDOW_SLACK_S
        main_items, agent_items = [], []
        for p in s.participants:
            is_main = p is s.main
            for mid, (vals, model, ts, _) in p.raw_calls.items():
                k = base_model(model)
                if k is None or ts is None or ts.timestamp() < lo:
                    continue
                if is_main:
                    main_items.append((p.raw_pos.get(mid, 0), k, vals))
                else:
                    agent_items.append((ts.timestamp(), k, vals))
        mby, aby = _prefix_sums(main_items), _prefix_sums(agent_items)
        models = sorted(set(mby) | set(aby))
        for r in recs:
            if r.start != start:
                continue
            hi = r.at.timestamp()
            for k in models:
                t = [a + b for a, b in zip(_sum_upto(mby, k, r.pos - 1), _sum_upto(aby, k, hi))]
                have = r.usage.get(k, (0,) * 6)
                for i in range(4):
                    if have[i] < t[i]:
                        return (f"{CS_LOST_PART}: the record of {_local(r.at)} is below the "
                                f"transcripts ({k}, {_CS_FIELD_NAMES[i]}); the comparison would "
                                "understate usage")
    return None


def cost_state_check(s: Session) -> tuple[float | None, float | None, str]:
    """(cost-state eff, diff_pct, note) from the LAST cost-state record of the main transcript.

    cost-state covers main dialog + subagents from its startTime on (it restarts with the app)
    up to the moment the record was written (a live session runs past its last record), so it
    is compared with this session's own calls (main + agents) whose timestamp is inside that
    window. Priced with the same per-model weights as `eff`; the 5m/1h split comes from
    the record. Both figures are None whenever the comparison could mislead: no record, a
    record of another session, a session holding a parent's copied history (fork/resume:
    the record cannot be split into own and parent use), a window that began before this
    transcript (e.g. kept over /clear), an unknown model or shape (in any record), a tiered
    model whose own calls crossed the tier (a sum cannot be priced per call), or ANY record
    of the session holding less than the transcripts up to it (`cost_state_shortfall`)."""
    cs = s.main.cost_state
    if cs is None:
        return None, None, CS_NONE
    if s.parent_calls:
        return None, None, CS_FORK
    if cs.error:
        return None, None, cs.error
    if not cs.own:
        return None, None, CS_FOREIGN
    starts = [p.start for p in s.participants if p.start]
    if starts and (min(starts) - cs.start).total_seconds() > COST_START_SLACK_S:
        return None, None, CS_EARLY
    lo = cs.start.timestamp() - COST_WINDOW_SLACK_S
    hi = cs.at.timestamp() + COST_WINDOW_SLACK_S if cs.at else float("-inf")
    ref, n, clipped, later = 0.0, 0, False, False
    for p in s.participants:
        for vals, model, ts, split in p.raw_calls.values():
            if ts is not None and ts.timestamp() < lo:
                clipped = True
                continue
            if ts is not None and ts.timestamp() > hi:
                later = True
                continue
            k = base_model(model)
            tier = PRICE_TIERS.get(k)
            if tier and k in cs.usage and vals[0] + vals[2] + vals[3] > tier[0]:
                return None, None, CS_TIER
            ref += eff(vals, model, p.kind == "main", split)
            n += 1
    for r in s.main.cost_states:
        if r.error:
            return None, None, r.error  # an earlier record that cannot be checked
    lost = cost_state_shortfall(s)
    if lost:
        return None, None, lost
    cs_eff = sum(eff(v[:4], m, True, v[4:], prompt=0) for m, v in cs.usage.items())
    diff = (cs_eff - ref) / ref * 100 if ref else (0.0 if not cs_eff else None)
    note = f"transcripts: {_n(ref)} eff. tokens, {n} calls"
    if clipped:
        note += (f"; the cost-state window starts {_local(cs.start)} (restart), "
                 "earlier calls are not compared")
    if later:
        note += (f"; the cost-state record was written {_local(cs.at)} (the session went on), "
                 "later calls are not compared")
    return cs_eff, diff, note


def _pct(d: float) -> str:
    return f"{round(d, 1) + 0.0:+.1f}%"


def cost_flagged(diff) -> bool:
    return diff is not None and abs(diff) > COST_DIFF_LIMIT_PCT


def group_by_tag(s: Session) -> dict:
    g = defaultdict(list)
    for p in s.participants:
        g[p.tag].append(p)
    return dict(g)


def tool_sizes(s: Session) -> dict:
    c = Counter()
    for p in s.participants:
        for name, size in p.results:
            c[name] += size
    return dict(c)


def repeated_reads(s: Session) -> list:
    c = Counter()
    for p in s.participants:
        c.update(p.reads)
    return sorted([(k, n) for k, n in c.items() if n > 1], key=lambda x: (-x[1], x[0]))


# ---------------------------------------------------------------- output

def _md(s) -> str:
    return str(s).replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def _k(n) -> str:
    return f"{n / 1000:,.1f}k".replace(",", " ")


def _n(n) -> str:
    return f"{int(round(n)):,}".replace(",", " ")


def _local(d) -> str:
    return d.astimezone().strftime("%Y-%m-%d %H:%M") if d else "?"


def _replace(src: Path, dst: Path):
    for i in range(REPLACE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if os.name != "nt" or i == REPLACE_TRIES - 1:
                raise
            time.sleep(0.05)


def _atomic_write(path: Path, text: str, encoding="utf-8"):
    """Write a uniquely named temp file next to `path` (created exclusively: an existing file or
    link with that name is never followed), then os.replace it over `path`. Readers see the old
    or the new file, never a half-written one; the temp file is removed on failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}.{secrets.token_hex(4)}")
    fd = os.open(tmp, _O_FLAGS, 0o600)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(text)
        _replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- output lock

_tls = threading.local()  # lock files this thread already holds -> depth (re-entrant)


def _lock_token(lock: Path) -> bytes | None:
    """Content of a regular-file lock; None for a missing lock or anything else (link, FIFO...)."""
    try:
        if not stat.S_ISREG(os.lstat(lock).st_mode):
            return None
        with open(lock, "rb") as f:
            return f.read(200)
    except OSError:
        return None


def _take_stale(lock: Path) -> bool:
    """Remove a lock older than LOCK_STALE_S (its owner was killed). True if removed.

    The lock is first renamed to a unique name, so of several waiters only one moves it; if
    the moved file turns out to be fresh (another waiter replaced the stale lock in between),
    it is put back."""
    try:
        if time.time() - os.lstat(lock).st_mtime < LOCK_STALE_S:
            return False
    except OSError:
        return False  # gone already: the caller simply retries the create
    grave = lock.with_name(f"{lock.name}.stale{os.getpid()}.{secrets.token_hex(4)}")
    try:
        os.rename(lock, grave)
    except OSError:
        return False
    try:
        fresh = time.time() - os.lstat(grave).st_mtime < LOCK_STALE_S
    except OSError:
        fresh = False
    if fresh:
        try:
            os.link(grave, lock)  # fails instead of overwriting if a new lock exists
        except OSError:
            pass
    try:
        os.unlink(grave)
    except OSError:
        pass
    return not fresh


@contextmanager
def out_lock(out: Path):
    """Exclusive cross-process lock on the output folder (file `index.lock`, created with
    O_EXCL; stdlib only, same on Windows and POSIX). Re-entrant within one thread.

    Waits up to LOCK_TIMEOUT_S, then raises Rejected("index_locked") and nothing is written
    (the hook logs it to errors.log; the next run for the session restores the row). A lock
    older than LOCK_STALE_S is taken over. Only called after the privacy checks, so an
    excluded project or logging off never creates it."""
    out = Path(out)
    lock = out / LOCK_NAME
    key = os.path.normcase(os.path.abspath(lock))
    held = _tls.__dict__.setdefault("held", {})
    if key in held:
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    out.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()} {secrets.token_hex(8)} {_now()}".encode("ascii")
    deadline = time.monotonic() + LOCK_TIMEOUT_S
    while True:
        try:
            fd = os.open(lock, _O_FLAGS, 0o600)
        except (FileExistsError, PermissionError):  # PermissionError: Windows delete-pending
            if _take_stale(lock):
                continue
            if time.monotonic() >= deadline:
                raise Rejected("index_locked") from None
            time.sleep(LOCK_POLL_S)
            continue
        try:
            os.write(fd, token)
        finally:
            os.close(fd)
        break
    held[key] = 1
    try:
        yield
    finally:
        held.pop(key, None)
        if _lock_token(lock) == token:  # never remove a lock someone else took over
            try:
                os.unlink(lock)
            except OSError:
                pass


def _state_path(out: Path, sid: str) -> Path:
    return out / "state" / f"{sid}.json"


def load_state(out: Path, sid: str) -> dict:
    p = _state_path(out, sid)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("compactions"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"compactions": []}


# Working-folder hashes in the state file ("folders": {"salt", "hashes"}): every working folder
# of the session and all its parents, normalized as the exclude list is (common.folder_keys),
# each hashed with a per-session random salt. Never a plain path. State files written before
# this key existed load unchanged; their rows just have no hashes.
FOLDERS_KEY = "folders"
_SALT_RE = re.compile(r"[0-9a-f]{32}")
_HASH_RE = re.compile(r"[0-9a-f]{64}")


def _folder_hash(salt: str, key: str) -> str:
    return hashlib.sha256(f"{salt}\n{key}".encode("utf-8")).hexdigest()


def _stored_folders(st: dict) -> dict | None:
    """The state file's folder record when well-formed, else None."""
    rec = st.get(FOLDERS_KEY)
    if not isinstance(rec, dict):
        return None
    salt, hashes = rec.get("salt"), rec.get("hashes")
    if (isinstance(salt, str) and _SALT_RE.fullmatch(salt) and isinstance(hashes, list) and hashes
            and all(isinstance(h, str) and _HASH_RE.fullmatch(h) for h in hashes)):
        return {"salt": salt, "hashes": hashes}
    return None


def _folder_record(keys: set | None, old: dict | None) -> dict | None:
    """Folder record for `keys` (common.folder_keys of every working folder); keeps the old salt
    so an unchanged session does not rewrite its state file."""
    if not keys:
        return None
    salt = old["salt"] if old is not None else secrets.token_hex(16)
    return {"salt": salt, "hashes": sorted({_folder_hash(salt, k) for k in keys})}


def _hashes_excluded(rec: dict) -> bool:
    """True when a stored folder record matches an exclude-list entry now. Fails closed (True)
    when the list cannot be read or the common module lacks the helper."""
    try:
        roots = common.excluded_roots(common.data_dir())
    except Exception:  # noqa: BLE001
        return True
    if roots is None:
        return True
    stored = set(rec["hashes"])
    return any(_folder_hash(rec["salt"], root) in stored for root in roots)


def add_compaction_mark(out: Path, s: Session, trigger: str):
    with out_lock(out):  # read-modify-write: concurrent PreCompact hooks must not drop a mark
        st = load_state(out, s.sid)
        st["compactions"].append({"time": datetime.now().astimezone().isoformat(timespec="seconds"),
                                  "trigger": trigger, "context": s.main.last_ctx})
        _atomic_write(_state_path(out, s.sid), json.dumps(st, ensure_ascii=False, indent=1))


def _marks(hook_marks) -> list:
    return [m for m in hook_marks if isinstance(m, dict)] if isinstance(hook_marks, list) else []


def compaction_count(s: Session, hook_marks) -> int:
    """Compactions of a session. One compaction leaves both a transcript compact_boundary
    record and (if the hook ran) a PreCompact mark, so they are never added: the transcript
    is the source; hook marks count only when the transcript has no boundary at all."""
    return len(s.compactions) or len(_marks(hook_marks))


def observations(s: Session) -> list:
    total = s.eff or 1
    obs = []
    share = s.main.eff / total
    if share > MAIN_SHARE_LIMIT:
        obs.append(f"Main dialog share {share:.0%} (limit {MAIN_SHARE_LIMIT:.0%}): "
                   "part of the work could have gone to agents.")
    for p in s.participants:
        if p.avg_ctx > AVG_CTX_LIMIT:
            obs.append(f"{p.label}: average context {_k(p.avg_ctx)} (limit {_k(AVG_CTX_LIMIT)}) "
                       f"over {p.calls} calls — every step rereads a large context.")
    reps = repeated_reads(s)
    if reps:
        extra = sum(n - 1 for _, n in reps)
        obs.append(f"Files read repeatedly: {len(reps)} file(s), {extra} extra reads "
                   "(see section 4).")
    for a in s.agents:
        if "opus" in a.model.lower() and a.tool_calls <= OPUS_FEW_TOOLS:
            obs.append(f"{a.label} ({_md(a.agent_type)}) on opus made {a.tool_calls} tool "
                       "call(s) — sonnet might have been enough.")
    return [o[:1].upper() + o[1:] for o in obs] or [NO_REMARKS]


NO_REMARKS = "No remarks."


def render_report(s: Session, hook_marks: list) -> str:
    total_t = s.tokens
    total = s.eff or 1
    starts = [p.start for p in s.participants if p.start]
    ends = [p.end for p in s.participants if p.end]
    start, end = (min(starts) if starts else None), (max(ends) if ends else None)
    L = [f"# Token usage: session {s.sid[:8]}", "",
         f"- Session: `{s.sid}`",
         f"- Period: {_local(start)} – {_local(end)}"
         + (f" ({(end - start).total_seconds() / 60:.0f} min)" if start and end else ""),
         f"- Report created: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M')} "
         "(a snapshot for a session still running)",
         f"- Unit: {EFF_UNIT_TEXT}.", ""]
    cs_eff, diff, note = cost_state_check(s)
    if cs_eff is None:
        L += [f"- cost-state cross-check: not done — {note}.", ""]
    else:
        flag = f" {COST_FLAG}" if cost_flagged(diff) else ""
        d = _pct(diff) if diff is not None else "undefined (0 in the transcripts)"
        L += [f"- cost-state cross-check (the app's own count): {_n(cs_eff)} eff. tokens; "
              f"{note}; difference {d}{flag}. {DIFF_SIGN_TEXT}; "
              f"limit {COST_DIFF_LIMIT_PCT:g}%.", ""]
    unk = s.unknown
    if unk:
        ids = ", ".join(_md(k) for k, _ in unk.most_common(5)) + (" …" if len(unk) > 5 else "")
        L += [f"- Unknown models: {sum(unk.values())} calls ({ids}) priced as "
              f"{UNIT_MODEL}.", ""]
    if s.main.bad_lines or any(a.bad_lines for a in s.agents):
        L += [f"- Broken lines skipped: {sum(p.bad_lines for p in s.participants)}", ""]

    if s.parent_calls:
        par = ", ".join(x[:8] for x in s.parent_sessions)
        L += [f"- History copy: {s.parent_calls} calls ({_n(s.parent_eff)} eff. tokens) "
              f"belong to the parent session {par} (resume/fork) and are not in this "
              "session's total; only own calls are shown below.", ""]
    L += ["## 1. Totals by participant", "",
          "| Participant | Type | Task | Model | Calls | Tools | Avg context | Max context "
          "| Time, min | Eff. tokens | Share |",
          "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for p in sorted(s.participants, key=lambda x: -x.eff):
        typ = p.agent_type or "—"
        if p.copied_from:
            typ += f" (agent copy from {p.copied_from[:8]})"
        L.append(f"| {p.label} | {_md(typ)} | {_md(p.description or '—')} | "
                 f"{_md(p.model)} | {p.calls} | {p.tool_calls} | {_k(p.avg_ctx)} | {_k(p.max_ctx)} | "
                 f"{p.minutes:.0f} | {_n(p.eff)} | {p.eff / total:.0%} |")
    L.append(f"| **Total** | | | | {sum(p.calls for p in s.participants)} | "
             f"{sum(p.tool_calls for p in s.participants)} | | | | **{_n(total)}** | 100% |")
    L += ["", "Raw tokens:", "",
          "| Participant | input | output | cache-write | cache-read |", "|---|---:|---:|---:|---:|"]
    for p in s.participants:
        L.append(f"| {p.label} | " + " | ".join(_n(x) for x in p.tokens) + " |")
    L.append("| **Total** | " + " | ".join(_n(x) for x in total_t) + " |")

    L += ["", "## 2. Groups by WORKLOG tag", "",
          "| Tag | Participants | Eff. tokens | Share |", "|---|---|---:|---:|"]
    groups = group_by_tag(s)
    for tag, ps in sorted(groups.items(), key=lambda kv: -sum(p.eff for p in kv[1])):
        e = sum(p.eff for p in ps)
        L.append(f"| {_md('[wl:' + tag + ']') if tag else 'untagged'} | "
                 f"{', '.join(p.label for p in ps)} | {_n(e)} | {e / total:.0%} |")

    L += ["", "## 3. What bloated the context", "",
          "Size of tool results in characters (≈ tokens = characters / 4).", "",
          "| Tool | Results | Characters | ≈ tokens |", "|---|---:|---:|---:|"]
    cnt = Counter()
    for p in s.participants:
        for name, _ in p.results:
            cnt[name] += 1
    for name, size in sorted(tool_sizes(s).items(), key=lambda kv: -kv[1]):
        L.append(f"| {_md(name)} | {cnt[name]} | {_n(size)} | {_n(size / 4)} |")
    big = sorted(((size, name, p.label) for p in s.participants for name, size in p.results),
                 reverse=True)[:5]
    L += ["", "5 largest results:", "",
          "| Tool | Participant | Characters |", "|---|---|---:|"]
    for size, name, lab in big:
        L.append(f"| {_md(name)} | {lab} | {_n(size)} |")

    L += ["", "## 4. Repeated file reads", ""]
    reps = repeated_reads(s)
    if reps:
        L += ["| File | Times |", "|---|---:|"] + [f"| {_md(n)} | {c} |" for n, c in reps]
    else:
        L.append("None.")

    L += ["", "## 5. Context compactions", ""]
    marks = _marks(hook_marks)
    n_comp = compaction_count(s, marks)
    if n_comp:
        L += [f"Compactions: {n_comp}.", ""]
        if s.compactions and marks:
            L += [f"PreCompact hook marks: {len(marks)} — the same compactions as the transcript "
                  "records; not counted separately.", ""]
        L += ["| Source | Time | Trigger | Context before |", "|---|---|---|---:|"]
        for t, trig, pre in s.compactions:
            d = _ts(t)
            L.append(f"| record | {_local(d) if d else '?'} | {trig} | {_n(pre)} |")
        for m in ([] if s.compactions else marks):  # hook marks only as the fallback
            d = _ts(m.get("time"))
            trig = m.get("trigger") if isinstance(m.get("trigger"), str) else "?"
            ctx = m.get("context") if isinstance(m.get("context"), int) else 0
            L.append(f"| PreCompact hook | {_local(d) if d else '?'} | {_md(trig)} | {_n(ctx)} |")
    else:
        L.append("None.")

    obs = observations(s)
    if cost_flagged(diff):
        obs = [f"{COST_FLAG} cost-state differs from the transcripts by {_pct(diff)} "
               f"(limit {COST_DIFF_LIMIT_PCT:g}%): "
               + ("some of the app's calls are not visible in the transcripts." if diff > 0 else
                  "cost-state does not cover the whole session (cause not established; possibly "
                  "an app restart).")] + [o for o in obs if o != NO_REMARKS]
    L += ["", "## 6. Observations", ""] + [f"- {o}" for o in obs] + [""]
    # the whole report goes through mask(), as the digest does: agent descriptions and file
    # labels are free text and may hold a token-shaped string
    return mask("\n".join(L), frozenset({s.sid}))


def _join_map(d: dict) -> str:
    return ";".join(f"{re.sub(r'[=;\r\n]', '_', k)}={round(v)}"
                    for k, v in sorted(d.items(), key=lambda kv: -kv[1]) if round(v) > 0)


def _read_index_full(out: Path) -> tuple[list, list]:
    """(header, rows). An index written before a column existed loads with that column absent."""
    p = Path(out) / "index.csv"
    if not p.is_file():
        return [], []
    with open(p, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        rows = [row for row in r]
        return list(r.fieldnames or []), rows


def _read_index(out: Path) -> list:
    return _read_index_full(out)[1]


def update_index(out: Path, row: dict):
    """Insert or replace the row of row["session_id"] (one row per session). Atomic across
    processes: read-modify-write under out_lock, file swapped in by os.replace."""
    with out_lock(out):
        _update_index_locked(Path(out), row)


def _update_index_locked(out: Path, row: dict):
    old_fields, old_rows = _read_index_full(out)
    rows = [r for r in old_rows if r.get("session_id") != row["session_id"]]
    rows.append(row)
    rows.sort(key=lambda r: r.get("start") or "")
    # upgrade: current columns first, then any unknown column of the old file (kept, not dropped);
    # rows missing a column (e.g. `project` before it existed) get an empty value
    fields = CSV_FIELDS + [f for f in old_fields if f and f not in CSV_FIELDS]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, restval="", extrasaction="ignore",
                       lineterminator="\r\n")
    w.writeheader()
    w.writerows(rows)
    _atomic_write(out / "index.csv", buf.getvalue(), encoding="utf-8-sig")


def write_session_report(path: Path, out: Path, s: Session | None = None,
                         extra_cwd=None) -> Path:
    """Report + index row for one session; `extra_cwd` is the hook payload's working folder."""
    out = Path(out)
    s = s or analyze_session(Path(path))  # slow part: done before taking the lock
    keys = session_folder_keys(Path(path), extra_cwd)
    with out_lock(out):  # state read, report and index row form one step per session
        return _write_session_report_locked(path, out, s, keys)


def _write_session_report_locked(path: Path, out: Path, s: Session, keys=None) -> Path:
    st = load_state(out, s.sid)
    marks = st["compactions"]
    rec = _folder_record(keys, _stored_folders(st))
    if st.get(FOLDERS_KEY) != rec:  # store / refresh the folder hashes for --summary
        if rec is None:
            st.pop(FOLDERS_KEY, None)
        else:
            st[FOLDERS_KEY] = rec
        _atomic_write(_state_path(out, s.sid), json.dumps(st, ensure_ascii=False, indent=1))
    starts = [p.start for p in s.participants if p.start]
    ends = [p.end for p in s.participants if p.end]
    start = min(starts) if starts else None
    end = max(ends) if ends else None
    day = (start.astimezone() if start else
           datetime.fromtimestamp(Path(path).stat().st_mtime)).strftime("%Y-%m-%d")
    rp = out / "reports" / f"{day}_{s.sid[:8]}.md"
    for old in (out / "reports").glob(f"*_{s.sid[:8]}.md") if (out / "reports").is_dir() else []:
        if old != rp:
            old.unlink()
    _atomic_write(rp, render_report(s, marks))
    t = s.tokens
    total = s.eff or 1
    by_type = defaultdict(float)
    by_tag = defaultdict(float)
    for a in s.agents:
        by_type[a.agent_type] += a.eff
    for p in s.participants:
        by_tag[p.tag or "untagged"] += p.eff
    cs_eff, diff, _ = cost_state_check(s)
    update_index(out, {
        "session_id": s.sid,
        "start": start.astimezone().isoformat(timespec="seconds") if start else "",
        "end": end.astimezone().isoformat(timespec="seconds") if end else "",
        "duration_min": f"{(end - start).total_seconds() / 60:.0f}" if start and end else "",
        "main_model": s.main.model, "agents": len(s.agents),
        "calls": sum(p.calls for p in s.participants),
        "input_tokens": t[0], "output_tokens": t[1], "cache_write_tokens": t[2],
        "cache_read_tokens": t[3], "eff_tokens": round(s.eff), "eff_formula": FORMULA_VERSION,
        "main_eff_share": f"{s.main.eff / total:.3f}",
        "max_context": max(p.max_ctx for p in s.participants),
        "compactions": compaction_count(s, marks),
        "by_agent_type": _join_map(by_type), "by_tag": _join_map(by_tag),
        "report": str(rp.relative_to(out)).replace("\\", "/"),
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "parent_session": ";".join(s.parent_sessions), "parent_calls": s.parent_calls,
        "project": Path(path).parent.name,  # folder name only, never a path
        "cost_state_eff": round(cs_eff) if cs_eff is not None else "",
        "diff_pct": f"{round(diff, 1) + 0.0:.1f}" if diff is not None else "",
    })
    return rp


def _parse_map(s: str) -> dict:
    d = {}
    for part in (s or "").split(";"):
        if "=" in part:
            k, v = part.rsplit("=", 1)
            try:
                d[k] = float(v)
            except ValueError:
                pass
    return d


def _row_lookup(r) -> tuple[Path | None, bool]:
    """(transcript, gone) for an index row. The transcript is found and resolved with the hook's
    checks (a direct child of projects_dir()); None when it cannot be used: bad session id, a
    project value that is not a plain folder name, the file missing, or a link out of the
    projects folder. `gone` is True only for a valid row whose transcript no longer exists.
    Rows written before the project column are looked up in every project folder."""
    sid, proj = r.get("session_id") or "", r.get("project") or ""
    if not SID_RE.match(sid):
        return None, False
    try:
        if not proj:
            return _find_session(sid), False
        if proj in (".", "..") or re.search(r"[\\/:\x00-\x1f]", proj):
            return None, False  # a folder name only: never joined as a path with separators
        return _resolve(str(projects_dir() / proj / f"{sid}.jsonl"))[0], False
    except Rejected as e:
        return None, e.code == "not_found"
    except (OSError, ValueError, RuntimeError):
        return None, False


def _row_transcript(r) -> Path | None:
    return _row_lookup(r)[0]


ROW_SHOW, ROW_HIDE, ROW_UNVERIFIED = "show", "hide", "unverified"


def _row_check(r, out: Path) -> str:
    """ROW_SHOW unless the row must not be shown or counted: its project is on the exclude list
    NOW (also if it was added after the row was recorded). With the transcript present its
    working folders are re-read; once Claude Code has deleted it, the folder hashes stored in the
    session's state file are matched against the list instead. Fails closed (ROW_HIDE) like the
    hook and the digest: the common module missing, an unreadable list, an invalid row, or a
    session with no known working folder. A deleted transcript without stored hashes gives
    ROW_UNVERIFIED (hidden too, but counted in the summary)."""
    if common is None:
        return ROW_HIDE
    tp, gone = _row_lookup(r)
    if tp is not None:
        return ROW_HIDE if project_excluded(tp) else ROW_SHOW
    if not gone:
        return ROW_HIDE
    rec = _stored_folders(load_state(out, r["session_id"]))
    if rec is None:
        return ROW_UNVERIFIED
    return ROW_HIDE if _hashes_excluded(rec) else ROW_SHOW


def _legacy_map(d: dict) -> dict:
    """Map keys written by older versions (Russian labels) to their current English value."""
    out = defaultdict(float)
    for k, v in d.items():
        out[LEGACY_LABELS.get(k, k)] += v
    return out


def build_summary(out: Path, project: str | None = None) -> str:
    """Summary over index.csv; `project` (a folder name) keeps only that project's rows. Rows of
    excluded projects are dropped first (`_row_check`), so they are neither shown nor counted."""
    out = Path(out)
    all_rows = _read_index(out)
    if project is not None:
        all_rows = [r for r in all_rows if (r.get("project") or "") == project]
    checks = [_row_check(r, out) for r in all_rows]
    unverified = checks.count(ROW_UNVERIFIED)
    all_rows = [r for r, c in zip(all_rows, checks) if c == ROW_SHOW]
    unverified_line = (f"- Hidden: {unverified} session(s) whose transcript was deleted before "
                       "folder hashes were stored; the exclude list cannot be checked for them."
                       if unverified else None)
    if not all_rows:
        return ("# Token usage summary\n\nNo sessions to show.\n"
                + (f"\n{unverified_line}\n" if unverified_line else ""))
    # rows written by another formula version are never added to current numbers: they get
    # their own block at the end instead
    rows = [r for r in all_rows if r.get("eff_formula") == str(FORMULA_VERSION)]
    old_rows = [r for r in all_rows if r.get("eff_formula") != str(FORMULA_VERSION)]
    old = len(old_rows)
    stale = {id(r) for r in all_rows if _row_stale(r)}
    grand = sum(float(r.get("eff_tokens") or 0) for r in rows) or 1
    types = defaultdict(lambda: [0.0, 0])
    tags = defaultdict(lambda: [0.0, 0])
    projects = defaultdict(lambda: [0.0, 0])
    main_total = 0.0
    for r in rows:
        e = float(r.get("eff_tokens") or 0)
        main_total += e * float(r.get("main_eff_share") or 0)
        pr = projects[r.get("project") or NO_PROJECT]
        pr[0] += e
        pr[1] += 1
        for k, v in _legacy_map(_parse_map(r.get("by_agent_type"))).items():
            types[k][0] += v
            types[k][1] += 1
        for k, v in _parse_map(r.get("by_tag")).items():
            tags[k][0] += v
            tags[k][1] += 1
    L = ["# Token usage summary", "",
         f"- Unit: {EFF_UNIT_TEXT}.",
         f"- Sessions: {len(rows)}; total eff. tokens: {_n(grand)}; "
         f"of them main dialog: {main_total / grand:.0%}"]
    if old:
        L.append(f"- Not counted: {old} session(s) computed by another formula version or "
                 "without one; their numbers are not comparable with current ones and are shown "
                 "in a separate block at the end; recompute: usage_report.py --all.")
    if stale:
        L.append(f"- stale rows: {len(stale)} — the transcript changed after the row was written "
                 "(the session was probably still running); their numbers are a snapshot, "
                 "updated by the next hook or usage_report.py --all.")
    if unverified_line:
        L.append(unverified_line)
    L.append(f"- cost-state cross-check: {DIFF_SIGN_TEXT}; {COST_FLAG} — difference above "
             f"{COST_DIFF_LIMIT_PCT:g}%; \"—\" — no cross-check (the reason is in the session "
             "report).")
    L += ["", "## By project", "",
          "| Project | Sessions | Eff. tokens | Share |", "|---|---:|---:|---:|"]
    for k, (v, n) in sorted(projects.items(), key=lambda kv: -kv[1][0]):
        L.append(f"| {_md(k)} | {n} | {_n(v)} | {v / grand:.0%} |")
    L += ["",
         "## Most expensive agent types", "",
         "| Agent type | Sessions | Eff. tokens | Share |", "|---|---:|---:|---:|"]
    for k, (v, n) in sorted(types.items(), key=lambda kv: -kv[1][0])[:15]:
        L.append(f"| {_md(k)} | {n} | {_n(v)} | {v / grand:.0%} |")
    L += ["", "## Most expensive tasks (WORKLOG tags)", "",
          "| Tag | Sessions | Eff. tokens | Share |", "|---|---|---:|---:|"]
    for k, (v, n) in sorted(tags.items(), key=lambda kv: -kv[1][0])[:15]:
        L.append(f"| {'untagged' if k == 'untagged' else _md('[wl:' + k + ']')} | {n} | "
                 f"{_n(v)} | {v / grand:.0%} |")
    L += ["", "## Sessions over time", "",
          "| Start | Project | Session | Min | Agents | Eff. tokens | Main share | Max context "
          "| cost-state | Compactions |",
          "|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        L.append(f"| {_row_start(r)} | {_md(r.get('project') or NO_PROJECT)} | "
                 f"{_row_sid(r, stale)} | {r.get('duration_min', '')} | {r.get('agents', '')} | "
                 f"{_n(_num(r.get('eff_tokens')))} | "
                 f"{_num(r.get('main_eff_share')):.0%} | {_k(_num(r.get('max_context')))} | "
                 f"{_row_diff(r)} | {r.get('compactions', '')} |")
    if old_rows:
        L += ["", OLD_BLOCK_TITLE, "",
              "Computed by another formula version or without one: the numbers are not "
              "comparable with current ones and are not in the totals above. Recompute: "
              "usage_report.py --all.", "",
              "| Start | Project | Session | Formula version | Eff. tokens (by its own formula) |",
              "|---|---|---|---|---:|"]
        for r in sorted(old_rows, key=lambda x: x.get("start") or ""):
            L.append(f"| {_row_start(r)} | {_md(r.get('project') or NO_PROJECT)} | "
                     f"{_row_sid(r, stale)} | {_md(r.get('eff_formula') or 'none')} | "
                     f"{_n(_num(r.get('eff_tokens')))} |")
    return "\n".join(L) + "\n"


OLD_BLOCK_TITLE = "## Rows of an old formula (not in the totals above)"
STALE_SLACK_S = 1  # `generated` is written with whole seconds


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _row_start(r) -> str:
    return _md((r.get("start") or "?")[:16].replace("T", " "))


def _row_sid(r, stale: set) -> str:
    return _md((r.get("session_id") or "")[:8]) + (" stale" if id(r) in stale else "")


def _row_diff(r) -> str:
    try:
        d = float(r.get("diff_pct") or "")
    except ValueError:
        return "—"
    if not abs(d) < float("inf"):  # nan/inf from a hand-edited index
        return "—"
    return _pct(d) + (f" {COST_FLAG}" if cost_flagged(d) else "")


def _row_stale(r) -> bool | None:
    """True when the row's transcript was written after the row (a live session's snapshot);
    None when that cannot be told (no project column, odd name, no transcript)."""
    proj, sid, gen = r.get("project") or "", r.get("session_id") or "", _ts(r.get("generated"))
    if (gen is None or not SID_RE.match(sid) or proj in ("", ".", "..")
            or re.search(r"[\\/:\x00-\x1f]", proj)):
        return None  # a folder name only: never joined as a path with separators
    try:
        m = (projects_dir() / proj / f"{sid}.jsonl").stat().st_mtime
    except OSError:
        return None
    return m > gen.timestamp() + STALE_SLACK_S


def _project_folders() -> list:
    base = projects_dir()
    try:
        return sorted(d for d in base.iterdir() if d.is_dir())
    except OSError:
        return []


def run_all(root: Path | None, out: Path) -> int:
    """Report every transcript of `root` (one project folder), or of every project folder
    under projects_dir() when `root` is None. Excluded projects are skipped silently."""
    n = 0
    folders = [Path(root)] if root is not None else _project_folders()
    for folder in folders:
        for p in sorted(folder.glob("*.jsonl")):
            try:
                rp = validate_transcript(str(p), root) if root is not None else _resolve(str(p))[0]
                if project_excluded(rp):
                    continue
                write_session_report(rp, out)
                n += 1
            except Exception as e:  # keep going; log without content
                log_error(out, "all", p.stem, e)
    return n


# ---------------------------------------------------------------- hook

def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _append(path: Path, line: str):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def log_error(out: Path, mode: str, sid: str, e: BaseException):
    code = e.code if isinstance(e, Rejected) else ""
    tb = traceback.extract_tb(e.__traceback__)
    lineno = tb[-1].lineno if tb else 0
    sid = sid if isinstance(sid, str) and SID_RE.match(sid) else "-"
    _append(Path(out) / "errors.log",
            f"{_now()}\t{mode}\t{sid}\t{type(e).__name__}\t{code}\tline {lineno}")


def _clean(v) -> str:
    return v if isinstance(v, str) and TOKEN_RE.match(v) else ("-" if v in (None, "") else "?")


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def _absolute_path(tp) -> Path:
    if not isinstance(tp, str) or not tp:
        raise Rejected("no_path")
    p = Path(tp)
    if not p.is_absolute():
        raise Rejected("relative_path")
    if ".." in p.parts:  # refused even if it would resolve back inside
        raise Rejected("outside_root")
    return p


def _check_name(rp: Path) -> Path:
    if rp.suffix != ".jsonl" or not SID_RE.match(rp.stem):
        raise Rejected("bad_name")
    if not rp.is_file():
        raise Rejected("not_found")
    return rp


def _projects_forms() -> list:
    """projects_dir() as written and fully resolved (the local profile only)."""
    base = projects_dir()
    forms = [Path(os.path.abspath(base))]
    try:
        forms.append(base.resolve())
    except (OSError, RuntimeError, ValueError):
        pass
    return forms


def _resolve(tp) -> tuple[Path, Path]:
    """(resolved transcript, its project folder); the folder must be a DIRECT child of
    projects_dir() after resolving every symlink/junction, else Rejected("outside_root")."""
    p = _absolute_path(tp)
    # lexical check first: a path that does not even name a folder of projects_dir() is refused
    # before anything touches it (resolve() opens the file; on a UNC path that is a network call)
    if not any(_same(p.parent.parent, b) for b in _projects_forms()):
        raise Rejected("outside_root")
    try:
        rp = p.resolve()
        base = projects_dir().resolve()
    except (OSError, RuntimeError, ValueError):
        raise Rejected("outside_root") from None
    if _same(rp.parent, base) or not _same(rp.parent.parent, base):
        raise Rejected("outside_root")
    return _check_name(rp), rp.parent


def resolve_root(transcript_path) -> Path:
    """Project folder of a transcript: its parent, accepted only as a direct child of
    <home>/.claude/projects (fully resolved). Raises Rejected with a short code otherwise."""
    return _resolve(transcript_path)[1]


def validate_transcript(tp, root: Path) -> Path:
    """Explicit --root: the transcript must lie directly in `root` (fully resolved)."""
    p = _absolute_path(tp)
    rp = p.resolve()
    rroot = Path(root).resolve()
    if not rp.is_relative_to(rroot) or rp.parent != rroot:
        raise Rejected("outside_root")
    return _check_name(rp)


# ---------------------------------------------------------------- privacy switches

def default_out() -> Path | None:
    """<DATA_DIR>/usage, DATA_DIR as the agent-stack hooks resolve it; None without the module."""
    return common.data_dir() / "usage" if common is not None else None


def _transcript_cwds(path: Path) -> tuple[set, bool]:
    """Distinct working folders recorded in a transcript, and whether the cap was exceeded.
    Values are only compared against the exclude list or hashed, never stored or logged."""
    found: set = set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"cwd"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            cwd = rec.get("cwd") if isinstance(rec, dict) else None
            if isinstance(cwd, str) and cwd and cwd not in found:
                if len(found) >= MAX_CWDS:
                    return found, True
                found.add(cwd)
    return found, False


def project_excluded(transcript: Path, extra_cwd=None) -> bool:
    """True if the session must not be recorded: one of its working folders (from the transcript
    and, in hook mode, the payload `cwd`) is on the agent-stack exclude list. Uses
    agent_stack_common.is_excluded, so an unreadable list counts as excluded. Fails closed (True)
    when the module is missing, no working folder is known, or anything goes wrong."""
    if common is None:
        return True
    try:
        dd = common.data_dir()
        cwds = _session_cwds(transcript, extra_cwd)
        if cwds is None:
            return True
        return any(common.is_excluded(dd, c) for c in cwds)
    except Exception:  # noqa: BLE001
        return True


def _session_cwds(transcript: Path, extra_cwd=None) -> set | None:
    """Working folders of every participant of a session (the main transcript, each subagent
    transcript in <sid>/subagents, and the hook payload `cwd`); None when they are not fully
    known (over the cap, none, or a relative one): callers then fail closed. A subagent file that
    cannot be read raises, which the callers also treat as excluded."""
    transcript = Path(transcript)
    cwds, overflow = _transcript_cwds(transcript)
    if overflow:
        return None
    sub = transcript.parent / transcript.stem / "subagents"
    if sub.is_dir():
        for ap in sorted(sub.glob("agent-*.jsonl")):
            found, overflow = _transcript_cwds(ap)
            cwds |= found
            if overflow or len(cwds) > MAX_CWDS:
                return None
    if isinstance(extra_cwd, str) and extra_cwd:
        cwds.add(extra_cwd)
    if not cwds or any(not os.path.isabs(c) for c in cwds):
        return None
    return cwds


def session_folder_keys(transcript: Path, extra_cwd=None) -> set | None:
    """common.folder_keys of every working folder of the session (each folder and its parents,
    normalized as the exclude list is); None when the folders are not fully known, the common
    module lacks the helper, or anything goes wrong. Only ever stored hashed."""
    try:
        cwds = _session_cwds(transcript, extra_cwd)
        if cwds is None:
            return None
        return set().union(*(common.folder_keys(c) for c in cwds))
    except Exception:  # noqa: BLE001
        return None


def _hook_out(out_dir) -> Path | None:
    """Output folder for the hook, or None when nothing may be written (module missing,
    logging off, or the folder path goes through a symlink/junction)."""
    if common is None:
        return None
    dd = common.data_dir()
    if not common.logging_enabled(dd):
        return None
    out = Path(out_dir) if out_dir else dd / "usage"
    try:
        for p in (out / "index.csv", out / "reports" / "x", out / "state" / "x"):
            common.check_no_reparse(p, dd)
    except OSError:  # ReparsePointError is an OSError
        return None
    return out


def hook_main(data: bytes, out_dir: Path | None = None) -> int:
    """Hook entry. Never raises, never prints. Returns 0.

    Writes nothing at all (not even hook-events.log/errors.log) when logging is off, the
    common module is missing, or the session's project is excluded."""
    try:
        out = _hook_out(out_dir)
    except BaseException:  # noqa: BLE001
        out = None
    if out is None:
        return 0
    sid = "-"
    try:
        payload = {}
        parse_err = None
        try:
            payload = json.loads(data.decode("utf-8")) if data else {}
        except (ValueError, UnicodeDecodeError) as e:
            parse_err = e
        if not isinstance(payload, dict):
            payload = {}
        event = _clean(payload.get("hook_event_name"))
        trig = _clean(payload.get("trigger") if "trigger" in payload else payload.get("reason"))
        raw_sid = payload.get("session_id")
        sid = raw_sid if isinstance(raw_sid, str) and SID_RE.match(raw_sid) else "-"
        tp = payload.get("transcript_path")
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd and common.is_excluded(common.data_dir(), cwd):
            return 0  # excluded by the payload alone: even a rejected path leaves no trace
        path, rejected = None, None
        if parse_err is None:
            try:
                path = _resolve(tp)[0]
            except Rejected as e:
                rejected = e
            if path is not None and project_excluded(path, payload.get("cwd")):
                return 0  # excluded project: leave no trace, not even the event line
        # only a validated transcript is ever touched: an unchecked path (e.g. a UNC one) would
        # make even an existence check contact another machine
        existed = "yes" if path is not None else "no"
        _append(out / "hook-events.log", f"{_now()}\t{event}\t{trig}\t{sid}\t{existed}")
        if parse_err is not None:
            raise Rejected("bad_stdin")
        if rejected is not None:
            raise rejected
        s = analyze_session(path)
        with out_lock(out):  # mark + report + index row: one step; busy lock -> errors.log
            if event == "PreCompact":
                add_compaction_mark(out, s, trig)
            write_session_report(path, out, s, payload.get("cwd"))
    except BaseException as e:  # noqa: BLE001 — the hook must never fail
        try:
            log_error(out, "hook", sid, e)
        except BaseException:  # noqa: BLE001
            pass
    return 0


def _hook_cli():
    devnull = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stderr = devnull
    timer = threading.Timer(HOOK_DEADLINE_S, lambda: os._exit(0))
    timer.daemon = True
    timer.start()
    try:
        data = sys.stdin.buffer.read(MAX_STDIN) if sys.stdin else b""
    except BaseException:  # noqa: BLE001
        data = b""
    hook_main(data)  # the root comes from transcript_path and the out dir is fixed on the hook path
    os._exit(0)


def _find_session(sid: str) -> Path:
    """Transcript `<sid>.jsonl` in any project folder (same checks as the hook)."""
    for folder in _project_folders():
        cand = folder / f"{sid}.jsonl"
        if cand.is_file():
            return _resolve(str(cand))[0]
    raise Rejected("not_found")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--hook" in argv:
        _hook_cli()
    import argparse
    ap = argparse.ArgumentParser(description="Token usage report per session.")
    ap.add_argument("session", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--root", default=None,
                    help="transcript folder of one project (default: all projects)")
    ap.add_argument("--out", default=None, help="output folder (default: <DATA_DIR>/usage)")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    root = Path(a.root) if a.root else None
    out = Path(a.out) if a.out else default_out()
    if out is None:
        print("Error: no_common (agent_stack_common.py not found next to hooks)")
        return 1
    if common is None:  # the exclude list cannot be checked: refuse to record or show anything
        print("Error: no_common (the exclude list cannot be checked)")
        return 1
    if a.summary:
        txt = build_summary(out, root.name if root is not None else None)
        _atomic_write(out / "summary.md", txt)
        print(txt)
        return 0
    if a.all:
        print(f"Reports: {run_all(root, out)}")
        return 0
    if not a.session or not SID_RE.match(a.session):
        ap.error("a session id, --all or --summary is required")
    try:
        if root is not None:
            path = validate_transcript(str(root.resolve() / f"{a.session}.jsonl"), root)
        else:
            path = _find_session(a.session)
        if project_excluded(path):
            raise Rejected("excluded")
        rp = write_session_report(path, out)
    except Rejected as e:  # incl. index_locked: another run holds the output lock
        print(f"Error: {e.code}")
        return 1
    print(rp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
