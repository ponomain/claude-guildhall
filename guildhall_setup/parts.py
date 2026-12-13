"""The six installable parts and the files each one installs.

Sources follow the spec table and the manual install docs (docs/install-common.md,
docs/swap-in.md, docs/swap-in-local-ai.md). Tests, `__pycache__` and README files are never
installed; the guard installs only `github_guard.py` and `explain_guard.py` (both standalone). `jvm` and `local-ai` also install the helper
scripts their commands call (`state_tool.py`, `session_recover.py`, `agent_stack_cli.py` and the
shared module) and `DELEGATION.md`, but add no hooks. Either of them installs `commands/memorize.md`,
which saves the notes of both stacks. `llm-app` installs only its agents and skills plus
`local-ai/skills/ai-app-security`: no command, hooks or scripts. Any of the three installs the
generic agent `agents/prompt-engineer.md` once.
`commands/guildhall.md` is installed with every selection.

Destinations are POSIX-style paths relative to the user-level `.claude` folder. Files under
`common/commands` and `common/agents` are rendered (tokens and part blocks); all others are copied
byte for byte (the agent and skill texts use `<DATA_DIR>` as a runtime word, not a token).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PART_NAMES = ("jvm", "local-ai", "llm-app", "logging", "guard", "tokens")
REQUIRES = {"tokens": {"logging"}}
# Default answer per part: True = yes, False = no, None = no default (the user must answer).
DEFAULTS = {"jvm": None, "local-ai": None, "llm-app": False, "logging": True, "guard": True, "tokens": False}
# Skill folders of other packs that `llm-app` installs too (reused, not copied into llm-app/).
LLM_APP_SHARED_SKILLS = (("local-ai", "ai-app-security"),)
# Parts whose agents rely on a frontmatter hook barrier (retro-analyst, token-analyst).
ANALYST_PARTS = {"logging", "tokens"}
# Parts that add hooks to settings.json (same values as settings.SCRIPT_PARTS).
HOOK_PARTS = {"logging", "guard", "tokens"}

HOOKS = "agent-stack/hooks"
_SUPPORT = ("agent_stack_common.py", "agent_stack_cli.py", "state_tool.py", "session_recover.py")
_LOGGING_HOOKS = ("agent_stack_common.py", "agent_log.py", "agent_stack_cli.py", "state_tool.py",
                  "session_recover.py", "retro_digest.py", "retro_guard.py")
_TOKEN_SCRIPTS = ("usage_report.py", "token_digest.py", "advice_guard.py")
_SKIP_NAMES = {"README.md", "__pycache__", "tests"}


@dataclass(frozen=True)
class FileSpec:
    src: Path
    dest: str
    render: bool


def resolve(selected: set[str]) -> set[str]:
    unknown = set(selected) - set(PART_NAMES)
    if unknown:
        raise ValueError(f"unknown part(s): {', '.join(sorted(unknown))}; known: {', '.join(PART_NAMES)}")
    out = set(selected)
    for part in list(out):
        out |= REQUIRES.get(part, set())
    return out


def _skipped(path: Path, base: Path) -> bool:
    rel = path.relative_to(base).parts
    return any(p in _SKIP_NAMES or p.startswith(".") for p in rel) or path.suffix == ".pyc"


def _agents(repo: Path, pack: str) -> list[FileSpec]:
    folder = repo / pack / "agents"
    return [FileSpec(p, f"agents/{p.name}", False) for p in sorted(folder.glob("*.md")) if not _skipped(p, folder)]


def _skills(repo: Path, pack: str, only: str | None = None) -> list[FileSpec]:
    folder = repo / pack / "skills"
    out = []
    for p in sorted((folder / only if only else folder).rglob("*")):
        if p.is_file() and not _skipped(p, folder):
            out.append(FileSpec(p, "skills/" + p.relative_to(folder).as_posix(), False))
    return out


def _hooks(repo: Path, names: tuple[str, ...]) -> list[FileSpec]:
    return [FileSpec(repo / "common" / "hooks" / n, f"{HOOKS}/{n}", False) for n in names]


def _common(repo: Path, kind: str, name: str) -> FileSpec:
    return FileSpec(repo / "common" / kind / name, f"{kind}/{name}", True)


def _delegation(repo: Path) -> FileSpec:
    return FileSpec(repo / "common" / "DELEGATION.md", "agent-stack/DELEGATION.md", False)


def files_for(repo: Path, parts: set[str]) -> list[FileSpec]:
    parts = resolve(parts)
    specs: list[FileSpec] = [_common(repo, "commands", "guildhall.md")]
    if "jvm" in parts:
        specs += _agents(repo, "jvm-backend") + _skills(repo, "jvm-backend")
        specs.append(FileSpec(repo / "jvm-backend" / "COMMERCIAL.md", "jvm-backend/COMMERCIAL.md", False))
        specs += [_common(repo, "commands", "jvm.md"), _delegation(repo)] + _hooks(repo, _SUPPORT)
    if "local-ai" in parts:
        specs += _agents(repo, "local-ai") + _skills(repo, "local-ai")
        specs.append(FileSpec(repo / "local-ai" / "LOCAL-AI-COMMON.md", "local-ai/LOCAL-AI-COMMON.md", False))
        specs += [_common(repo, "commands", "local-ai.md"), _delegation(repo)] + _hooks(repo, _SUPPORT)
    if "llm-app" in parts:
        specs += _agents(repo, "llm-app") + _skills(repo, "llm-app")
        for pack, skill in LLM_APP_SHARED_SKILLS:
            specs += _skills(repo, pack, skill)
    if parts & {"jvm", "local-ai"}:
        specs.append(_common(repo, "commands", "memorize.md"))
    if parts & {"jvm", "local-ai", "llm-app"}:
        specs.append(_common(repo, "agents", "prompt-engineer.md"))
    if "logging" in parts:
        specs += _hooks(repo, _LOGGING_HOOKS) + [_delegation(repo)]
        specs += [_common(repo, "commands", "privacy.md"), _common(repo, "commands", "retro-review.md"),
                  _common(repo, "agents", "retro-analyst.md")]
    if "guard" in parts:
        specs.append(FileSpec(repo / "common" / "hooks" / "github_guard" / "github_guard.py",
                              f"{HOOKS}/github_guard/github_guard.py", False))
        specs += _hooks(repo, ("explain_guard.py",))  # standalone: needs no shared module
    if "tokens" in parts:
        specs += [FileSpec(repo / "common" / "usage" / n, f"{HOOKS}/{n}", False) for n in _TOKEN_SCRIPTS]
        specs += [_common(repo, "commands", "token-review.md"), _common(repo, "agents", "token-analyst.md")]
    unique: dict[str, FileSpec] = {}
    for spec in specs:
        unique.setdefault(spec.dest, spec)
    return sorted(unique.values(), key=lambda s: s.dest)
