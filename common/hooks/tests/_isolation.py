"""Test helper: a fake home whose data-dir.txt allows a temp AGENT_STACK_DATA.

The hooks honour AGENT_STACK_DATA only when `<home>/.claude/agent-stack/data-dir.txt` lists it, so
a test that only set the variable would fall back to the real `~/.claude/agent-stack`. Every test
that points the hooks at a temp data dir gets its environment from `isolated_env`, which also moves
USERPROFILE and HOME into the temp folder.
"""
from __future__ import annotations

from pathlib import Path


def isolated_env(base: Path, dd: Path, home_name: str = "home") -> dict[str, str]:
    """Create `<base>/<home_name>/.claude/agent-stack/data-dir.txt` listing `dd`; return the variables
    (USERPROFILE, HOME, AGENT_STACK_DATA) to merge into the test's environment."""
    home = Path(base) / home_name
    default = home / ".claude" / "agent-stack"
    default.mkdir(parents=True, exist_ok=True)
    (default / "data-dir.txt").write_text(f"{dd}\n", encoding="utf-8")
    return {"USERPROFILE": str(home), "HOME": str(home), "AGENT_STACK_DATA": str(dd)}
