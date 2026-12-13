"""Tests for agent_stack_common. Fictitious data only; everything lives in temp dirs.

Run: <PY> -I -m unittest discover -s <REPO>\\common\\hooks\\tests -t <REPO>\\common\\hooks\\tests
"""
import json
import multiprocessing
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent_stack_common as common  # noqa: E402

PARALLEL_PROCS = 8
PARALLEL_ROWS = 200


def _parallel_worker(path_str: str, worker_id: int, rows: int) -> None:
    """Top-level (picklable under spawn): append `rows` rows with a non-trivial payload."""
    path = Path(path_str)
    payload = "Привет, мир! " * 40 + f" worker={worker_id}"
    for i in range(rows):
        common.append_jsonl(path, {"w": worker_id, "i": i, "text": payload})


def _env_without(*names: str) -> dict:
    return {k: v for k, v in os.environ.items() if k not in names}


class RedactTests(unittest.TestCase):
    def test_redact_masks_all_secret_classes(self):
        # Fake tokens are assembled at runtime so no secret scanner trips on this file.
        pem = (
            "-----BEGIN RSA PRIVATE KEY-----\nMIIFAKEFAKEFAKE\nabcdefFAKE\n"
            "-----END RSA PRIVATE KEY-----"
        )
        secrets = {
            "hf": "hf_" + "a1B2" * 6,
            "github_pat": "github_pat_" + "Zz9_" * 8,
            "ghp": "ghp_" + "Q" * 25,
            "gho": "gho_" + "x" * 22,
            "sk": "sk-" + "proj_AbC-" * 4,
            "akia": "AKIA" + "ABCDEFGH12345678",
        }
        for name, secret in secrets.items():
            with self.subTest(name=name):
                out = common.redact(f"before {secret} after")
                self.assertNotIn(secret, out)
                self.assertIn("[REDACTED]", out)
                self.assertIn("before", out)
                self.assertIn("after", out)

        with self.subTest(name="pem"):
            out = common.redact(f"key:\n{pem}\ntail")
            self.assertNotIn("MIIFAKEFAKEFAKE", out)
            self.assertNotIn("PRIVATE KEY", out)
            self.assertIn("tail", out)

        with self.subTest(name="pem_unterminated"):
            out = common.redact("x\n-----BEGIN PRIVATE KEY-----\nMIIFAKEBODY\nmore")
            self.assertNotIn("MIIFAKEBODY", out)

        for text, leaked in (
            ("password=hunter2fake", "hunter2fake"),
            ("PASSWORD: hunter2fake", "hunter2fake"),
            ("db password =  hunter2fake rest", "hunter2fake"),
        ):
            with self.subTest(text=text):
                out = common.redact(text)
                self.assertNotIn(leaked, out)
                self.assertIn("[REDACTED]", out)
                self.assertIn("assword", out.lower())  # label kept, value masked

        with self.subTest(name="unix_profile_paths"):
            for text in ("see /Users/alice/work/a.py", "see /home/bob/src/b.py"):
                out = common.redact(text)
                self.assertNotIn("alice", out)
                self.assertNotIn("bob", out)
                self.assertTrue(out.startswith("see "))

        with self.subTest(name="windows_ascii_and_forward_slash"):
            self.assertNotIn("jdoe", common.redact(r"C:\Users\jdoe\proj\a.py"))
            self.assertNotIn("jdoe", common.redact("d:/users/jdoe/proj/a.py"))

    def test_redact_keeps_ordinary_text(self):
        text = "Refactor the parser in src/main.py; see https://example.com/home/page and sk-short."
        self.assertEqual(common.redact(text), text)

    def test_redact_cyrillic_profile_path_with_space(self):
        out = common.redact(r"open C:\Users\Иван Петров\Documents\notes.txt now")
        self.assertNotIn("Иван", out)
        self.assertNotIn("Петров", out)
        self.assertIn(r"\Documents\notes.txt", out)

        quoted = common.redact('path "C:\\Users\\Иван Петров" end')
        self.assertNotIn("Иван", quoted)
        self.assertNotIn("Петров", quoted)
        self.assertTrue(quoted.endswith('" end'))

        fwd = common.redact("C:/Users/Иван Петров/AppData/x")
        self.assertNotIn("Иван", fwd)
        self.assertNotIn("Петров", fwd)
        self.assertIn("/AppData/x", fwd)


class SlugTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_slug_stable_and_collision_resistant(self):
        a = self.tmp / "one" / "client-app"
        b = self.tmp / "two" / "client-app"
        a.mkdir(parents=True)
        b.mkdir(parents=True)
        sa1, sa2, sb = (common.project_slug(str(p)) for p in (a, a, b))
        self.assertEqual(sa1, sa2)
        self.assertNotEqual(sa1, sb)
        self.assertTrue(sa1.startswith("client-app-"))
        self.assertTrue(sb.startswith("client-app-"))
        self.assertRegex(sa1, r"^[A-Za-z0-9._-]{1,40}-[0-9a-f]{6}$")
        # path case / trailing separator do not change the slug
        self.assertEqual(common.project_slug(str(a).upper()), sa1)
        self.assertEqual(common.project_slug(str(a) + os.sep), sa1)

    def test_slug_uses_nearest_git_root(self):
        repo = self.tmp / "repo"
        deep = repo / "src" / "pkg"
        deep.mkdir(parents=True)
        (repo / ".git").mkdir()
        self.assertEqual(common.project_slug(str(deep)), common.project_slug(str(repo)))

        # `.git` may be a file (worktree / submodule)
        wt = self.tmp / "wt"
        (wt / "sub").mkdir(parents=True)
        (wt / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        self.assertEqual(common.project_slug(str(wt / "sub")), common.project_slug(str(wt)))

        # nested repo: the nearest one wins
        inner = repo / "vendor" / "inner"
        inner.mkdir(parents=True)
        (inner / ".git").mkdir()
        self.assertNotEqual(common.project_slug(str(inner)), common.project_slug(str(repo)))
        self.assertTrue(common.project_slug(str(inner / "x")).startswith("inner-"))

    def test_slug_without_git_uses_cwd_itself(self):
        if any((p / ".git").exists() for p in [self.tmp, *self.tmp.parents]):
            self.skipTest("temp dir is inside a git repository")
        plain = self.tmp / "plain" / "child"
        plain.mkdir(parents=True)
        self.assertTrue(common.project_slug(str(plain)).startswith("child-"))
        self.assertNotEqual(
            common.project_slug(str(plain)), common.project_slug(str(plain.parent))
        )

    def test_slug_never_contains_full_path(self):
        long_name = "Клиент Секрет! " + "x" * 80
        cases = [
            self.tmp / "client-secret-app",
            self.tmp / long_name,
            self.tmp / "Клиент Секрет",
            self.tmp / "a b&c",
        ]
        for p in cases:
            p.mkdir(parents=True)
            slug = common.project_slug(str(p))
            with self.subTest(path=p.name[:20]):
                self.assertRegex(slug, r"^[A-Za-z0-9._-]{1,40}-[0-9a-f]{6}$")
                for forbidden in ("/", "\\", ":", str(p), str(self.tmp), self.tmp.name):
                    self.assertNotIn(forbidden, slug)
        # non-ASCII-only name falls back to "project"
        self.assertTrue(common.project_slug(str(self.tmp / "Клиент Секрет")).startswith("project-"))
        # name is capped at 40 chars
        capped = common.project_slug(str(self.tmp / long_name))
        self.assertLessEqual(len(capped.rsplit("-", 1)[0]), 40)


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dd = Path(self._tmp.name) / "data"
        self.dd.mkdir()

    def _fake_home(self) -> tuple[Path, Path]:
        home = Path(self._tmp.name) / "home"
        default = home / ".claude" / "agent-stack"
        default.mkdir(parents=True, exist_ok=True)
        return home, default

    def test_data_dir_env_override_and_default(self):
        home, default = self._fake_home()
        override = Path(self._tmp.name) / "custom"
        (default / "data-dir.txt").write_text(f"{override}\n", encoding="utf-8")
        fake = {"USERPROFILE": str(home), "HOME": str(home)}
        with mock.patch.dict(os.environ, dict(fake, AGENT_STACK_DATA=str(override))):
            self.assertEqual(common.data_dir(), override)
            self.assertEqual((override, None), common.resolve_data_dir())
        with mock.patch.dict(os.environ, dict(_env_without("AGENT_STACK_DATA"), **fake), clear=True):
            self.assertEqual(common.data_dir(), default)
            self.assertEqual((default, None), common.resolve_data_dir())

    def test_data_dir_override_needs_user_allow_file(self):
        """A project's settings `env` reaches the hooks; only the user's data-dir.txt lets it count."""
        home, default = self._fake_home()
        override = Path(self._tmp.name) / "custom"
        allow = default / "data-dir.txt"
        fake = {"USERPROFILE": str(home), "HOME": str(home), "AGENT_STACK_DATA": str(override)}
        cases = {
            None: False, "": False, "# comment only\n": False, f"{override}-2\n": False,
            f"{override.parent}\n": False, f"{override / 'sub'}\n": False, "custom\n": False,
            f"# mine\n\n  {override}  \n": True, f"{str(override).upper()}\\\n": True,
            "\ufeff" + str(override).replace("\\", "/") + "\n": True, f'"{override}"\n': True,
            f"D:/elsewhere\n{override}\n": True,
        }
        for content, honoured in cases.items():
            with self.subTest(content=content), mock.patch.dict(os.environ, fake):
                if content is None:
                    allow.unlink(missing_ok=True)
                else:
                    allow.write_text(content, encoding="utf-8")
                path, reason = common.resolve_data_dir()
                self.assertEqual(override if honoured else default, path)
                self.assertEqual(honoured, reason is None, reason)
                if not honoured:
                    self.assertIn("data-dir.txt", reason)
        allow.write_text(f"{override}\n", encoding="utf-8")
        with mock.patch.dict(os.environ, dict(fake, AGENT_STACK_DATA="relative/dir")):
            path, reason = common.resolve_data_dir()
            self.assertEqual((default, "not an absolute path"), (path, reason))
        old = os.getcwd()
        os.chdir(override.parent)
        try:
            with mock.patch.dict(os.environ, fake):
                path, reason = common.resolve_data_dir()
                self.assertEqual(default, path)
                self.assertIn("current folder", reason)
        finally:
            os.chdir(old)

    def test_allow_file_through_link_not_trusted(self):
        home, default = self._fake_home()
        override = Path(self._tmp.name) / "custom"
        real = Path(self._tmp.name) / "elsewhere.txt"
        real.write_text(f"{override}\n", encoding="utf-8")
        try:
            os.symlink(real, default / "data-dir.txt")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not available")
        fake = {"USERPROFILE": str(home), "HOME": str(home), "AGENT_STACK_DATA": str(override)}
        with mock.patch.dict(os.environ, fake):
            self.assertEqual(default, common.data_dir())

    def test_kill_switch_env_and_file(self):
        with mock.patch.dict(os.environ, _env_without("AGENT_STACK_LOG"), clear=True):
            self.assertTrue(common.logging_enabled(self.dd))
            (self.dd / "OFF").write_text("", encoding="utf-8")
            self.assertFalse(common.logging_enabled(self.dd))
            (self.dd / "OFF").unlink()
            self.assertTrue(common.logging_enabled(self.dd))
        for value in ("off", "OFF", " Off "):
            with self.subTest(value=value):
                with mock.patch.dict(os.environ, {"AGENT_STACK_LOG": value}):
                    self.assertFalse(common.logging_enabled(self.dd))
        with mock.patch.dict(os.environ, {"AGENT_STACK_LOG": "on"}):
            self.assertTrue(common.logging_enabled(self.dd))
        # a data dir that does not exist yet is simply "enabled"
        with mock.patch.dict(os.environ, _env_without("AGENT_STACK_LOG"), clear=True):
            self.assertTrue(common.logging_enabled(self.dd / "missing"))

    def test_exclude_list(self):
        root = Path(self._tmp.name) / "secret-client"
        other = Path(self._tmp.name) / "secret-client-2"
        sub = root / "src"
        sub.mkdir(parents=True)
        other.mkdir()
        # no file -> nothing excluded
        self.assertFalse(common.is_excluded(self.dd, str(root)))
        (self.dd / "ai-log-exclude.txt").write_text(
            "# comment\n\n  " + str(root).upper() + "  \r\n", encoding="utf-8"
        )
        self.assertTrue(common.is_excluded(self.dd, str(root)))
        self.assertTrue(common.is_excluded(self.dd, str(sub)))  # inside an excluded root
        self.assertFalse(common.is_excluded(self.dd, str(other)))  # sibling with same prefix
        self.assertFalse(common.is_excluded(self.dd, str(Path(self._tmp.name))))

    def test_exclude_list_unreadable_fails_closed(self):
        # a directory where the file should be: exists but cannot be read as a file
        (self.dd / "ai-log-exclude.txt").mkdir()
        self.assertTrue(common.is_excluded(self.dd, str(Path(self._tmp.name) / "p")))


class AgentGeneratedTests(unittest.TestCase):
    def test_is_agent_generated(self):
        for marker in (
            "<task-notification", "<side-sessions-event", "<ci-monitor-event", "<system-reminder",
        ):
            with self.subTest(marker=marker):
                self.assertTrue(common.is_agent_generated(f"{marker}>x</...>"))
                self.assertTrue(common.is_agent_generated(f"\n  {marker} id=1>"))
        self.assertFalse(common.is_agent_generated("please fix the bug"))
        self.assertFalse(common.is_agent_generated(""))
        # a user quoting a tag mid-sentence is still a user prompt
        self.assertFalse(common.is_agent_generated("what does <system-reminder mean?"))
        self.assertFalse(common.is_agent_generated(None))  # type: ignore[arg-type]


class AppendTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_append_creates_dirs_and_writes_utf8_lines(self):
        path = self.tmp / "a" / "b" / "log.jsonl"
        self.assertTrue(common.append_jsonl(path, {"k": "Привет"}))
        self.assertTrue(common.append_jsonl(path, {"k": 2}))
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw)  # no CRLF translation
        self.assertIn("Привет".encode("utf-8"), raw)  # ensure_ascii=False
        lines = raw.decode("utf-8").split("\n")
        self.assertEqual(lines[-1], "")
        self.assertEqual([json.loads(x) for x in lines[:-1]], [{"k": "Привет"}, {"k": 2}])

    def test_append_jsonl_parallel_8_procs_x200_all_lines_valid(self):
        path = self.tmp / "parallel.jsonl"
        ctx = multiprocessing.get_context("spawn")
        procs = [
            ctx.Process(target=_parallel_worker, args=(str(path), w, PARALLEL_ROWS))
            for w in range(PARALLEL_PROCS)
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join(120)
            self.assertEqual(p.exitcode, 0)
        lines = path.read_bytes().decode("utf-8").split("\n")
        self.assertEqual(lines[-1], "")
        lines = lines[:-1]
        self.assertEqual(len(lines), PARALLEL_PROCS * PARALLEL_ROWS)
        seen = set()
        for line in lines:
            row = json.loads(line)  # raises on any glued/torn line
            seen.add((row["w"], row["i"]))
        self.assertEqual(len(seen), PARALLEL_PROCS * PARALLEL_ROWS)

    def test_append_truncates_big_row(self):
        path = self.tmp / "big.jsonl"
        row = {"id": "x", "small": "keep me", "text": "я" * 200_000, "n": 7}
        self.assertTrue(common.append_jsonl(path, row, max_bytes=2_000))
        raw = path.read_bytes()
        self.assertLessEqual(len(raw), 2_000)
        out = json.loads(raw.decode("utf-8"))
        self.assertIs(out["truncated"], True)
        self.assertEqual(out["small"], "keep me")
        self.assertEqual((out["id"], out["n"]), ("x", 7))
        self.assertTrue(0 < len(out["text"]) < 200_000)
        self.assertTrue(set(out["text"]) <= {"я"})
        self.assertEqual(len(row["text"]), 200_000)  # caller's dict untouched
        self.assertNotIn("truncated", row)

        # small rows are not marked
        self.assertTrue(common.append_jsonl(path, {"a": 1}))
        self.assertNotIn("truncated", json.loads(path.read_text("utf-8").splitlines()[-1]))

    def test_append_truncate_handles_multiple_big_fields_and_escapes(self):
        path = self.tmp / "multi.jsonl"
        row = {"a": '"\n' * 5_000, "b": "q" * 6_000, "c": "z"}
        self.assertTrue(common.append_jsonl(path, row, max_bytes=1_500))
        raw = path.read_bytes()
        self.assertLessEqual(len(raw), 1_500)
        self.assertTrue(json.loads(raw.decode("utf-8"))["truncated"])

    def test_append_returns_false_when_row_cannot_fit(self):
        path = self.tmp / "nofit.jsonl"
        row = {"n": 1, **{f"k{i}": i for i in range(500)}}  # no string fields to shrink
        self.assertFalse(common.append_jsonl(path, row, max_bytes=200))
        self.assertFalse(path.exists() and path.stat().st_size > 0)

    def test_append_never_raises_on_unwritable_dir(self):
        blocker = self.tmp / "iamafile"
        blocker.write_text("x", encoding="utf-8")
        bad = blocker / "sub" / "log.jsonl"  # parent is a regular file
        self.assertFalse(common.append_jsonl(bad, {"a": 1}))
        self.assertFalse(common.append_jsonl(self.tmp, {"a": 1}))  # a directory, not a file
        # non-JSON values are stringified rather than raising
        self.assertTrue(common.append_jsonl(self.tmp / "x.jsonl", {"a": {1, 2}}))
        # garbage rows and lone surrogates do not raise either
        self.assertIsInstance(common.append_jsonl(self.tmp / "g.jsonl", {"a": "\ud800"}), bool)
        self.assertFalse(common.append_jsonl(bad, None))  # type: ignore[arg-type]

    def test_log_error_writes_class_and_where_only(self):
        dd = self.tmp / "dd"
        try:
            raise ValueError("user prompt text SECRET-FAKE-123")
        except ValueError as exc:
            common.log_error(dd, "hook.ai_log\nforged line", exc)
        raw = (dd / "errors.log").read_text("utf-8")
        self.assertEqual(len(raw.splitlines()), 1)
        self.assertIn("ValueError", raw)
        self.assertIn("hook.ai_log", raw)
        self.assertNotIn("SECRET-FAKE-123", raw)

    def test_log_error_never_raises(self):
        blocker = self.tmp / "file"
        blocker.write_text("x", encoding="utf-8")
        common.log_error(blocker / "dd", "where", RuntimeError("boom"))
        common.log_error(None, "where", RuntimeError("boom"))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
