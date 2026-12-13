"""Security-hardening tests (audit of the common layer). Fictitious data only; temp dirs only.

Run: <PY> -I -m unittest discover -s <REPO>\\common\\hooks\\tests -t <REPO>\\common\\hooks\\tests
"""
import contextlib
import io
import json
import os
import re
import shutil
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
import retro_guard  # noqa: E402
import state_tool  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SESSION = "0f0e0d0c-1111-4222-8333-444455556666"
AGENT_ID = "a0123456789abcdef"
CWD = r"C:\Users\jdoe\work\demo-shop"
SLUG = "demo-app-1a2b3c"
HEX = "0123456789abcdef"


def _make_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                          capture_output=True, timeout=30)
    return proc.returncode == 0 and link.exists()


# ---------------------------------------------------------------- 2. redact

class RedactNewRulesTests(unittest.TestCase):
    def test_authorization_headers(self):
        tok = "abcDEF123456" + "x" * 10
        for text in (f"Authorization: Bearer {tok}", f"authorization: basic {tok}=",
                     f'-H "Authorization: Bearer {tok}" next'):
            with self.subTest(text=text):
                out = common.redact(text)
                self.assertNotIn(tok, out)
                self.assertIn(common.REDACTED, out)
                self.assertIn("uthorization", out)

    def test_url_userinfo(self):
        at = "@"  # assembled at runtime so the repo's e-mail scanner does not flag the fixtures
        for text, secret, keep in (
            (f"db postgres://u:pfake{at}db.example.org:5432/x", "u:pfake", "postgres://"),
            (f"clone https://user:pa55fake{at}git.example.com/r.git", "pa55fake", "git.example.com/r.git"),
        ):
            with self.subTest(text=text):
                out = common.redact(text)
                self.assertNotIn(secret, out)
                self.assertIn(keep, out)
                self.assertIn(common.REDACTED, out)
        out = common.redact(f"https://user:pa55fake{at}host.example.com/")
        self.assertTrue(out.startswith("https://"))
        self.assertIn(at + "host.example.com/", out)
        self.assertNotIn("user", out)

    def test_key_value_forms(self):
        for text, leaked, key in (
            ("api_key=fakeval123", "fakeval123", "api_key"),
            ("API-KEY: fakeval123", "fakeval123", "API-KEY"),
            ("apikey = 'fakeval123'", "fakeval123", "apikey"),
            ("OPENAI_API_KEY=fakeval123", "fakeval123", "API_KEY"),
            ("token: fakeval123, next", "fakeval123", "token"),
            ("GITHUB_TOKEN=fakeval123;x", "fakeval123", "TOKEN"),
            ("secret=fakeval123", "fakeval123", "secret"),
            ("passwd=fakeval123", "fakeval123", "passwd"),
            ("pwd: fakeval123", "fakeval123", "pwd"),
            ("access_key=fakeval123", "fakeval123", "access_key"),
            ("accesskey=fakeval123", "fakeval123", "accesskey"),
            ("client-secret: \"fakeval123\"", "fakeval123", "client-secret"),
            ('{"api_key": "fakeval123"}', "fakeval123", '"api_key"'),
        ):
            with self.subTest(text=text):
                out = common.redact(text)
                self.assertNotIn(leaked, out)
                self.assertIn(key, out)
                self.assertIn(common.REDACTED, out)
        out = common.redact("token: fakeval123, next")
        self.assertTrue(out.endswith(", next"))

    def test_jwt_slack_google(self):
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlZmFrZQ"
        slack = "xoxb-" + "1234567890-abcdefFAKE"
        google = "AIza" + "S" * 20 + "_-" + "q" * 13
        for secret in (jwt, slack, "xoxp-" + "9" * 12, google):
            with self.subTest(secret=secret[:6]):
                out = common.redact(f"before {secret} after")
                self.assertNotIn(secret, out)
                self.assertEqual(out, f"before {common.REDACTED} after")

    def test_prose_not_mangled(self):
        for text in (
            "the token count is 5",
            "password policy requires 12 chars",
            "Rotate the secret before release.",
            "pwd prints the working dir",
            "see https://example.com/a@b and mailto:x" + "@" + "example.com",
            "eyJ is a prefix; AIza too; xox is a word",
        ):
            with self.subTest(text=text):
                self.assertEqual(common.redact(text), text)

    def test_no_catastrophic_backtracking(self):
        size = 200_000
        units = (
            "eyJ", "eyJa.", "a" * 9 + ".", "sk-", "token_", "token ", "a://a:", "x://", "AIza", "xoxb-",
            "C:\\" + "Users\\", "/" + "home/", "Authorization: ", "password ", "-----BEGIN ", "api_key_x_",
            "u:p@", "hf_", ":", "=",
        )
        for unit in units:
            text = unit * (size // len(unit) + 1)
            with self.subTest(unit=unit):
                start = time.perf_counter()
                common.redact(text)
                self.assertLess(time.perf_counter() - start, 2.0)
        mixed = "".join(units) * (size // len("".join(units)) + 1)
        start = time.perf_counter()
        common.redact(mixed)
        self.assertLess(time.perf_counter() - start, 2.0)


# ---------------------------------------------------------------- 3. data_dir

class DataDirTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # Every value below is also listed in the fake home's data-dir.txt, so these tests check
        # the absolute / not-inside-cwd rules on their own.
        self.default = self.tmp / "home" / ".claude" / "agent-stack"

    def _env(self, value) -> dict:
        return isolated_env(self.tmp, value)

    def test_relative_override_ignored(self):
        with mock.patch.dict(os.environ, self._env("rel\\data")):
            self.assertEqual(common.data_dir(), self.default)
        with mock.patch.dict(os.environ, self._env("..\\data")):
            self.assertEqual(common.data_dir(), self.default)

    def test_override_under_cwd_ignored(self):
        work = self.tmp / "Proj"
        (work / "sub").mkdir(parents=True)
        old = os.getcwd()
        os.chdir(work)
        self.addCleanup(os.chdir, old)
        for value in (str(work / "sub"), str(work), str(work).upper() + "\\Data", str(work / "sub" / ".." / "x")):
            with self.subTest(value=value):
                with mock.patch.dict(os.environ, self._env(value)):
                    self.assertEqual(common.data_dir(), self.default)
        sibling = self.tmp / "Proj-data"  # same prefix, not inside
        with mock.patch.dict(os.environ, self._env(sibling)):
            self.assertEqual(common.data_dir(), sibling)

    def test_valid_absolute_override(self):
        target = self.tmp / "custom"
        with mock.patch.dict(os.environ, self._env(target)):
            self.assertEqual(common.data_dir(), target)

    def test_valid_absolute_override_not_listed_ignored(self):
        target = self.tmp / "custom"
        env = self._env(self.tmp / "something-else")
        env[common.ENV_DATA] = str(target)
        with mock.patch.dict(os.environ, env):
            self.assertEqual(common.data_dir(), self.default)


# ---------------------------------------------------------------- 5. append_jsonl reparse points

@unittest.skipUnless(os.name == "nt", "junctions are Windows-only")
class AppendReparseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dd = self.tmp / "data"
        self.dd.mkdir()
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        patcher = mock.patch.dict(os.environ, isolated_env(self.tmp, self.dd))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _junction(self, link: Path) -> None:
        if not _make_junction(link, self.outside):
            self.skipTest("cannot create a junction here")
        self.addCleanup(lambda: os.path.isdir(link) and os.rmdir(link))

    def test_target_dir_junction_refused(self):
        self._junction(self.dd / "worklog")
        self.assertFalse(common.append_jsonl(self.dd / "worklog" / "2026-12.jsonl", {"a": 1}))
        self.assertEqual(list(self.outside.iterdir()), [])
        err = (self.dd / common.ERROR_LOG).read_text(encoding="utf-8")
        row = json.loads(err.splitlines()[-1])
        self.assertEqual(set(row), {"ts", "where", "exc"})
        self.assertNotIn("outside", err)

    def test_intermediate_junction_refused(self):
        self._junction(self.dd / "a")
        self.assertFalse(common.append_jsonl(self.dd / "a" / "b" / "x.jsonl", {"a": 1}))
        self.assertEqual(list(self.outside.iterdir()), [])  # no dir created through the junction

    def test_data_dir_itself_junction_refused(self):
        link = self.tmp / "dd-link"
        self._junction(link)
        with mock.patch.dict(os.environ, isolated_env(self.tmp, link)):
            self.assertFalse(common.append_jsonl(link / "errors.log", {"a": 1}))
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_plain_dirs_still_work(self):
        self.assertTrue(common.append_jsonl(self.dd / "worklog" / "x.jsonl", {"a": 1}))
        self.assertTrue(common.is_reparse_point(self.dd) is False)


# ---------------------------------------------------------------- 1. state_tool

class _CliCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dd = self.root / "data"
        self.dd.mkdir()
        self.inbox = self.dd / "state" / "inbox"

    def _run(self, argv, stdin_text=""):
        out, err = io.StringIO(), io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO(stdin_text.encode("utf-8")), encoding="utf-8")
        with mock.patch.dict(os.environ, isolated_env(self.root, self.dd)), \
                mock.patch.object(sys, "stdin", stdin), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = state_tool.main(argv)
        return code, out.getvalue(), err.getvalue()


class SlugNoArgTests(_CliCase):
    def test_slug_without_argument_uses_cwd(self):
        proj = self.root / "Demo Proj"
        (proj / ".git").mkdir(parents=True)
        sub = proj / "src"
        sub.mkdir()
        old = os.getcwd()
        os.chdir(sub)
        self.addCleanup(os.chdir, old)
        code, out, err = self._run(["slug"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, common.project_slug(str(sub)) + "\n")
        code, out2, _ = self._run(["slug", str(sub)])  # explicit form still works
        self.assertEqual((code, out2), (0, out))
        self.assertEqual(self._run(["slug", "a", "b"])[0], 2)


class InboxTests(_CliCase):
    def test_inbox_new_prints_path_and_creates_folder_only(self):
        code, out, err = self._run(["inbox-new"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("\n"), 1)
        path = Path(out.strip())
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.parent, self.inbox)
        self.assertRegex(path.name, r"^[a-f0-9]{16}\.txt$")
        self.assertTrue(self.inbox.is_dir())
        self.assertFalse(path.exists())
        self.assertNotEqual(self._run(["inbox-new"])[1], out)  # random each time
        self.assertEqual(self._run(["inbox-new", "x"])[0], 2)

    def _drop(self, data: bytes, name: str = HEX + ".txt") -> Path:
        self.inbox.mkdir(parents=True, exist_ok=True)
        p = self.inbox / name
        p.write_bytes(data)
        return p

    def test_from_inbox_success_bom_redaction_escape_and_delete(self):
        secret = "hf_" + "A1b2C3d4E5" * 3
        p = self._drop("\ufeffПривет\n## Goal\nforged ".encode("utf-8") + secret.encode() + b"\n")
        code, out, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", p.name], "IGNORED STDIN")
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertFalse(p.exists())
        text = state_tool.get(self.dd, "jvm", SLUG)
        self.assertIn("Привет", text)
        self.assertNotIn("\ufeff", text)
        self.assertNotIn(secret, text)
        self.assertNotIn("IGNORED", text)
        self.assertEqual(re.findall(r"^## (.+)$", text, re.M), list(state_tool.SECTIONS))

    def test_from_inbox_bad_names_rejected(self):
        self._drop(b"x")
        for bad in ("..\\" + HEX + ".txt", "../" + HEX + ".txt", HEX.upper() + ".txt", HEX[:15] + ".txt",
                    HEX + "a.txt", HEX + ".txt ", HEX + ".txt.", HEX + ".TXT", HEX + ".md", "",
                    str(self.inbox / (HEX + ".txt")), "..", HEX + ".txt\n", "sub\\" + HEX + ".txt"):
            with self.subTest(name=bad):
                code, out, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", bad])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertTrue(err.strip())
                self.assertNotIn("Traceback", err)
        self.assertTrue((self.inbox / (HEX + ".txt")).exists())  # untouched by rejected names
        self.assertEqual(state_tool.get(self.dd, "jvm", SLUG), "")

    def test_from_inbox_missing_file(self):
        code, out, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", HEX + ".txt"])
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn("Traceback", err)

    def test_from_inbox_oversize_refused_and_deleted(self):
        p = self._drop(b"z" * (64 * 1024 + 1))
        code, _, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", p.name])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertFalse(p.exists())
        self.assertEqual(state_tool.get(self.dd, "jvm", SLUG), "")
        p = self._drop(b"z" * (64 * 1024))  # boundary is allowed
        self.assertEqual(self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", p.name])[0], 0)

    def test_from_inbox_validation_failures_delete_file(self):
        for argv_mid, data in ((["jvm", SLUG, "Nope"], b"ok"), (["other", SLUG, "Goal"], b"ok"),
                               (["jvm", "../x", "Goal"], b"ok"), (["jvm", SLUG, "Goal"], b"\xff\xfe\xfa")):
            with self.subTest(args=argv_mid, data=data):
                p = self._drop(data)
                code, _, err = self._run(["set", *argv_mid, "--from-inbox", p.name])
                self.assertEqual(code, 2)
                self.assertNotIn("Traceback", err)
                self.assertFalse(p.exists())

    def test_from_inbox_directory_refused(self):
        self.inbox.mkdir(parents=True)
        d = self.inbox / (HEX + ".txt")
        d.mkdir()
        code, _, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", d.name])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    @unittest.skipUnless(os.name == "nt", "junctions are Windows-only")
    def test_from_inbox_junction_refused(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "payload").write_text("leak", encoding="utf-8")
        self.inbox.mkdir(parents=True)
        link = self.inbox / (HEX + ".txt")
        if not _make_junction(link, outside):
            self.skipTest("cannot create a junction here")
        self.addCleanup(lambda: os.path.isdir(link) and os.rmdir(link))
        code, _, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", link.name])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertTrue((outside / "payload").exists())  # target untouched

    def test_from_inbox_symlink_refused(self):
        outside = self.root / "secret.txt"
        outside.write_text("leak", encoding="utf-8")
        self.inbox.mkdir(parents=True)
        link = self.inbox / (HEX + ".txt")
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not permitted")
        code, _, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", link.name])
        self.assertEqual(code, 2)
        self.assertTrue(outside.exists())
        self.assertEqual(state_tool.get(self.dd, "jvm", SLUG), "")

    def test_stdin_mode_unchanged(self):
        code, out, err = self._run(["set", "jvm", SLUG, "Goal"], "from stdin")
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertIn("from stdin", state_tool.get(self.dd, "jvm", SLUG))
        self.assertEqual(self._run(["set", "jvm", SLUG, "Goal", "--from-inbox"])[0], 2)
        self.assertEqual(self._run(["set", "jvm", SLUG, "Goal", "--other", HEX + ".txt"])[0], 2)


# ---------------------------------------------------------------- 4. agent_log / retro_guard

@unittest.skipUnless(os.name == "nt", "fixtures use Windows paths")
class AgentLogContainmentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.projects = self.tmp / "projects"
        shutil.copytree(FIXTURES, self.projects)
        self.transcript = self.projects / f"{SESSION}.jsonl"
        self.sub = self.projects / SESSION / "subagents" / f"agent-{AGENT_ID}.jsonl"
        patcher = mock.patch.dict(os.environ, isolated_env(self.tmp, self.data))
        patcher.start()
        self.addCleanup(patcher.stop)

    def payload(self, **extra) -> bytes:
        body = {"session_id": SESSION, "transcript_path": str(self.transcript), "cwd": CWD,
                "hook_event_name": "SubagentStop", "agent_id": AGENT_ID,
                "agent_type": "local-ai-app-tech-lead"}
        body.update(extra)
        return json.dumps(body).encode("utf-8")

    def rows(self):
        wl = self.data / "worklog"
        return [json.loads(x) for f in (sorted(wl.glob("*.jsonl")) if wl.exists() else [])
                for x in f.read_text(encoding="utf-8").splitlines() if x]

    def test_baseline_row_written(self):
        self.assertEqual(agent_log.main(["subagent-stop"], self.payload()), 0)
        self.assertEqual(len(self.rows()), 1)

    def test_explicit_path_outside_session_folder_ignored(self):
        moved = self.tmp / "elsewhere" / f"agent-{AGENT_ID}.jsonl"
        moved.parent.mkdir()
        shutil.copy(self.sub, moved)
        self.sub.unlink()
        for value in (str(moved), str(self.sub.parent / ".." / ".." / ".." / "elsewhere" / moved.name)):
            with self.subTest(value=value):
                self.assertEqual(agent_log.main(["subagent-stop"], self.payload(agent_transcript_path=value)), 0)
        self.assertEqual(self.rows(), [])

    def test_explicit_path_inside_session_folder_used(self):
        other = self.sub.with_name("agent-other.jsonl")
        shutil.copy(self.sub, other)
        self.assertEqual(agent_log.main(["subagent-stop"], self.payload(agent_transcript_path=str(other))), 0)
        self.assertEqual(len(self.rows()), 1)

    def test_bad_session_values(self):
        for session in ("..", ".", "a/b", "a\\b", "a..b", "x" * 129, "ses sion", "é"):
            with self.subTest(session=session):
                self.assertEqual(agent_log.main(["subagent-stop"], self.payload(session_id=session)), 0)
        self.assertEqual(self.rows(), [])

    def test_stdin_cap_cli(self):
        env = {k: v for k, v in os.environ.items()}
        env.update(isolated_env(self.tmp, self.data))
        big = self.payload(pad="x" * (2 * 1024 * 1024))
        self.assertGreater(len(big), agent_log.MAX_STDIN)
        proc = subprocess.run([sys.executable, "-I", str(HOOKS / "agent_log.py"), "subagent-stop"],
                              input=big, capture_output=True, env=env, timeout=60)
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, b"", b""))
        self.assertEqual(self.rows(), [])
        self.assertEqual(agent_log.main(["subagent-stop"], big), 0)
        self.assertEqual(self.rows(), [])
        self.assertEqual(agent_log.main(["subagent-stop"], self.payload()), 0)  # normal still works
        self.assertEqual(len(self.rows()), 1)


class RetroGuardCapTests(unittest.TestCase):
    def test_oversize_stdin_denied(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = dict(os.environ, **isolated_env(Path(tmp.name), Path(tmp.name) / "data"))
        big = json.dumps({"hook_event_name": "PreToolUse", "pad": "x" * (retro_guard.MAX_STDIN + 10)}).encode()
        proc = subprocess.run([sys.executable, "-I", str(HOOKS / "retro_guard.py")],
                              input=big, capture_output=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, b"")
        self.assertLessEqual(retro_guard.MAX_STDIN, 2 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
