"""Test helpers: a fake user profile and a throwaway copy of the repository.

FakeHome sets USERPROFILE and HOME to a folder inside a new temp directory and removes the
variables that would point the hooks or Claude Code elsewhere. It checks that `Path.home()`
resolves inside that temp directory before a test can write anything, so no test reaches the
real user profile.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
CLEARED = ("CLAUDE_CONFIG_DIR", "AGENT_STACK_DATA", "AGENT_STACK_LOG")

# Used only when Task 4's common/commands/guildhall.md is not in the repository yet.
PLACEHOLDER_GUILDHALL = """\
---
description: Placeholder for tests - lists the installed agent-stack parts.
disable-model-invocation: true
---

Answer in the user's language. Rules: `<DELEGATION>`.
<!-- part:jvm -->
- `/jvm`
<!-- /part -->
<!-- part:local-ai -->
- `/local-ai`
<!-- /part -->
<!-- part:logging -->
- `/privacy` (`'<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py'`)
<!-- /part -->
<!-- part:guard -->
- GitHub guard
<!-- /part -->
<!-- part:tokens -->
- `/token-review`
<!-- /part -->
"""


def _ignore(_dir, names):
    return [n for n in names if n in ("__pycache__", "tests") or n.endswith(".pyc")]


def make_fake_repo(dest: Path) -> Path:
    """Copy the installable folders of the repository to `dest`; add a placeholder guildhall.md if missing."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("common", "jvm-backend", "local-ai", "llm-app"):
        shutil.copytree(REPO / name, dest / name, ignore=_ignore)
    guildhall = dest / "common" / "commands" / "guildhall.md"
    if not guildhall.exists():
        guildhall.write_text(PLACEHOLDER_GUILDHALL, encoding="utf-8", newline="\n")
    return dest


class FakeHome:
    def __init__(self, name: str = "home"):
        self.name = name

    def __enter__(self) -> "FakeHome":
        self._tmp = tempfile.TemporaryDirectory(prefix="guildhall-test-")
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / self.name
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if k not in CLEARED}
        env["USERPROFILE"] = str(self.home)
        env["HOME"] = str(self.home)
        self._patch = mock.patch.dict(os.environ, env, clear=True)
        self._patch.start()
        self.assert_inside(Path.home() / ".claude")
        if (Path.home() / ".claude").resolve() != self.claude:
            raise AssertionError("Path.home() does not follow the fake USERPROFILE")
        return self

    def assert_inside(self, path: Path) -> None:
        resolved = Path(path).resolve()
        if not resolved.is_relative_to(self.root):
            raise AssertionError(f"refusing to touch a path outside the fake home: {resolved}")

    def __exit__(self, *exc) -> None:
        self._patch.stop()
        self._tmp.cleanup()


class FakeHomeTestCase(unittest.TestCase):
    """Each test gets a fresh fake home; the repository copy is shared by the class."""

    home_name = "home"

    @classmethod
    def setUpClass(cls):
        cls._repo_tmp = tempfile.TemporaryDirectory(prefix="guildhall-repo-")
        cls.repo = make_fake_repo(Path(cls._repo_tmp.name).resolve() / "repo")

    @classmethod
    def tearDownClass(cls):
        cls._repo_tmp.cleanup()

    def setUp(self):
        self.fake = FakeHome(self.home_name).__enter__()
        self.addCleanup(self.fake.__exit__, None, None, None)
        self.claude = self.fake.claude
        self.fake.assert_inside(self.claude)


def tree(root: Path) -> dict[str, bytes | None]:
    """Snapshot of every file (bytes) and folder (None) under root."""
    out: dict[str, bytes | None] = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = p.read_bytes() if p.is_file() else None
    return out
