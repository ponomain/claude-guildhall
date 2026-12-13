"""Tests for state_tool. Fictitious data only; everything lives in temp dirs.

Run: <PY> -I -m unittest discover -s <REPO>\\common\\hooks\\tests -t <REPO>\\common\\hooks\\tests
"""
import contextlib
import io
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

import agent_stack_common as common  # noqa: E402
import state_tool  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402

SLUG = "demo-app-1a2b3c"
SECTIONS = ("Goal", "Done", "In progress", "Next", "Open questions")


class _TmpCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dd = Path(tmp.name) / "data"
        self.dd.mkdir()
        self.root = Path(tmp.name)


class StateToolTests(_TmpCase):
    def test_set_get_roundtrip(self):
        self.assertEqual(state_tool.get(self.dd, "jvm", SLUG), "")  # missing file
        state_tool.set_section(self.dd, "jvm", SLUG, "Goal", "Ship the demo\nвторая строка")
        state_tool.set_section(self.dd, "jvm", SLUG, "Next", "- write tests")
        text = state_tool.get(self.dd, "jvm", SLUG)
        headings = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(headings, list(SECTIONS))  # all headings, fixed order
        self.assertIn("Ship the demo\nвторая строка", text)
        self.assertIn("- write tests", text)
        self.assertRegex(text, r"(?m)^Updated: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        # overwrite one section, the other survives
        state_tool.set_section(self.dd, "jvm", SLUG, "Goal", "New goal")
        text = state_tool.get(self.dd, "jvm", SLUG)
        self.assertIn("New goal", text)
        self.assertNotIn("Ship the demo", text)
        self.assertIn("- write tests", text)
        # a heading-looking line inside a section cannot forge another section
        state_tool.set_section(self.dd, "local-ai", SLUG, "Done", "x\n## Goal\nforged")
        text = state_tool.get(self.dd, "local-ai", SLUG)
        self.assertEqual(re.findall(r"^## (.+)$", text, re.M), list(SECTIONS))
        self.assertIn("forged", text)
        # stacks are separate
        self.assertNotIn("forged", state_tool.get(self.dd, "jvm", SLUG))

    def test_atomic_replace_survives_crash(self):
        state_tool.set_section(self.dd, "jvm", SLUG, "Goal", "old goal")
        before = state_tool.get(self.dd, "jvm", SLUG)
        script = (
            "import os, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import state_tool\n"
            "from pathlib import Path\n"
            "os.replace = lambda *a, **k: os._exit(9)\n"  # killed after temp write, before replace
            "state_tool.set_section(Path(sys.argv[2]), sys.argv[3], sys.argv[4], 'Goal', 'NEW goal')\n"
        )
        for slug in (SLUG, "fresh-ffffff"):
            proc = subprocess.run(
                [sys.executable, "-I", "-c", script, str(HOOKS), str(self.dd), "jvm", slug],
                capture_output=True, timeout=60,
            )
            self.assertEqual(proc.returncode, 9, proc.stderr)
        self.assertEqual(state_tool.get(self.dd, "jvm", SLUG), before)
        self.assertNotIn("NEW goal", before)
        folder = self.dd / "state" / "jvm"
        self.assertFalse((folder / "fresh-ffffff.md").exists())  # no half file under the final name
        self.assertEqual(state_tool.list_projects(self.dd, "jvm"), [SLUG])  # temp leftovers ignored

    def test_section_name_whitelist(self):
        for bad in ("goal", "Notes", "", "Goal\n## Done", "Updated", "Goal ", "## Goal"):
            with self.subTest(section=bad):
                with self.assertRaises(ValueError):
                    state_tool.set_section(self.dd, "jvm", SLUG, bad, "x")
        self.assertFalse((self.dd / "state").exists())  # nothing created by rejected calls
        for ok in SECTIONS:
            state_tool.set_section(self.dd, "jvm", SLUG, ok, f"text of {ok}")

    def test_stack_and_slug_validation_rejects_traversal(self):
        for bad_stack in ("other", "JVM", "", "..", "jvm/..", "jvm\\x", "local-ai/"):
            with self.subTest(stack=bad_stack):
                with self.assertRaises(ValueError):
                    state_tool.get(self.dd, bad_stack, SLUG)
                with self.assertRaises(ValueError):
                    state_tool.set_section(self.dd, bad_stack, SLUG, "Goal", "x")
                with self.assertRaises(ValueError):
                    state_tool.list_projects(self.dd, bad_stack)
        for bad_slug in ("..", ".", "../x", "a/b", "a\\b", "", "x" * 61, "a b", "..\\..\\evil", ".hidden", "name.", "C:evil", "é"):
            with self.subTest(slug=bad_slug):
                with self.assertRaises(ValueError):
                    state_tool.get(self.dd, "jvm", bad_slug)
                with self.assertRaises(ValueError):
                    state_tool.set_section(self.dd, "jvm", bad_slug, "Goal", "x")
        self.assertEqual(list(self.dd.iterdir()), [])
        state_tool.set_section(self.dd, "jvm", "x" * 60, "Goal", "ok")  # boundary length is allowed

    def test_state_inside_data_dir_only(self):
        before = {p for p in self.root.rglob("*")}
        state_tool.set_section(self.dd, "local-ai", SLUG, "Goal", "inside")
        after = {p for p in self.root.rglob("*")}
        new = after - before
        self.assertTrue(new)
        state_root = (self.dd / "state").resolve()
        for p in new:
            self.assertTrue(p.resolve() == self.dd.resolve() / "state" or state_root in p.resolve().parents, p)
        self.assertEqual(
            sorted(p.name for p in (self.dd / "state" / "local-ai").iterdir()), [f"{SLUG}.md"]
        )  # temp file gone after a successful write

    def test_redacts_and_caps_section_text(self):
        secret = "hf_" + "A1b2C3d4E5" * 3
        state_tool.set_section(self.dd, "jvm", SLUG, "Goal", f"token {secret} end")
        text = state_tool.get(self.dd, "jvm", SLUG)
        self.assertNotIn(secret, text)
        self.assertIn(common.REDACTED, text)
        state_tool.set_section(self.dd, "jvm", SLUG, "Next", "z" * 10_000)
        text = state_tool.get(self.dd, "jvm", SLUG)
        body = text.split("## Next\n", 1)[1].split("\n## ", 1)[0].rstrip("\n")
        self.assertLessEqual(len(body), state_tool.MAX_SECTION_CHARS)
        self.assertIn("truncated", body)
        self.assertEqual(body.count("z"), len(body) - len(state_tool.TRUNCATION_NOTE))
        # a short text is stored untouched
        state_tool.set_section(self.dd, "jvm", SLUG, "Done", "short")
        self.assertNotIn("truncated", state_tool.get(self.dd, "jvm", SLUG).split("## Done\n", 1)[1].split("\n## ", 1)[0])

    def test_list_projects_orders_by_mtime(self):
        self.assertEqual(state_tool.list_projects(self.dd, "jvm"), [])  # no folder yet
        for i, slug in enumerate(("aaa-111111", "bbb-222222", "ccc-333333")):
            state_tool.set_section(self.dd, "jvm", slug, "Goal", slug)
            p = self.dd / "state" / "jvm" / f"{slug}.md"
            os.utime(p, (1_000_000 + i * 100, 1_000_000 + i * 100))
        (self.dd / "state" / "jvm" / "stray.txt").write_text("x", encoding="utf-8")
        self.assertEqual(state_tool.list_projects(self.dd, "jvm"), ["ccc-333333", "bbb-222222", "aaa-111111"])
        os.utime(self.dd / "state" / "jvm" / "aaa-111111.md", (2_000_000, 2_000_000))
        self.assertEqual(state_tool.list_projects(self.dd, "jvm")[0], "aaa-111111")
        self.assertEqual(state_tool.list_projects(self.dd, "local-ai"), [])


class CliTests(_TmpCase):
    def _run(self, argv, stdin_text=None):
        out, err = io.StringIO(), io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO((stdin_text or "").encode("utf-8")), encoding="utf-8")
        with mock.patch.dict(os.environ, isolated_env(self.root, self.dd)), \
                mock.patch.object(sys, "stdin", stdin), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = state_tool.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_slug_matches_project_slug(self):
        proj = self.root / "My Project"
        (proj / ".git").mkdir(parents=True)
        sub = proj / "src" / "deep"
        sub.mkdir(parents=True)
        code, out, err = self._run(["slug", str(sub)])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.strip(), common.project_slug(str(sub)))
        self.assertRegex(out.strip(), r"^my-project-[0-9a-f]{6}$")

    def test_cli_set_get_list_and_errors(self):
        code, out, err = self._run(["set", "jvm", SLUG, "Goal"], "Привет\nworld")
        self.assertEqual((code, out, err), (0, "", ""))
        code, out, err = self._run(["get", "jvm", SLUG])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Привет\nworld", out)
        code, out, err = self._run(["list", "jvm"])
        self.assertEqual((code, out.split(), err), (0, [SLUG], ""))
        code, out, err = self._run(["get", "jvm", "nope-000000"])
        self.assertEqual((code, out, err), (0, "", ""))  # missing state is not an error
        for argv in (
            [], ["bogus"], ["get"], ["get", "jvm"], ["get", "other", SLUG], ["get", "jvm", "../x"],
            ["set", "jvm", SLUG, "Nope"], ["set", "jvm", SLUG], ["list"], ["list", "x"], ["slug", "a", "b"],
            ["get", "jvm", SLUG, "extra"],
        ):
            with self.subTest(argv=argv):
                code, out, err = self._run(argv, "x")
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertTrue(err.strip())
                self.assertNotIn("Traceback", err)
        # invalid UTF-8 on stdin -> exit 2, no traceback
        bad = io.TextIOWrapper(io.BytesIO(b"\xff\xfe\xfa"), encoding="utf-8")
        err = io.StringIO()
        with mock.patch.dict(os.environ, isolated_env(self.root, self.dd)), \
                mock.patch.object(sys, "stdin", bad), contextlib.redirect_stderr(err):
            self.assertEqual(state_tool.main(["set", "jvm", SLUG, "Goal"]), 2)
        self.assertNotIn("Traceback", err.getvalue())

    def test_cli_end_to_end_subprocess_utf8(self):
        env = dict(os.environ, **isolated_env(self.root, self.dd))
        run = lambda *a, **k: subprocess.run(  # noqa: E731
            [sys.executable, "-I", str(HOOKS / "state_tool.py"), *a], env=env, capture_output=True, timeout=60, **k)
        p = run("set", "local-ai", SLUG, "Open questions", input="вопрос ✓".encode("utf-8"))
        self.assertEqual((p.returncode, p.stdout), (0, b""), p.stderr)
        p = run("get", "local-ai", SLUG)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("вопрос ✓", p.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
