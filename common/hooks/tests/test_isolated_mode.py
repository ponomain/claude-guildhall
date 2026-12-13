"""Every script must run under `python -I` (no script dir on sys.path) from an unrelated cwd.

Each test runs the real script in a subprocess with a temp cwd and a temp data dir (fictitious data).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent
ENV_DATA = "AGENT_STACK_DATA"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402


class _IsolatedCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.dd = self.base / "data"
        self.dd.mkdir()
        self.cwd = self.base / "elsewhere"  # not the hooks folder
        self.cwd.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in (ENV_DATA, "AGENT_STACK_LOG")}
        self.env.update(isolated_env(self.base, self.dd))

    def run_isolated(self, script, *args, stdin=b""):
        return subprocess.run(
            [sys.executable, "-I", str(HOOKS / script), *args],
            input=stdin, capture_output=True, env=self.env, cwd=str(self.cwd), timeout=60,
        )


class AgentStackCliIsolatedTests(_IsolatedCase):
    def test_runs_under_isolated_mode(self):
        res = self.run_isolated("agent_stack_cli.py", "status")
        self.assertEqual((res.returncode, res.stderr), (0, b""))
        self.assertIn(b"data dir:", res.stdout)


class AgentLogIsolatedTests(_IsolatedCase):
    def test_runs_under_isolated_mode(self):
        proj = self.base / "demo-proj"
        (proj / ".git").mkdir(parents=True)
        payload = json.dumps({
            "session_id": "sess-iso-0001", "cwd": str(proj),
            "hook_event_name": "UserPromptSubmit", "prompt": "isolated mode prompt",
        }).encode("utf-8")
        res = self.run_isolated("agent_log.py", "prompt", stdin=payload)
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, b"", b""))
        self.assertEqual(len(list((self.dd / "ai-log").rglob("*.jsonl"))), 1)  # imported and logged


class RetroGuardIsolatedTests(_IsolatedCase):
    def test_runs_under_isolated_mode(self):
        res = self.run_isolated("retro_guard.py", stdin=b"not json")
        self.assertEqual((res.returncode, res.stdout, res.stderr), (2, b"", b"denied: bad_input\n"))


class RetroDigestIsolatedTests(_IsolatedCase):
    def test_runs_under_isolated_mode(self):
        res = self.run_isolated("retro_digest.py")
        self.assertEqual((res.returncode, res.stderr), (3, b""))
        self.assertIn(b"nothing to review", res.stdout)


class StateToolIsolatedTests(_IsolatedCase):
    def test_runs_under_isolated_mode(self):
        res = self.run_isolated("state_tool.py", "list", "jvm")
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, b"", b""))


if __name__ == "__main__":
    unittest.main()
