"""Tests for `agent_stack_cli exclude add|remove [<path>]` (current project root) and `forget`.

Fictitious data only; everything lives in temp dirs.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent_stack_cli as cli  # noqa: E402
import agent_stack_common as common  # noqa: E402
from _isolation import isolated_env  # noqa: E402
from test_cli import CliTestCase, _make_dir_link  # noqa: E402

CLI_PATH = Path(cli.__file__).resolve()
SECRET = "UNIQUE-CONTENT-7c1e-never-print"


class CwdMixin:
    def chdir(self, path: Path) -> None:
        old = os.getcwd()
        os.chdir(path)
        self.addCleanup(os.chdir, old)

    def make_git_root(self, name: str = "demo-repo", git_file: bool = False) -> Path:
        root = self.base / name
        nested = root / "src" / "pkg"
        nested.mkdir(parents=True)
        if git_file:
            (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        else:
            (root / ".git").mkdir()
        return root


class ExcludeCurrentRootTests(CwdMixin, CliTestCase):
    def excludes(self) -> list[str]:
        return [ln for ln in (self.dd / common.EXCLUDE_FILE).read_text(encoding="utf-8").splitlines() if ln]

    def test_add_without_path_uses_git_root_of_nested_cwd(self):
        root = self.make_git_root()
        self.chdir(root / "src" / "pkg")
        code, out, err = self.run_cli("exclude", "add")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn(str(root), out)
        self.assertEqual(self.excludes(), [str(root)])
        self.assertTrue(common.is_excluded(self.dd, str(root / "src")))

    def test_add_without_path_git_file_counts(self):
        root = self.make_git_root(git_file=True)
        self.chdir(root / "src")
        self.assertEqual(self.run_cli("exclude", "add")[0], 0)
        self.assertEqual(self.excludes(), [str(root)])

    def test_add_without_path_no_git_uses_cwd(self):
        plain = self.base / "plain" / "inner"
        plain.mkdir(parents=True)
        self.chdir(plain)
        code, out, _ = self.run_cli("exclude", "add")
        self.assertEqual(code, 0)
        self.assertIn(str(plain), out)
        self.assertEqual(self.excludes(), [str(plain)])

    def test_remove_without_path(self):
        root = self.make_git_root()
        self.run_cli("exclude", "add", str(root))
        self.chdir(root / "src" / "pkg")
        code, out, _ = self.run_cli("exclude", "remove")
        self.assertEqual(code, 0)
        self.assertIn(str(root), out)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertFalse(common.is_excluded(self.dd, str(root)))

    def test_explicit_path_still_works_and_prints_it(self):
        proj = self.base / "Explicit Proj"
        proj.mkdir()
        code, out, _ = self.run_cli("exclude", "add", str(proj))
        self.assertEqual(code, 0)
        self.assertIn(str(proj), out)
        code, out, _ = self.run_cli("exclude", "remove", str(proj))
        self.assertEqual(code, 0)
        self.assertIn(str(proj), out)


class ForgetTests(CwdMixin, CliTestCase):
    def setUp(self):
        super().setUp()
        self.proj = self.make_git_root("target-proj")
        self.other = self.make_git_root("other-proj")
        self.slug = common.project_slug(str(self.proj))
        self.other_slug = common.project_slug(str(self.other))
        self.assertNotEqual(self.slug, self.other_slug)

    def row(self, slug: str, n: int) -> bytes:
        return (json.dumps({"ts": f"2026-11-0{n}T00:00:00+00:00", "project": slug, "summary": SECRET},
                           ensure_ascii=False) + "\n").encode("utf-8")

    def seed(self) -> None:
        for slug in (self.slug, self.other_slug):
            folder = self.dd / "ai-log" / slug
            folder.mkdir(parents=True)
            (folder / "2026-11-01.jsonl").write_bytes(self.row(slug, 1) + self.row(slug, 2))
            (folder / "2026-11-02.jsonl").write_bytes(self.row(slug, 3))
        wl = self.dd / "worklog"
        wl.mkdir()
        self.mixed = wl / "2026-11.jsonl"
        self.mixed_other = b"{not json " + SECRET.encode() + b"\r\n" + self.row(self.other_slug, 1) + b"\n"
        self.mixed.write_bytes(self.row(self.slug, 1) + b"{not json " + SECRET.encode() + b"\r\n"
                               + self.row(self.other_slug, 1) + self.row(self.slug, 2) + b"\n")
        self.only_target = wl / "2026-10.jsonl"
        self.only_target.write_bytes(self.row(self.slug, 1) + self.row(self.slug, 2) + self.row(self.slug, 3))
        self.only_other = wl / "2026-09.jsonl"
        self.only_other.write_bytes(self.row(self.other_slug, 4) + b"garbage-no-newline")
        for rel in ("state/x/state.json", "state/inbox/note.txt", "reports/r.md", "retro/a.md",
                    "reviewed.json", "errors.log", "OFF", common.EXCLUDE_FILE, cli.SETUP_FLAG):
            p = self.dd / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(self.slug + "\n", encoding="utf-8")

    def snapshot(self) -> dict:
        return {str(p.relative_to(self.dd)): p.read_bytes() for p in self.dd.rglob("*") if p.is_file()}

    def test_dry_run_prints_counts_only_and_changes_nothing(self):
        self.seed()
        before = self.snapshot()
        code, out, err = self.run_cli("forget", str(self.proj))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.snapshot(), before)
        lines = out.splitlines()
        self.assertIn("ai-log: 2 files, 3 rows", lines)
        self.assertIn("worklog: 5 rows in 2 files", lines)
        self.assertIn("use --delete to remove", out)
        self.assertNotIn(SECRET, out)
        self.assertEqual(lines[0], f"project: {self.slug}")  # the slug only, never the path
        self.assertNotIn(str(self.proj), out)

    def test_delete_removes_only_target(self):
        self.seed()
        before = self.snapshot()
        code, out, err = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn(SECRET, out)
        self.assertFalse((self.dd / "ai-log" / self.slug).exists())
        self.assertFalse(self.only_target.exists(), "a worklog file that becomes empty is deleted")
        self.assertEqual(self.mixed.read_bytes(), self.mixed_other)
        after = self.snapshot()
        for rel, data in before.items():
            if self.slug in rel.replace("\\", "/").split("/") or rel.startswith("worklog"):
                continue
            self.assertEqual(after.get(rel), data, rel)  # other project + protected files byte-identical
        self.assertEqual(self.only_other.read_bytes(), before[str(Path("worklog/2026-09.jsonl"))])
        self.assertEqual([ln for ln in out.splitlines() if ln.strip()][0], f"project: {self.slug}")
        self.assertEqual(len([ln for ln in out.splitlines() if ln.strip()]), 2)
        # idempotent
        code, out, _ = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)
        self.assertEqual(code, 0)
        self.assertEqual(self.snapshot(), after)

    def test_untouched_worklog_file_is_not_rewritten(self):
        self.seed()
        old = os.stat(self.only_other)
        os.utime(self.only_other, ns=(old.st_atime_ns, 1_000_000_000))
        self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)
        self.assertEqual(os.stat(self.only_other).st_mtime_ns, 1_000_000_000)
        self.assertEqual([p.name for p in (self.dd / "worklog").iterdir() if p.suffix != ".jsonl"], [])

    def test_no_argument_uses_project_root_of_nested_cwd(self):
        self.seed()
        self.chdir(self.proj / "src" / "pkg")
        code, out, _ = self.run_cli("forget", "--delete", "--expect-slug", self.slug)
        self.assertEqual(code, 0)
        self.assertFalse((self.dd / "ai-log" / self.slug).exists())
        self.assertTrue((self.dd / "ai-log" / self.other_slug).exists())

    def test_case_and_slash_variant_gives_same_slug(self):
        self.seed()
        variant = str(self.proj).replace("\\", "/").upper() + "/"
        if os.name != "nt":
            variant = str(self.proj) + "/"
        code, out, _ = self.run_cli("forget", variant)
        self.assertEqual(code, 0)
        self.assertIn("ai-log: 2 files, 3 rows", out.splitlines())

    def test_project_that_no_longer_exists(self):
        gone = self.base / "Gone Project"
        slug = common.project_slug(str(gone))
        folder = self.dd / "ai-log" / slug
        folder.mkdir(parents=True)
        (folder / "2026-01-01.jsonl").write_bytes(self.row(slug, 1))
        code, _, _ = self.run_cli("forget", str(gone), "--delete", "--expect-slug", slug)
        self.assertEqual(code, 0)
        self.assertFalse(folder.exists())

    def test_missing_project_inside_another_git_root_is_not_walked_up(self):
        gone = self.proj / "deleted-sub"
        code, out, _ = self.run_cli("forget", str(gone))
        self.assertEqual(code, 0)
        self.seed()
        code, out, _ = self.run_cli("forget", str(gone))
        self.assertIn("ai-log: 0 files, 0 rows", out.splitlines())

    def test_empty_data_dir(self):
        code, out, _ = self.run_cli("forget", str(self.proj))
        self.assertEqual(code, 0)
        self.assertIn("ai-log: 0 files, 0 rows", out.splitlines())
        self.assertIn("worklog: 0 rows in 0 files", out.splitlines())

    def test_unknown_option_is_usage_error(self):
        self.seed()
        before = self.snapshot()
        self.assertEqual(self.run_cli("forget", str(self.proj), "--force")[0], 2)
        self.assertEqual(self.run_cli("forget", "--delete", "--yes")[0], 2)
        self.assertEqual(self.snapshot(), before)

    def test_refuses_when_slug_folder_is_a_link(self):
        target = self.base / "outside"
        target.mkdir()
        (target / "keep.jsonl").write_text("x\n", encoding="utf-8")
        (self.dd / "ai-log").mkdir()
        if not _make_dir_link(self.dd / "ai-log" / self.slug, target):
            self.skipTest("cannot create a symlink or a junction on this account")
        code, out, err = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("refused: "))
        self.assertNotIn(str(target), err)
        self.assertTrue((target / "keep.jsonl").exists())
        self.assertEqual(self.run_cli("forget", str(self.proj))[0], 2)

    def test_refuses_when_worklog_is_a_link(self):
        self.seed()
        real = self.base / "real-worklog"
        (self.dd / "worklog").rename(real)
        if not _make_dir_link(self.dd / "worklog", real):
            self.skipTest("cannot create a symlink or a junction on this account")
        before = {p.name: p.read_bytes() for p in real.iterdir()}
        code, _, err = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("refused: "))
        self.assertEqual({p.name: p.read_bytes() for p in real.iterdir()}, before)
        self.assertTrue((self.dd / "ai-log" / self.slug).exists(), "nothing deleted before the refusal")

    def test_refuses_when_data_dir_is_a_link(self):
        real = self.base / "real-data"
        real.mkdir()
        (real / "ai-log" / self.slug).mkdir(parents=True)
        (real / "ai-log" / self.slug / "a.jsonl").write_bytes(self.row(self.slug, 1))
        link = self.base / "linked-data"
        if not _make_dir_link(link, real):
            self.skipTest("cannot create a symlink or a junction on this account")
        with mock.patch.dict(os.environ, isolated_env(self.base, link)):
            self.assertEqual(self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)[0], 2)
        self.assertTrue((real / "ai-log" / self.slug / "a.jsonl").exists())

    def test_invalid_slug_is_refused(self):
        with mock.patch.object(common, "slug_for_root", return_value="..\\evil-abcdef"):
            code, _, err = self.run_cli("forget", str(self.proj), "--delete", "--expect-slug", self.slug)
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("refused: "))

    def test_slug_pattern_matches_what_project_slug_produces(self):
        for name in ("A B", "...", "x" * 90, "Проект", "a..b", "-.-"):
            self.assertRegex(common.slug_for_root(str(self.base / name)), cli.SLUG_RE)

    def test_status_unchanged(self):
        self.seed()
        _, before, _ = self.run_cli("status")
        self.run_cli("forget", str(self.other))
        _, after, _ = self.run_cli("status")
        self.assertEqual(before, after)
        self.assertEqual([ln.split(":")[0] for ln in after.splitlines()],
                         ["data dir", "logging", "ai-log", "worklog", "state", "reports", "excluded projects",
                          "setup"])


class ForgetIsolatedModeTests(unittest.TestCase):
    def test_forget_and_exclude_under_python_isolated_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            dd = base / "data"
            root = base / "iso-proj"
            nested = root / "a" / "b"
            nested.mkdir(parents=True)
            (root / ".git").mkdir()
            slug = common.project_slug(str(root))
            (dd / "ai-log" / slug).mkdir(parents=True)
            (dd / "ai-log" / slug / "2026-11-01.jsonl").write_text('{"p": 1}\n', encoding="utf-8")
            (dd / "worklog").mkdir()
            (dd / "worklog" / "2026-11.jsonl").write_text(json.dumps({"project": slug}) + "\n", encoding="utf-8")
            env = {**os.environ, **isolated_env(base, dd)}

            def run(*argv):
                res = subprocess.run([sys.executable, "-I", str(CLI_PATH), *argv], capture_output=True,
                                     text=True, env=env, cwd=str(nested), timeout=60)
                return res.returncode, res.stdout, res.stderr

            code, out, err = run("forget")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("ai-log: 1 files, 1 rows", out.splitlines())
            self.assertIn("worklog: 1 rows in 1 files", out.splitlines())
            self.assertEqual(out.splitlines()[0], f"project: {slug}")
            self.assertEqual(run("forget", "--delete")[0], 2)  # --expect-slug is required
            self.assertEqual(run("forget", "--delete", "--expect-slug", slug)[0], 0)
            self.assertFalse((dd / "ai-log" / slug).exists())
            self.assertFalse((dd / "worklog" / "2026-11.jsonl").exists())
            code, out, _ = run("exclude", "add")
            self.assertEqual(code, 0)
            self.assertIn(str(root), out)
            self.assertEqual(run("exclude", "list")[1].strip(), str(root))


if __name__ == "__main__":
    unittest.main()
