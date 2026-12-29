"""The seven installable parts and the files each one installs (see docs/install-common.md).

Tests, `__pycache__` and README files are never installed. Destinations are POSIX paths relative to
`.claude`; files under `common/commands` and `common/agents` are rendered (tokens and part blocks),
all others are copied byte for byte (`<DATA_DIR>` in agent and skill texts is not a token).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PART_NAMES = ("jvm", "local-ai", "llm-app", "web", "logging", "guard", "tokens")
REQUIRES = {"tokens": {"logging"}}
# Default answer per part: True = yes, False = no, None = no default (the user must answer).
DEFAULTS = {"jvm": None, "local-ai": None, "llm-app": False, "web": False, "logging": True, "guard": True,
            "tokens": False}
# Skill folders of other packs that `llm-app` and `web` install too (reused, not copied into their folders).
AI_APP_SHARED_SKILLS = (("local-ai", "ai-app-security"),)
# Parts whose agents and instructions the prompt-engineer agent and /commit serve.
AGENT_PARTS = {"jvm", "local-ai", "llm-app", "web"}
# Parts whose agents rely on a frontmatter hook barrier (retro-analyst, token-analyst).
ANALYST_PARTS = {"logging", "tokens"}
# Parts that add hooks to settings.json (same values as settings.SCRIPT_PARTS).
HOOK_PARTS = {"logging", "guard", "tokens"}

HOOKS = "agent-stack/hooks"
_SUPPORT = ("agent_stack_common.py", "agent_stack_cli.py", "state_tool.py", "session_recover.py")
_LOGGING_HOOKS = ("agent_stack_common.py", "agent_log.py", "agent_stack_cli.py", "state_tool.py",
                  "session_recover.py", "retro_digest.py", "retro_guard.py", "review_reminder.py")
DANGER_BAND = f"{HOOKS}/mods/danger-band"
# Listed by hand: the mod's test and tsconfig.json stay in the repository.
_DANGER_BAND_FILES = (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/register.tsx", "types/index.d.ts")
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


def files_for(repo: Path, parts: set[str], danger_band: bool = False) -> list[FileSpec]:
    """`danger_band` adds the danger card mod and counts only together with the guard part."""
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
    if "web" in parts:
        specs += _agents(repo, "web")
    if parts & {"llm-app", "web"}:
        for pack, skill in AI_APP_SHARED_SKILLS:
            specs += _skills(repo, pack, skill)
    if parts & {"jvm", "local-ai"}:
        specs += [_common(repo, "commands", "memorize.md"), _common(repo, "commands", "memorize-clear.md")]
    if parts & AGENT_PARTS:
        specs += [_common(repo, "agents", "prompt-engineer.md"), _common(repo, "commands", "commit.md")]
    if "logging" in parts:
        specs += _hooks(repo, _LOGGING_HOOKS) + [_delegation(repo)]
        specs += [_common(repo, "commands", "privacy.md"), _common(repo, "commands", "retro-review.md"),
                  _common(repo, "commands", "review-reminder.md"), _common(repo, "agents", "retro-analyst.md")]
    if "guard" in parts:
        specs.append(FileSpec(repo / "common" / "hooks" / "github_guard" / "github_guard.py",
                              f"{HOOKS}/github_guard/github_guard.py", False))
        # explain_guard is standalone; skill_guard loads github_guard/github_guard.py next to it.
        specs += _hooks(repo, ("explain_guard.py", "skill_guard.py"))
        specs.append(_common(repo, "commands", "explain.md"))
        if danger_band:
            mod = repo / "common" / "hooks" / "mods" / "danger-band"
            specs += [FileSpec(mod / n, f"{DANGER_BAND}/{n}", False) for n in _DANGER_BAND_FILES]
    if "tokens" in parts:
        specs += [FileSpec(repo / "common" / "usage" / n, f"{HOOKS}/{n}", False) for n in _TOKEN_SCRIPTS]
        specs += [_common(repo, "commands", "token-review.md"), _common(repo, "agents", "token-analyst.md")]
    unique: dict[str, FileSpec] = {}
    for spec in specs:
        unique.setdefault(spec.dest, spec)
    return sorted(unique.values(), key=lambda s: s.dest)
