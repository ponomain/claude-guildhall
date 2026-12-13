"""Tests for agent_stack_cli. Fictitious data only; everything lives in temp dirs.

Run: <PY> -I -m unittest discover -s <REPO>\\common\\hooks\\tests -t <REPO>\\common\\hooks\\tests
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent_stack_cli as cli  # noqa: E402
import agent_stack_common as common  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402

DAY = 86400
MARKER = "UNIQUE-MARKER-9f3a1c-do-not-print"


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.dd = self.base / "data"
        self.dd.mkdir()
        patcher = mock.patch.dict(os.environ, isolated_env(self.base, self.dd))
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(common.ENV_LOG, None)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def make_file(self, rel: str, age_days: float = 0, content: str = "x") -> Path:
        p = self.dd / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        t = time.time() - age_days * DAY
        os.utime(p, (t, t))
        return p


class PurgeTests(CliTestCase):
    def test_purge_deletes_only_old_files_inside_data_dir(self):
        old_log = self.make_file("ai-log/proj/2026-01.jsonl", age_days=100)
        new_log = self.make_file("ai-log/proj/2026-12.jsonl", age_days=1)
        old_wl = self.make_file("worklog/w.jsonl", age_days=200)
        old_rep = self.make_file("reports/r/old.md", age_days=91)
        other = self.make_file("errors.log", age_days=500)
        outside = self.base / "outside.txt"
        outside.write_text("keep", encoding="utf-8")
        os.utime(outside, (time.time() - 900 * DAY,) * 2)

        code, out, _ = self.run_cli("purge", "--older-than-days", "90")

        self.assertEqual(code, 0)
        self.assertFalse(old_log.exists())
        self.assertFalse(old_wl.exists())
        self.assertFalse(old_rep.exists())
        self.assertTrue(new_log.exists())
        self.assertTrue(other.exists())
        self.assertTrue(outside.exists())
        self.assertIn("3", out)

    def test_purge_rejects_days_below_one(self):
        old = self.make_file("ai-log/a.jsonl", age_days=100)
        for bad in ("0", "-5", "abc"):
            code, _, _ = self.run_cli("purge", "--older-than-days", bad)
            self.assertEqual(code, 2, bad)
        self.assertTrue(old.exists())

    def test_purge_dry_run_deletes_nothing(self):
        old = self.make_file("ai-log/a.jsonl", age_days=100)
        code, out, _ = self.run_cli("purge", "--older-than-days", "30", "--dry-run")
        self.assertEqual(code, 0)
        self.assertTrue(old.exists())
        self.assertIn("1", out)
        self.assertNotIn("a.jsonl", out)

    def test_purge_never_touches_state_dir(self):
        st = self.make_file("state/s.json", age_days=1000)
        ex = self.make_file(common.EXCLUDE_FILE, age_days=1000)
        off = self.make_file("OFF", age_days=1000)
        code, _, _ = self.run_cli("purge", "--older-than-days", "1")
        self.assertEqual(code, 0)
        self.assertTrue(st.exists())
        self.assertTrue(ex.exists())
        self.assertTrue(off.exists())

    def test_purge_refuses_path_outside_data_dir(self):
        outside_dir = self.base / "elsewhere"
        outside_dir.mkdir()
        victim = outside_dir / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        os.utime(victim, (time.time() - 900 * DAY,) * 2)
        inside_old = self.make_file("worklog/old.jsonl", age_days=900)
        (self.dd / "ai-log").mkdir()
        link = self.dd / "ai-log" / "link"
        if not _make_dir_link(link, outside_dir):
            self.skipTest("cannot create a symlink or a junction on this account")

        code, _, err = self.run_cli("purge", "--older-than-days", "30")

        self.assertEqual(code, 2)
        self.assertTrue(victim.exists())
        self.assertTrue(inside_old.exists(), "refusal must happen before any deletion")
        self.assertTrue(err)

    def test_purge_refuses_top_level_folder_link_outside(self):
        outside_dir = self.base / "elsewhere2"
        outside_dir.mkdir()
        victim = outside_dir / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        os.utime(victim, (time.time() - 900 * DAY,) * 2)
        if not _make_dir_link(self.dd / "reports", outside_dir):
            self.skipTest("cannot create a symlink or a junction on this account")
        code, _, _ = self.run_cli("purge", "--older-than-days", "30")
        self.assertEqual(code, 2)
        self.assertTrue(victim.exists())

    def test_purge_refuses_default_data_dir_outside_claude(self):
        old = self.make_file("ai-log/a.jsonl", age_days=100)
        env = {k: v for k, v in os.environ.items() if k != common.ENV_DATA}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
            common, "data_dir", return_value=self.dd
        ):
            code, _, err = self.run_cli("purge", "--older-than-days", "30")
        self.assertEqual(code, 2)
        self.assertTrue(old.exists())
        self.assertTrue(err)


class StatusTests(CliTestCase):
    def test_status_prints_sizes_and_counts_no_content(self):
        self.make_file("ai-log/p/a.jsonl", content=f'{{"prompt": "{MARKER}"}}\n')
        self.make_file("ai-log/p/b.jsonl", content="12345")
        self.make_file("worklog/w.jsonl", content=MARKER)
        self.make_file("state/s.json", content=MARKER)
        self.make_file(common.EXCLUDE_FILE, content=f"# c\n{self.base / 'proj'}\n")

        code, out, _ = self.run_cli("status")

        self.assertEqual(code, 0)
        self.assertNotIn(MARKER, out)
        self.assertIn(str(self.dd), out)
        for folder in ("ai-log", "worklog", "state", "reports"):
            self.assertIn(folder, out)
        size_a = (self.dd / "ai-log/p/a.jsonl").stat().st_size
        self.assertIn(f"{size_a + 5} bytes", out)
        self.assertIn("2 files", out)
        self.assertIn("excluded projects: 1", out)
        self.assertIn("on", out.lower())

    def test_status_says_when_override_is_ignored(self):
        _, out, _ = self.run_cli("status")
        self.assertNotIn("ignored", out)
        default = self.base / "home" / ".claude" / "agent-stack"
        unlisted = self.base / "unlisted"
        with mock.patch.dict(os.environ, {common.ENV_DATA: str(unlisted)}):
            code, out, _ = self.run_cli("status")
        self.assertEqual(0, code)
        self.assertIn(f"data dir: {default}", out)
        self.assertIn(f"{common.ENV_DATA} is set but ignored", out)
        self.assertIn("data-dir.txt", out)
        self.assertNotIn(str(unlisted), out, "the ignored value is not echoed")
        self.assertFalse(unlisted.exists())

    def test_purge_ignores_unlisted_override(self):
        """An unlisted override falls back to the default dir, which purge checks like any default."""
        unlisted = self.base / "unlisted"
        victim = unlisted / "ai-log" / "a.jsonl"
        victim.parent.mkdir(parents=True)
        victim.write_text("x", encoding="utf-8")
        t = time.time() - 100 * DAY
        os.utime(victim, (t, t))
        with mock.patch.dict(os.environ, {common.ENV_DATA: str(unlisted)}):
            code, _, _ = self.run_cli("purge", "--older-than-days", "30")
        self.assertEqual(0, code)
        self.assertTrue(victim.exists())

    def test_status_reports_why_logging_is_off(self):
        self.run_cli("off")
        _, out, _ = self.run_cli("status")
        self.assertIn("OFF file", out)
        self.run_cli("on")
        with mock.patch.dict(os.environ, {common.ENV_LOG: "off"}):
            _, out, _ = self.run_cli("status")
        self.assertIn(common.ENV_LOG, out)


class ExcludeAndToggleTests(CliTestCase):
    def test_exclude_roundtrip_and_idempotent(self):
        proj = self.base / "My Project"
        proj.mkdir()
        self.assertEqual(self.run_cli("exclude", "add", str(proj))[0], 0)
        self.assertEqual(self.run_cli("exclude", "add", str(proj))[0], 0)
        self.assertEqual(self.run_cli("exclude", "add", str(proj) + os.sep)[0], 0)

        entries = [
            ln for ln in (self.dd / common.EXCLUDE_FILE).read_text(encoding="utf-8").splitlines() if ln.strip()
        ]
        self.assertEqual(len(entries), 1)
        self.assertTrue(os.path.isabs(entries[0]))
        self.assertTrue(common.is_excluded(self.dd, str(proj / "sub")))

        code, out, _ = self.run_cli("exclude", "list")
        self.assertEqual(code, 0)
        self.assertIn("My Project", out)

        self.assertEqual(self.run_cli("exclude", "remove", str(proj))[0], 0)
        self.assertFalse(common.is_excluded(self.dd, str(proj)))
        _, out, _ = self.run_cli("exclude", "list")
        self.assertNotIn("My Project", out)
        # removing something absent is not an error
        self.assertEqual(self.run_cli("exclude", "remove", str(proj))[0], 0)

    def test_exclude_add_relative_path_is_refused(self):
        # was: stored absolute against the cwd; now refused (privacy audit L2, see test_privacy_audit_fixes).
        self.assertEqual(self.run_cli("exclude", "add", "some-relative-dir")[0], 2)
        self.assertFalse((self.dd / common.EXCLUDE_FILE).exists())

    def test_exclude_list_rejects_extra_usage_errors(self):
        # add/remove without a path now use the current project root (see test_cli_forget.py).
        self.assertEqual(self.run_cli("exclude", "drop")[0], 2)

    def test_off_on_toggle(self):
        self.assertTrue(common.logging_enabled(self.dd))
        self.assertEqual(self.run_cli("off")[0], 0)
        self.assertTrue((self.dd / common.KILL_FILE).is_file())
        self.assertFalse(common.logging_enabled(self.dd))
        self.assertEqual(self.run_cli("off")[0], 0)  # idempotent
        self.assertEqual(self.run_cli("on")[0], 0)
        self.assertFalse((self.dd / common.KILL_FILE).exists())
        self.assertTrue(common.logging_enabled(self.dd))
        self.assertEqual(self.run_cli("on")[0], 0)  # idempotent

    def test_no_subcommand_is_usage_error(self):
        self.assertEqual(self.run_cli()[0], 2)


def _make_dir_link(link: Path, target: Path) -> bool:
    """Create a directory symlink, else (Windows) a junction; False if neither is possible."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        res = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False
        )
        return res.returncode == 0 and link.exists()
    return False


if __name__ == "__main__":
    unittest.main()
