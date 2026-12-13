"""Tests for agent_log.py `prompt` (UserPromptSubmit -> ai-log). Fictitious data only.

Run: <PY> -I -m unittest discover -s <REPO>\\common\\hooks\\tests -t <REPO>\\common\\hooks\\tests
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import agent_log  # noqa: E402
import agent_stack_common as common  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402

SCRIPT = str(HOOKS / "agent_log.py")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _base_env(data: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in (common.ENV_DATA, common.ENV_LOG)}
    env.update(isolated_env(data.parent, data))
    return env


def run_script(args, stdin: bytes, env: dict, cwd=None):
    return subprocess.run(
        [sys.executable, "-I", SCRIPT, *args],
        input=stdin, capture_output=True, env=env, cwd=cwd, timeout=60,
    )


def _snapshot(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        if p.is_file():
            out[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        else:
            out[str(p.relative_to(root))] = ("dir",)
    return out


class PromptHookTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.cwd = self.tmp / "demo-shop"
        self.cwd.mkdir()
        (self.cwd / ".git").mkdir()
        self.env = _base_env(self.data)
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def payload(self, prompt, **extra) -> bytes:
        body = {
            "session_id": "sess-demo-0001",
            "transcript_path": str(self.tmp / "t.jsonl"),
            "cwd": str(self.cwd),
            "hook_event_name": "UserPromptSubmit",
            "prompt": prompt,
        }
        body.update(extra)
        return json.dumps(body).encode("utf-8")

    def rows(self) -> list:
        out = []
        for f in sorted((self.data / "ai-log").rglob("*.jsonl")) if (self.data / "ai-log").exists() else []:
            out += [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line]
        return out

    def test_writes_row_with_expected_shape(self):
        self.assertEqual(agent_log.main(["prompt"], self.payload("Add a cart total, please.")), 0)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["v"], 1)
        self.assertRegex(row["ts"], TS_RE)
        self.assertEqual(row["session"], "sess-demo-0001")
        self.assertEqual(row["kind"], "prompt")
        self.assertEqual(row["text"], "Add a cart total, please.")
        files = list((self.data / "ai-log").rglob("*.jsonl"))
        self.assertEqual(files[0].parent.name, common.project_slug(str(self.cwd)))
        self.assertRegex(files[0].name, r"^\d{4}-\d{2}-\d{2}\.jsonl$")

    def test_stdout_empty_for_garbage_input(self):
        inputs = [
            b"", b"not json", b"\xff\xfe\x00garbage", b"[]", b"null", b"42",
            b'{"prompt": 5, "cwd": 7}', b'{"prompt": "hi"}',
            self.payload("A normal prompt."),
        ]
        for args in (["prompt"], [], ["no-such-command"], ["prompt", "extra"]):
            for raw in inputs:
                with self.subTest(args=args, raw=raw[:30]):
                    res = run_script(args, raw, self.env)
                    self.assertEqual(res.returncode, 0)
                    self.assertEqual(res.stdout, b"")
                    self.assertEqual(res.stderr, b"")
                    self.assertEqual(agent_log.main(args, raw), 0)

    def test_skips_task_notification(self):
        for prompt in (
            "<task-notification><task-id>x</task-id>done</task-notification>",
            "  \n<system-reminder>internal</system-reminder>",
        ):
            agent_log.main(["prompt"], self.payload(prompt))
        self.assertEqual(self.rows(), [])
        agent_log.main(["prompt"], self.payload("Real user text mentioning <task-notification> later."))
        self.assertEqual(len(self.rows()), 1)

    def test_skips_when_cwd_or_prompt_missing(self):
        agent_log.main(["prompt"], json.dumps({"session_id": "s", "prompt": "hi"}).encode())
        agent_log.main(["prompt"], json.dumps({"session_id": "s", "cwd": str(self.cwd)}).encode())
        agent_log.main(["prompt"], self.payload("hi", cwd=""))
        self.assertEqual(self.rows(), [])

    def test_respects_exclude_and_kill_switch(self):
        exclude = self.data / common.EXCLUDE_FILE
        exclude.write_text(str(self.cwd) + "\n", encoding="utf-8")
        agent_log.main(["prompt"], self.payload("excluded"))
        self.assertEqual(self.rows(), [])
        exclude.unlink()

        kill = self.data / common.KILL_FILE
        kill.write_text("", encoding="utf-8")
        agent_log.main(["prompt"], self.payload("killed by file"))
        self.assertEqual(self.rows(), [])
        kill.unlink()

        with mock.patch.dict(os.environ, {common.ENV_LOG: "off"}):
            agent_log.main(["prompt"], self.payload("killed by env"))
        self.assertEqual(self.rows(), [])

        agent_log.main(["prompt"], self.payload("allowed"))
        self.assertEqual([r["text"] for r in self.rows()], ["allowed"])

    def test_redacts_before_write(self):
        token = "hf_" + "Q" * 30  # assembled at runtime: no real secret in this file
        prompt = f"use {token} and open C:\\Users\\jdoe\\work\\demo-shop\\notes.txt password=hunter2"
        agent_log.main(["prompt"], self.payload(prompt))
        raw = "".join(p.read_text(encoding="utf-8") for p in (self.data / "ai-log").rglob("*.jsonl"))
        self.assertNotIn(token, raw)
        self.assertNotIn("jdoe", raw)
        self.assertNotIn("hunter2", raw)
        self.assertIn(common.REDACTED, raw)

    def test_secret_at_truncation_boundary_is_not_leaked(self):
        token = "hf_" + "Z" * 40
        prompt = "a" * (agent_log.PROMPT_MAX - 10) + " " + token + " tail"
        agent_log.main(["prompt"], self.payload(prompt))
        text = self.rows()[0]["text"]
        self.assertLessEqual(len(text), agent_log.PROMPT_MAX)
        self.assertNotIn("hf_ZZZZ", text)

    def test_5mb_prompt_finishes_under_5s_and_is_truncated(self):
        # Stdin is capped at agent_log.MAX_STDIN (2 MB): a 5 MB payload is skipped (no row), a
        # payload just under the cap is still logged truncated, both well within the deadline.
        big = ("lorem ipsum C:\\Users\\jdoe\\x " * 200_000)[: 5 * 1024 * 1024]
        start = time.monotonic()
        res = run_script(["prompt"], self.payload(big), self.env)
        self.assertLess(time.monotonic() - start, 5.0)
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, b"", b""))
        self.assertEqual(self.rows(), [])
        prompt = big[: 1_700_000]
        self.assertLess(len(self.payload(prompt)), agent_log.MAX_STDIN)
        start = time.monotonic()
        res = run_script(["prompt"], self.payload(prompt), self.env)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 5.0)
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, b"", b""))
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertLessEqual(len(rows[0]["text"]), agent_log.PROMPT_MAX)
        self.assertTrue(rows[0]["truncated"])
        self.assertNotIn("jdoe", rows[0]["text"])

    def test_writes_nothing_inside_cwd(self):
        docs = self.cwd / "docs"
        docs.mkdir()
        (docs / "ai-log.md").write_text("# AI log\n<!-- ai-log: capture-prompts -->\n", encoding="utf-8")
        before = _snapshot(self.cwd)
        time.sleep(0.05)
        agent_log.main(["prompt"], self.payload("in-process prompt"))
        res = run_script(["prompt"], self.payload("subprocess prompt"), self.env, cwd=str(self.cwd))
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, b"", b""))
        self.assertEqual(_snapshot(self.cwd), before)
        self.assertEqual(len(self.rows()), 2)


if __name__ == "__main__":
    unittest.main()
