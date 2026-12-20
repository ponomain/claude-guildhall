"""Tests for review_reminder.py (SessionStart hook; fictitious data, fake home in a temp folder)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from _isolation import isolated_env

SCRIPT = Path(__file__).resolve().parent.parent / "review_reminder.py"
STATE = "review-reminder.json"


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


class ReviewReminderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="review-reminder-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.dd = base / "data"
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("AGENT_STACK", "CLAUDE"))},
                    **isolated_env(base, self.dd)}
        self.cwd = base / "cwd"
        self.cwd.mkdir()

    def run_script(self, *args, source="startup", raw=None):
        stdin = raw if raw is not None else json.dumps({"hook_event_name": "SessionStart", "source": source}).encode()
        return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args], input=stdin, capture_output=True,
                              env=self.env, cwd=str(self.cwd), timeout=60)

    def hook(self, **kw) -> str | None:
        res = self.run_script(**kw)
        self.assertEqual((0, b""), (res.returncode, res.stderr))
        return json.loads(res.stdout)["systemMessage"] if res.stdout.strip() else None

    def put(self, retro=None, token=None, usage=True):
        """`retro`/`token`: days since the last review, None = no mark, or the raw text of a broken file."""
        self.dd.mkdir(parents=True, exist_ok=True)
        if retro is not None:
            text = retro if isinstance(retro, str) else json.dumps({"worklog": ago(retro + 3), "ai-log": ago(retro)})
            (self.dd / "reviewed.json").write_text(text, encoding="utf-8")
        if usage:
            advice = self.dd / "usage" / "advice"
            advice.mkdir(parents=True, exist_ok=True)
            if token is not None:
                text = token if isinstance(token, str) else json.dumps({"version": 1, "mark": ago(token)})
                (advice / "state.json").write_text(text, encoding="utf-8")

    def test_names_only_due_commands(self):
        day = lambda n: (datetime.now(timezone.utc) - timedelta(days=n)).astimezone().strftime("%Y-%m-%d")  # noqa: E731
        cases = [
            ({}, {"/retro-review": "never", "/token-review": "never"}),
            ({"retro": 10, "token": 2}, {"/retro-review": day(10)}),
            ({"retro": 1, "token": 30}, {"/token-review": day(30)}),
            ({"retro": "{", "token": "[1"}, {"/retro-review": "never", "/token-review": "never"}),
            ({"retro": 1, "token": 1}, {}),
            ({"retro": 8, "usage": False}, {"/retro-review": day(8)}),  # no token accounting installed
        ]
        for marks, want in cases:
            with self.subTest(marks=marks):
                self.setUp()
                self.put(**marks)
                msg = self.hook()
                self.assertEqual(bool(want), msg is not None, msg)
                self.assertEqual(bool(want), (self.dd / STATE).exists(), "state written only after a message")
                for cmd in ("/retro-review", "/token-review"):
                    self.assertEqual(cmd in want, cmd in (msg or ""))
                    if cmd in want:
                        self.assertIn(f"{cmd} (last: {want[cmd]})", msg)
                if msg:
                    self.assertIn(f'"{SCRIPT}" off', msg)

    def test_reminds_at_most_once_a_week(self):
        self.put()
        self.assertIsNotNone(self.hook())
        self.assertIsNone(self.hook(), "second session within 7 days is silent")
        (self.dd / STATE).write_text(json.dumps({"last": ago(7.1)}), encoding="utf-8")
        self.assertIsNotNone(self.hook())

    def test_off_and_on(self):
        self.put()
        res = self.run_script("off")
        self.assertEqual(0, res.returncode, res.stderr)
        self.assertIn(b"review reminder: off; last reminder: never", res.stdout)
        self.assertIsNone(self.hook())
        self.assertFalse((self.dd / STATE).exists())
        self.assertIn(b"review reminder: on", self.run_script("on").stdout)
        self.assertIsNotNone(self.hook())
        status = self.run_script("status").stdout
        self.assertIn(b"review reminder: on; last reminder: 20", status)
        self.assertEqual(2, self.run_script("maybe").returncode)

    def test_other_sources_and_bad_input_silent(self):
        self.put()
        for kw in ({"source": "resume"}, {"source": "clear"}, {"source": "compact"}, {"raw": b"{not json"},
                   {"raw": b"\xff\xfe\x00"}, {"raw": b"[]"}, {"raw": b""}, {"raw": b" " * 1_000_001}):
            with self.subTest(kw=str(kw)[:40]):
                self.assertIsNone(self.hook(**kw))
                self.assertFalse((self.dd / STATE).exists())


if __name__ == "__main__":
    unittest.main()
