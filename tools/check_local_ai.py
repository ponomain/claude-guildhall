#!/usr/bin/env python3
"""Checker for the generic local-AI agent set under <root>/local-ai (rules R25-R32).

Stdlib only; no network, no file writes. Called from check_agents.main when
<root>/local-ai/agents exists; check_agents is imported here, never the reverse
at module level. Standalone: check_local_ai.py <repo_root> [--private DIR]
(same private-folder rules as check_agents.py: R32 baseline and the private R28
patterns run only with it).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# -I drops the script directory from sys.path; add it so the sibling module resolves.
_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from check_agents import (  # noqa: E402
    SKIP_NOTE,
    Finding,
    PrivateData,
    _frontmatter_name,
    _frontmatter_tools,
    _personal_findings,
    _read_lines,
    _rel,
    parse_cli,
)

MAX_LOCAL_AI_AGENT_BYTES = 20480
MAX_COMMON_BYTES = 6144
COMMON_NAME = "LOCAL-AI-COMMON.md"
USER_PATH = "~/.claude/local-ai/"

_AGENT_REF = re.compile(r"local-ai-app-[a-z0-9]+(?:-[a-z0-9]+)*")
# Skills (not agents) that share the local-ai-app- prefix.
R26_SKILL_NAMES = {"local-ai-app-gui", "local-ai-app-packaging"}
_SKILL_REF = re.compile(r"`([\w.:-]+)`\s+skill\b")
_EXTERNAL = re.compile(r"\bexternal\b", re.I)
_HEADING_SCOPE = re.compile(r"^## Scope\s*$", re.M)
_HEADING_RULES = re.compile(r"^## Rules\s*$", re.M)

# Source-project and machine-specific details must not leak into the generic agents.
# Generic patterns only; author-specific ones come from the private folder (scope "local-ai").
_FORBIDDEN = [
    ("date", re.compile(r"\b20\d\d-\d\d-\d\d\b")),
]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _content_files(local: Path) -> list[Path]:
    """Agents, COMMON and skill files that carry instructions (R26/R28/R31 scope)."""
    files = sorted((local / "agents").glob("*.md"))
    common = local / COMMON_NAME
    if common.is_file():
        files.append(common)
    skills = local / "skills"
    if skills.is_dir():
        files.extend(sorted(p for p in skills.rglob("*") if p.is_file()))
    return files


def _check_agent_file(root: Path, path: Path, baseline_dir: Path | None) -> list[Finding]:
    fname = _rel(root, path)
    text = _text(path)
    out: list[Finding] = []
    name = _frontmatter_name(text)
    if name != path.stem:
        out.append(Finding("R25", fname, "frontmatter name does not match file name"))
    size = path.stat().st_size
    if size > MAX_LOCAL_AI_AGENT_BYTES:
        out.append(Finding("R25", fname, f"{size} bytes exceeds {MAX_LOCAL_AI_AGENT_BYTES}"))
    if COMMON_NAME not in text:
        out.append(Finding("R29", fname, f"does not reference {COMMON_NAME}"))
    base = baseline_dir / path.name if baseline_dir is not None else None
    if base is not None and base.is_file():
        base_tools = _frontmatter_tools(_text(base))
        if base_tools is not None and _frontmatter_tools(text) != base_tools:
            out.append(Finding("R32", fname, "tools line differs from baseline"))
    return out


def _check_common_shape(root: Path, path: Path) -> list[Finding]:
    fname = _rel(root, path)
    text = _text(path)
    out: list[Finding] = []
    size = path.stat().st_size
    if size > MAX_COMMON_BYTES:
        out.append(Finding("R30", fname, f"{size} bytes exceeds {MAX_COMMON_BYTES}"))
    if not _HEADING_SCOPE.search(text):
        out.append(Finding("R30", fname, "missing heading '## Scope'"))
    if not _HEADING_RULES.search(text):
        out.append(Finding("R30", fname, "missing heading '## Rules'"))
    if USER_PATH not in text:
        out.append(Finding("R30", fname, f"missing user-path rule ({USER_PATH})"))
    return out


def _check_invariants(root: Path, local: Path) -> list[Finding]:
    inv_path = root / "tools" / "invariants-local-ai.json"
    if not inv_path.is_file():
        return []
    invariants = json.loads(inv_path.read_text(encoding="utf-8"))
    out: list[Finding] = []
    for key, phrases in invariants.items():
        target = local / COMMON_NAME if key == "_common" else local / "agents" / f"{key}.md"
        if not target.is_file():
            out.append(Finding("R27", _rel(root, target), f"invariant target file missing: {target.name}"))
            continue
        haystack = " ".join(_text(target).split())
        for phrase in phrases:
            if " ".join(phrase.split()) not in haystack:
                out.append(Finding("R27", _rel(root, target), f"invariant missing: {phrase[:60]}"))
    return out


def _external_names(root: Path) -> list[str]:
    plugins = root / "docs" / "plugins.md"
    if not plugins.is_file():
        return []
    return [ln for ln in _read_lines(plugins) if _EXTERNAL.search(ln)]


def check_local_ai(root: Path, private: PrivateData | None = None) -> list[Finding]:
    """R25-R32. With `private`: R32 against its local-ai baseline and its "local-ai" R28 patterns."""
    root = Path(root)
    local = root / "local-ai"
    agents_dir = local / "agents"
    if not agents_dir.is_dir():
        return []
    findings: list[Finding] = []
    baseline_dir = private.local_ai_baseline if private else None
    r28_patterns = [*_FORBIDDEN, *(private.scope("local-ai") if private else ())]
    agent_files = sorted(agents_dir.glob("*.md"))
    stems = {p.stem for p in agent_files}
    skills_root = local / "skills"
    skill_names = set(R26_SKILL_NAMES)
    if skills_root.is_dir():
        skill_names |= {p.name for p in skills_root.iterdir() if p.is_dir()}
    for path in agent_files:
        findings.extend(_check_agent_file(root, path, baseline_dir))
    common = local / COMMON_NAME
    if common.is_file():
        findings.extend(_check_common_shape(root, common))
    findings.extend(_check_invariants(root, local))

    external_lines = _external_names(root)
    for path in _content_files(local):
        fname = _rel(root, path)
        lines = _read_lines(path)
        findings.extend(_personal_findings(fname, lines, rule="R28", patterns=r28_patterns))
        text = "\n".join(lines)
        for ref in sorted(set(_AGENT_REF.findall(text)) - stems - skill_names):
            findings.append(Finding("R26", fname, f"unknown agent reference: {ref}"))
        for skill in sorted(set(_SKILL_REF.findall(text))):
            if (local / "skills" / skill / "SKILL.md").is_file():
                continue
            if any(skill in ln for ln in external_lines):
                continue
            findings.append(Finding("R31", fname, f"unresolved skill reference: {skill}"))
    return findings


def main(argv: list[str]) -> int:
    parsed = parse_cli("check_local_ai.py", argv)
    if isinstance(parsed, int):
        return parsed
    root, private = parsed
    if not (root / "local-ai" / "agents").is_dir():
        print(f"agents directory not found: {root / 'local-ai' / 'agents'}", file=sys.stderr)
        return 2
    findings = check_local_ai(root, private)
    for f in findings:
        print(f"{f.rule} {f.file}: {f.message}")
    if private is None:
        print(SKIP_NOTE, file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
