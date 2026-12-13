"""A UTF-8 BOM at the start of stdin (Windows PowerShell 5.1 pipes add one) must not break parsing."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import retro_guard as rg  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402

BOM = b"\xef\xbb\xbf"
ENV_DATA = "AGENT_STACK_DATA"
SLUG = "demo-app-1a2b3c"


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.dd = self.base / "data"
        self.dd.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in (ENV_DATA, "AGENT_STACK_LOG")}
        self.env.update(isolated_env(self.base, self.dd))
        # process cwd must not contain the data dir (data_dir() ignores an override under the cwd)
        self.work = self.base / "work"
        self.work.mkdir()

    def run_script(self, script, *args, stdin=b""):
        return subprocess.run(
            [sys.executable, "-I", str(HOOKS / script), *args],
            input=stdin, capture_output=True, env=self.env, cwd=str(self.work), timeout=60,
        )


class AgentLogBomTests(_Case):
    def test_prompt_json_with_bom_is_logged(self):
        proj = self.base / "demo-proj"
        (proj / ".git").mkdir(parents=True)
        payload = BOM + json.dumps({
            "session_id": "sess-bom-0001", "cwd": str(proj),
            "hook_event_name": "UserPromptSubmit", "prompt": "prompt behind a BOM",
        }).encode("utf-8")
        res = self.run_script("agent_log.py", "prompt", stdin=payload)
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, b"", b""))
        files = list((self.dd / "ai-log").rglob("*.jsonl"))
        self.assertEqual(len(files), 1)
        rows = [json.loads(ln) for ln in files[0].read_text(encoding="utf-8").splitlines() if ln]
        self.assertEqual([r["text"] for r in rows], ["prompt behind a BOM"])


class RetroGuardBomTests(_Case):
    def test_payload_with_bom_is_decided_not_bad_input(self):
        (self.dd / "retro").mkdir()
        digest = self.dd / "retro" / "digest.md"
        digest.write_text("# digest\n", encoding="utf-8")
        payload = BOM + json.dumps({
            "hook_event_name": "PreToolUse", "agent_type": "retro-analyst", "tool_name": "Read",
            "tool_input": {"file_path": str(digest)}, "cwd": str(self.base),
        }).encode("utf-8")
        res = self.run_script("retro_guard.py", stdin=payload)
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, b"", b""))


class StateToolBomTests(_Case):
    def test_set_strips_leading_bom(self):
        res = self.run_script("state_tool.py", "set", "jvm", SLUG, "Goal", stdin=BOM + b"Ship it")
        self.assertEqual((res.returncode, res.stdout), (0, b""), res.stderr)
        res = self.run_script("state_tool.py", "get", "jvm", SLUG)
        text = res.stdout.decode("utf-8")
        self.assertIn("## Goal\nShip it", text)
        self.assertNotIn("﻿", text)


if __name__ == "__main__":
    unittest.main()
