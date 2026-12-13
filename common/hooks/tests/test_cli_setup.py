"""Tests for `agent_stack_cli setup status|done|reset` and the `setup:` status line.

Fictitious data only; everything lives in temp dirs.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent_stack_cli as cli  # noqa: E402
import agent_stack_common as common  # noqa: E402
from _isolation import isolated_env  # noqa: E402
from test_cli import CliTestCase, _make_dir_link  # noqa: E402

CLI_PATH = Path(cli.__file__).resolve()


class SetupFlagTests(CliTestCase):
    @property
    def flag(self) -> Path:
        return self.dd / cli.SETUP_FLAG

    def test_pending_on_empty_data_dir(self):
        self.assertEqual(self.run_cli("setup", "status"), (0, "pending\n", ""))

    def test_pending_when_data_dir_does_not_exist_yet(self):
        os.rmdir(self.dd)
        self.assertEqual(self.run_cli("setup", "status"), (0, "pending\n", ""))
        self.assertFalse(self.dd.exists(), "status must not create the data dir")

    def test_done_creates_flag_with_utc_timestamp(self):
        self.assertEqual(self.run_cli("setup", "done"), (0, "done\n", ""))
        self.assertTrue(self.flag.is_file())
        stamp = datetime.fromisoformat(self.flag.read_text(encoding="utf-8").strip())
        self.assertIsNotNone(stamp.tzinfo)
        self.assertEqual(stamp.utcoffset().total_seconds(), 0)
        self.assertEqual(self.run_cli("setup", "status"), (0, "done\n", ""))

    def test_done_creates_missing_data_dir(self):
        os.rmdir(self.dd)
        self.assertEqual(self.run_cli("setup", "done")[0], 0)
        self.assertTrue(self.flag.is_file())

    def test_done_is_idempotent_and_keeps_first_timestamp(self):
        self.run_cli("setup", "done")
        first = self.flag.read_bytes()
        self.assertEqual(self.run_cli("setup", "done"), (0, "done\n", ""))
        self.assertEqual(self.flag.read_bytes(), first)

    def test_reset_removes_flag_and_is_idempotent(self):
        self.run_cli("setup", "done")
        self.assertEqual(self.run_cli("setup", "reset"), (0, "pending\n", ""))
        self.assertFalse(self.flag.exists())
        self.assertEqual(self.run_cli("setup", "reset"), (0, "pending\n", ""))
        self.assertEqual(self.run_cli("setup", "status"), (0, "pending\n", ""))

    def test_status_has_setup_line(self):
        _, out, _ = self.run_cli("status")
        self.assertIn("setup: pending", out.splitlines())
        self.run_cli("setup", "done")
        _, out, _ = self.run_cli("status")
        self.assertIn("setup: done", out.splitlines())
        self.assertEqual(sum(ln.startswith("setup:") for ln in out.splitlines()), 1)

    def test_usage_errors(self):
        for argv in (("setup",), ("setup", "bogus"), ("setup", "done", "extra"), ("setup", "status", "--x")):
            code, out, _ = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(out, "", argv)
        self.assertFalse(self.flag.exists())

    def test_refuses_when_data_dir_is_a_link(self):
        real = self.base / "real-data"
        real.mkdir()
        link = self.base / "linked-data"
        if not _make_dir_link(link, real):
            self.skipTest("cannot create a symlink or a junction on this account")
        with mock.patch.dict(os.environ, isolated_env(self.base, link)):
            code, out, err = self.run_cli("setup", "done")
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(err.startswith("refused: "))
            self.assertFalse((real / cli.SETUP_FLAG).exists())
            (real / cli.SETUP_FLAG).write_text("x", encoding="utf-8")
            self.assertEqual(self.run_cli("setup", "reset")[0], 2)
            self.assertTrue((real / cli.SETUP_FLAG).exists(), "reset must not delete through a link")

    def test_flag_that_is_a_link_is_not_done_and_not_written_through(self):
        target = self.base / "elsewhere"
        target.mkdir()
        if not _make_dir_link(self.flag, target):
            self.skipTest("cannot create a symlink or a junction on this account")
        self.assertEqual(self.run_cli("setup", "status"), (0, "pending\n", ""))
        self.assertEqual(self.run_cli("setup", "done")[0], 2)
        self.assertEqual(list(target.iterdir()), [])

    def test_override_semantics_unchanged(self):
        other = self.base / "other-data"
        other.mkdir()
        self.run_cli("setup", "done")
        with mock.patch.dict(os.environ, isolated_env(self.base, other)):
            self.assertEqual(self.run_cli("setup", "status"), (0, "pending\n", ""))
        # A relative override is ignored -> the default ~/.claude/agent-stack is used.
        home = self.base / "home"
        with mock.patch.dict(os.environ, {common.ENV_DATA: "relative-dir"}), \
                mock.patch.object(Path, "home", return_value=home):
            self.assertEqual(self.run_cli("setup", "done")[0], 0)
        self.assertTrue((home / ".claude" / "agent-stack" / cli.SETUP_FLAG).is_file())
        self.assertFalse((self.base / "relative-dir").exists())


class SetupIsolatedModeTests(unittest.TestCase):
    def test_runs_under_python_isolated_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            dd = Path(tmp).resolve() / "data"
            env = {**os.environ, **isolated_env(Path(tmp).resolve(), dd)}

            def run(*argv):
                res = subprocess.run([sys.executable, "-I", str(CLI_PATH), *argv], capture_output=True,
                                     text=True, env=env, cwd=str(CLI_PATH.parent), timeout=60)
                return res.returncode, res.stdout, res.stderr

            self.assertEqual(run("setup", "status"), (0, "pending\n", ""))
            self.assertEqual(run("setup", "done"), (0, "done\n", ""))
            self.assertEqual(run("setup", "status"), (0, "done\n", ""))
            self.assertIn("setup: done", run("status")[1].splitlines())
            self.assertEqual(run("setup", "reset"), (0, "pending\n", ""))


if __name__ == "__main__":
    unittest.main()
