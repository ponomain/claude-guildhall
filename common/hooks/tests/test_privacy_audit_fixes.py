"""Tests for the privacy-audit fixes: forget --expect-slug (M1), /privacy prompts never logged (M2),
worklog rewrite keeps mtime (L1), path validation + atomic exclude writes (L2).

Fictitious data only; everything lives in temp dirs.
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent_log  # noqa: E402
import agent_stack_cli as cli  # noqa: E402
import agent_stack_common as common  # noqa: E402
from _isolation import isolated_env  # noqa: E402
from test_cli import CliTestCase, _make_dir_link  # noqa: E402
from test_cli_forget import SECRET, CwdMixin  # noqa: E402

IS_NT = os.name == "nt"


class ForgetExpectSlugTests(CwdMixin, CliTestCase):
    def setUp(self):
        super().setUp()
        self.proj = self.make_git_root("target-proj")
        self.other = self.make_git_root("other-proj")
        self.slug = common.project_slug(str(self.proj))
        self.other_slug = common.project_slug(str(self.other))
        for slug in (self.slug, self.other_slug):
            folder = self.dd / "ai-log" / slug
            folder.mkdir(parents=True)
            (folder / "2026-11-01.jsonl").write_text(json.dumps({"text": SECRET}) + "\n", encoding="utf-8")
        wl = self.dd / "worklog"
        wl.mkdir()
        self.wl_file = wl / "2026-11.jsonl"
        self.wl_file.write_text(json.dumps({"project": self.slug, "summary": SECRET}) + "\n"
                                + json.dumps({"project": self.other_slug}) + "\n", encoding="utf-8")

    def snapshot(self) -> dict:
        return {str(p.relative_to(self.dd)): p.read_bytes() for p in self.dd.rglob("*") if p.is_file()}

    def test_dry_run_prints_project_line_first(self):
        code, out, err = self.run_cli("forget", str(self.proj))
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0], f"project: {self.slug}")
        self.assertNotIn(str(self.proj), out)
        self.assertNotIn(SECRET, out)

    def test_matching_slug_deletes(self):
        code, out, err = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0], f"project: {self.slug}")
        self.assertTrue(out.splitlines()[1].startswith("deleted ai-log: 1 files"))
        self.assertNotIn(str(self.proj), out)
        self.assertFalse((self.dd / "ai-log" / self.slug).exists())
        self.assertTrue((self.dd / "ai-log" / self.other_slug).exists())

    def test_mismatching_slug_refuses_and_deletes_nothing(self):
        before = self.snapshot()
        code, out, err = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.other_slug)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("refused: "))
        self.assertNotIn(self.slug, err)
        self.assertNotIn(self.other_slug, err)
        self.assertNotIn(str(self.proj), err)
        self.assertEqual(self.snapshot(), before)

    def test_delete_without_expect_slug_refuses(self):
        before = self.snapshot()
        code, out, err = self.run_cli("forget", str(self.proj), "--delete")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--delete requires --expect-slug from the dry run", err)
        self.assertEqual(self.snapshot(), before)

    def test_delete_without_expect_slug_refuses_with_no_path(self):
        self.chdir(self.proj / "src")
        before = self.snapshot()
        self.assertEqual(self.run_cli("forget", "--delete")[0], 2)
        self.assertEqual(self.snapshot(), before)

    def test_invalid_expect_slug_is_refused(self):
        before = self.snapshot()
        for bad in ("..\\evil-abcdef", "", "Target-Proj-ABCDEF", "x" * 60 + "-abcdef", "a/b-abcdef"):
            with self.subTest(bad=bad):
                code, out, err = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", bad)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith("refused: "))
        self.assertEqual(self.snapshot(), before)

    def test_no_argument_with_matching_slug(self):
        self.chdir(self.proj / "src" / "pkg")
        code, out, _ = self.run_cli("forget")
        self.assertEqual(out.splitlines()[0], f"project: {self.slug}")
        code, _, _ = self.run_cli("forget", "--delete", "--expect-slug", self.slug)
        self.assertEqual(code, 0)
        self.assertFalse((self.dd / "ai-log" / self.slug).exists())


class RewriteKeepsMtimeTests(CwdMixin, CliTestCase):
    def test_rewritten_worklog_keeps_mtime(self):
        proj = self.make_git_root("mt-proj")
        slug = common.project_slug(str(proj))
        wl = self.dd / "worklog"
        wl.mkdir()
        f = wl / "2026-01.jsonl"
        f.write_text(json.dumps({"project": slug}) + "\n" + json.dumps({"project": "keep-abcdef"}) + "\n",
                     encoding="utf-8")
        old_ns = 1_500_000_000 * 1_000_000_000
        os.utime(f, ns=(old_ns, old_ns))
        code, _, _ = self.run_cli("forget", str(proj), "--delete", "--expect-slug", slug)
        self.assertEqual(code, 0)
        self.assertEqual(f.read_text(encoding="utf-8"), json.dumps({"project": "keep-abcdef"}) + "\n")
        self.assertEqual(os.stat(f).st_mtime_ns, old_ns)


BAD_COMMON = ["", "some-relative-dir", "a\nb", "with\rcr", "nul\x00here"]
BAD_NT = ["C:", "c:", "C:\\", "C:/", "C:relative", "\\rooted-no-drive", "/rooted-no-drive"]
BAD_FORM_NT = ["\\\\?\\C:\\work\\client-a", "//?/C:/work/client-a", "\\\\.\\C:\\work",
               "\\\\server\\share\\client-a", "//server/share/client-a", "C:\\PROGRA~1\\client-a",
               "D:/work/CLIENT~2"]


class PathValidationTests(CwdMixin, CliTestCase):
    def bad_paths(self) -> list[str]:
        return BAD_COMMON + (BAD_NT + BAD_FORM_NT if IS_NT else [])

    def test_exclude_rejects_bad_paths(self):
        for action in ("add", "remove"):
            for bad in self.bad_paths():
                with self.subTest(action=action, bad=bad):
                    code, out, err = self.run_cli("exclude", action, bad)
                    self.assertEqual((code, out), (2, ""))
                    self.assertTrue(err.startswith("refused: "))
                    self.assertEqual(len(err.splitlines()), 1)
                    self.assertFalse((self.dd / common.EXCLUDE_FILE).exists())

    def test_forget_rejects_bad_paths(self):
        folder = self.dd / "ai-log" / "x-abcdef"
        folder.mkdir(parents=True)
        for bad in self.bad_paths():
            for extra in ((), ("--delete", "--expect-slug", "x-abcdef")):
                with self.subTest(bad=bad, extra=extra):
                    code, out, err = self.run_cli("forget", bad, *extra)
                    self.assertEqual((code, out), (2, ""))
                    self.assertTrue(err.startswith("refused: "))
        self.assertTrue(folder.exists())

    @unittest.skipUnless(IS_NT, "Windows path forms")
    def test_special_forms_get_drive_letter_hint(self):
        for bad in BAD_FORM_NT:
            with self.subTest(bad=bad):
                _, _, err = self.run_cli("exclude", "add", bad)
                self.assertIn("use the drive-letter form, e.g. D:/work/client-a", err)

    @unittest.skipUnless(IS_NT, "Windows path forms")
    def test_drive_letter_forward_slash_is_accepted(self):
        target = str(self.base / "client-a").replace("\\", "/")
        code, out, err = self.run_cli("exclude", "add", target)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(common.is_excluded(self.dd, str(self.base / "client-a" / "sub")))

    def test_no_argument_still_uses_current_root(self):
        proj = self.make_git_root("noarg-proj")
        self.chdir(proj / "src")
        self.assertEqual(self.run_cli("exclude", "add")[0], 0)
        _, out, _ = self.run_cli("forget")
        self.assertEqual(out.splitlines()[0], f"project: {common.project_slug(str(proj))}")


class ExcludeAtomicWriteTests(CliTestCase):
    def test_write_leaves_no_temp_files(self):
        proj = self.base / "p1"
        self.assertEqual(self.run_cli("exclude", "add", str(proj))[0], 0)
        self.assertEqual(self.run_cli("exclude", "remove", str(proj))[0], 0)
        self.assertEqual(sorted(p.name for p in self.dd.iterdir()), [common.EXCLUDE_FILE])

    def test_write_uses_os_replace(self):
        real_replace = os.replace
        calls = []

        def spy(src, dst):
            calls.append((Path(src).parent, Path(dst).name))
            return real_replace(src, dst)

        with mock.patch.object(cli.os, "replace", side_effect=spy):
            self.assertEqual(self.run_cli("exclude", "add", str(self.base / "p2"))[0], 0)
        self.assertEqual(calls, [(self.dd, common.EXCLUDE_FILE)])

    def test_refuses_when_data_dir_is_a_link(self):
        real = self.base / "real-data"
        real.mkdir()
        link = self.base / "linked-data"
        if not _make_dir_link(link, real):
            self.skipTest("cannot create a symlink or a junction on this account")
        with mock.patch.dict(os.environ, isolated_env(self.base, link)):
            code, _, err = self.run_cli("exclude", "add", str(self.base / "p3"))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("refused: "))
        self.assertEqual(list(real.iterdir()), [])

    def test_refuses_when_exclude_list_is_a_link(self):
        target = self.base / "elsewhere.txt"
        target.write_text("", encoding="utf-8")
        try:
            os.symlink(target, self.dd / common.EXCLUDE_FILE)
        except (OSError, NotImplementedError):
            self.skipTest("cannot create a file symlink on this account")
        code, _, err = self.run_cli("exclude", "add", str(self.base / "p4"))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("refused: "))
        self.assertEqual(target.read_text(encoding="utf-8"), "")

    def test_refuses_when_exclude_list_reports_reparse_point(self):
        # Same branch without needing symlink rights: the list is seen as a reparse point.
        listed = self.dd / common.EXCLUDE_FILE
        listed.write_text("", encoding="utf-8")
        real = common.is_reparse_point
        with mock.patch.object(common, "is_reparse_point",
                               side_effect=lambda p: Path(p) == listed or real(p)):
            code, _, err = self.run_cli("exclude", "add", str(self.base / "p5"))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("refused: "))
        self.assertEqual(listed.read_text(encoding="utf-8"), "")


class PrivacyPromptNotLoggedTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.cwd = self.tmp / "demo-shop"
        self.cwd.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in (common.ENV_DATA, common.ENV_LOG)}
        env.update(isolated_env(self.tmp, self.data))
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, prompt: str) -> int:
        body = {"session_id": "sess-1", "cwd": str(self.cwd), "hook_event_name": "UserPromptSubmit",
                "prompt": prompt}
        return agent_log.main(["prompt"], json.dumps(body).encode("utf-8"))

    def rows(self) -> list[str]:
        folder = self.data / "ai-log"
        return [json.loads(ln)["text"] for f in sorted(folder.rglob("*.jsonl")) if folder.exists()
                for ln in f.read_text(encoding="utf-8").splitlines() if ln]

    def test_privacy_prompts_are_never_logged(self):
        for prompt in ("/privacy exclude 'D:/work/client-acme'", "  /PRIVACY forget", "/privacy",
                       "\t\n/Privacy\nforget D:/work/client-acme", "\ufeff/privacy status"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.send(prompt), 0)
        self.assertEqual(self.rows(), [])
        self.assertFalse((self.data / common.ERROR_LOG).exists())

    def test_other_prompts_still_logged(self):
        prompts = ["Normal prompt.", "Please run /privacy exclude later", "/jvm D:/work/x", "/local-ai setup",
                   "/privacyfoo bar"]
        for prompt in prompts:
            self.send(prompt)
        self.assertEqual(self.rows(), prompts)


if __name__ == "__main__":
    unittest.main()
