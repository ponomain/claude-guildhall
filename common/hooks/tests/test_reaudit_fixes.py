"""Tests for the re-audit findings (trim cost, section forgery, hardlinked inbox, guard.log reparse,
redaction gaps). Fictitious data only; temp dirs only.

Run: <PY> -I -m unittest discover -s <REPO>\\common\\hooks\\tests -t <REPO>\\common\\hooks\\tests
"""
import contextlib
import io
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
import retro_guard as rg  # noqa: E402
import state_tool  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402

SLUG = "demo-app-1a2b3c"
HEX = "0123456789abcdef"
AT = "@"  # assembled at runtime so the repo's e-mail scanner does not flag the fixtures


def _make_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                          capture_output=True, timeout=30)
    return proc.returncode == 0 and link.exists()


# ---------------------------------------------------------------- 1. linear trim before redaction

class TrimCostTests(unittest.TestCase):
    LIMIT = agent_log.PROMPT_MAX

    def _run(self, text):
        start = time.perf_counter()
        out, truncated = agent_log._redact_capped(text, self.LIMIT)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 1.0, f"{len(text)} chars took {elapsed:.2f} s")
        self.assertTrue(truncated)
        self.assertLessEqual(len(out), self.LIMIT)
        return out

    def test_no_spaces_200k_and_1m(self):
        for size in (200_000, 1_000_000):
            with self.subTest(size=size):
                out = self._run("hf_" + "Q" * size)
                self.assertNotIn("Q", out)  # the single run is cut by the window: dropped whole

    def test_with_spaces_200k_and_1m(self):
        for size in (200_000, 1_000_000):
            with self.subTest(size=size):
                out = self._run(("word " * (size // 5 + 1))[:size])
                self.assertEqual(len(out), self.LIMIT)
                self.assertTrue(set(out) <= set("word "))

    def test_secret_split_at_cut_point_not_leaked(self):
        window = self.LIMIT * agent_log.REDACT_WINDOW
        # long secrets that redaction shrinks, so the cut point lands inside the capped output
        head = ("sk-" + "A" * 997 + " ") * 79
        pad = "b " * ((window - 10 - len(head)) // 2)
        head += pad + "b" * (window - 10 - len(head) - len(pad)) + " "
        head = head[: window - 10]
        secret = "hf_" + "Q" * 30
        for tail in (" more text " * 20_000, "Z" * 1_000_000):
            with self.subTest(tail=tail[:5]):
                text = head + secret + tail
                self.assertEqual(text[window - 10: window], secret[:10])
                out = self._run(text)
                self.assertNotIn("hf_", out)
                self.assertNotIn("QQ", out)
                self.assertNotIn("A" * 20, out)
                self.assertIn(common.REDACTED, out)


# ---------------------------------------------------------------- 2. section forgery via splitlines

class SectionForgeryTests(unittest.TestCase):
    SEPARATORS = ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dd = Path(tmp.name) / "data"
        self.dd.mkdir()

    def _goal(self):
        text = state_tool.get(self.dd, "jvm", SLUG)
        return text.split("## Goal\n", 1)[1].split("\n## Done", 1)[0].strip("\n")

    def test_unicode_line_separators_cannot_forge_a_section(self):
        for sep in self.SEPARATORS:
            with self.subTest(sep=repr(sep)):
                state_tool.set_section(self.dd, "jvm", SLUG, "Goal", "real goal")
                state_tool.set_section(self.dd, "jvm", SLUG, "Done", f"x{sep}## Goal{sep}FORGED")
                state_tool.set_section(self.dd, "jvm", SLUG, "Next", "n")  # re-parses the file
                self.assertEqual(self._goal(), "real goal")
                text = state_tool.get(self.dd, "jvm", SLUG)
                self.assertEqual(re.findall(r"^## (.+)$", text, re.M), list(state_tool.SECTIONS))
                self.assertNotIn(sep, text)
                self.assertIn("FORGED", text)  # kept as data in Done

    def test_already_stored_separator_not_split_on_parse(self):
        bodies = state_tool._parse("# State\n## Goal\nreal\n## Done\nx\u2028## Goal\u2028FORGED\n")
        self.assertEqual(bodies["Goal"], "real")

    def test_multiline_roundtrip_unchanged(self):
        body = "line one\nline two\n\n- item\nвторая строка"
        state_tool.set_section(self.dd, "jvm", SLUG, "Goal", body.replace("\n", "\r\n"))
        state_tool.set_section(self.dd, "jvm", SLUG, "Next", "n")
        self.assertEqual(self._goal(), body)
        state_tool.set_section(self.dd, "jvm", SLUG, "Done", "d")
        self.assertEqual(self._goal(), body)


# ---------------------------------------------------------------- 3. hardlinked inbox entry

class HardlinkInboxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dd = self.root / "data"
        self.inbox = self.dd / "state" / "inbox"
        self.inbox.mkdir(parents=True)

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, isolated_env(self.root, self.dd)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = state_tool.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_hardlink_refused_and_deleted_target_kept(self):
        outside = self.root / "private.txt"
        outside.write_text("private content", encoding="utf-8")
        link = self.inbox / (HEX + ".txt")
        try:
            os.link(outside, link)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("hard links not permitted here")
        code, out, err = self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", link.name])
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn("Traceback", err)
        self.assertFalse(link.exists())  # entry deleted as for other rejections
        self.assertEqual(outside.read_text(encoding="utf-8"), "private content")
        self.assertEqual(state_tool.get(self.dd, "jvm", SLUG), "")

    def test_plain_file_still_accepted(self):
        p = self.inbox / (HEX + ".txt")
        p.write_bytes(b"plain")
        self.assertEqual(self._run(["set", "jvm", SLUG, "Goal", "--from-inbox", p.name])[0], 0)
        self.assertIn("plain", state_tool.get(self.dd, "jvm", SLUG))


# ---------------------------------------------------------------- 4. guard.log reparse point

@unittest.skipUnless(os.name == "nt", "junctions are Windows-only")
class GuardLogReparseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.dd = self.base / "data"
        (self.dd / "retro").mkdir(parents=True)
        (self.dd / "reports").mkdir()
        self.digest = self.dd / "retro" / "digest.md"
        self.digest.write_text("# digest\n", encoding="utf-8")
        self.outside = self.base / "outside"
        self.outside.mkdir()
        self.roots = rg.Roots(self.dd)

    def _junction(self, link: Path) -> None:
        if not _make_junction(link, self.outside):
            self.skipTest("cannot create a junction here")
        self.addCleanup(lambda: os.path.isdir(link) and os.rmdir(link))

    def _guard(self, log: Path, tool: str, path=None):
        ti = {"file_path": str(path)} if path is not None else {"command": "dir"}
        payload = {"hook_event_name": "PreToolUse", "agent_type": "retro-analyst", "tool_name": tool,
                   "tool_input": ti, "cwd": str(self.base)}
        err = io.BytesIO()

        class _Err:
            buffer = err

        with mock.patch.object(sys, "stderr", _Err()):
            rc = rg.guard_main(json.dumps(payload).encode("utf-8"), self.roots, log)
        return rc, err.getvalue()

    def test_log_folder_junction_skips_write_decision_unchanged(self):
        link = self.base / "logdir"
        self._junction(link)
        log = link / "guard.log"
        self.assertEqual(self._guard(log, "Read", self.digest), (0, b""))
        self.assertEqual(self._guard(log, "Bash"), (2, b"denied: bad_tool\n"))
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_log_file_junction_skips_write_decision_unchanged(self):
        log = self.dd / "retro" / "guard.log"
        self._junction(log)
        self.assertEqual(self._guard(log, "Read", self.digest), (0, b""))
        self.assertEqual(self._guard(log, "Bash"), (2, b"denied: bad_tool\n"))
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_plain_log_still_written(self):
        log = self.dd / "retro" / "guard.log"
        self.assertEqual(self._guard(log, "Read", self.digest), (0, b""))
        self.assertEqual(len(log.read_text(encoding="utf-8").splitlines()), 1)


# ---------------------------------------------------------------- 5. redaction gaps

class RedactGapTests(unittest.TestCase):
    def test_quoted_authorization_headers(self):
        tok = "abcDEF123456" + "x" * 10
        for text in (f'{{"Authorization": "Bearer {tok}"}}', f"{{'Authorization': 'Basic {tok}='}}",
                     f'"authorization":"{tok}"'):
            with self.subTest(text=text):
                out = common.redact(text)
                self.assertNotIn(tok, out)
                self.assertIn("uthorization", out)
                self.assertIn(common.REDACTED, out)
        self.assertEqual(common.redact(f'{{"Authorization": "Bearer {tok}"}}'),
                         f'{{"Authorization": "Bearer {common.REDACTED}"}}')

    def test_cookie_headers_masked_to_end_of_line(self):
        for text, keep in (("Cookie: session=fakeS3ss; theme=dark\nnext line", "Cookie: "),
                           ("set-cookie: sid=fakeSid; HttpOnly; Path=/\nnext line", "set-cookie: "),
                           ('"Cookie": "a=fakeA; b=fakeB"\nnext line', '"Cookie": ')):
            with self.subTest(text=text):
                out = common.redact(text)
                self.assertEqual(out, keep + common.REDACTED + "\nnext line")

    def test_gitlab_slack_webhook_token_userinfo(self):
        glpat = "glpat-" + "A1b2C3d4E5f6G7h8I9j0_-"
        hook = "https://hooks.slack.com/services/TFAKE0000/BFAKE0000/fakefakefakefake"
        for text, secret, keep in (
            (f"use {glpat} now", glpat, "use "),
            (f"post to {hook} now", "TFAKE0000", "hooks.slack.com"),
            (f"clone https://fAkEt0kEnVaLuE123{AT}git.example.com/r.git", "fAkEt0kEnVaLuE123",
             AT + "git.example.com/r.git"),
        ):
            with self.subTest(secret=secret[:6]):
                out = common.redact(text)
                self.assertNotIn(secret, out)
                self.assertIn(keep, out)
                self.assertIn(common.REDACTED, out)
                self.assertTrue(out.endswith(" now") or out.endswith("r.git"))
        self.assertNotIn("fakefakefake", common.redact(hook))

    def test_prose_not_mangled(self):
        for text in ("I like a cookie with tea", "see https://example.com/a@b", "glpat- is a prefix",
                     "hooks.slack.com is a host"):
            with self.subTest(text=text):
                self.assertEqual(common.redact(text), text)

    def test_new_rules_linear(self):
        size = 200_000
        units = ("Cookie: ", "Set-Cookie:", "cookie", "glpat-", "a://a@", "a://", "@",
                 "https://hooks.slack.com/services/", '"Authorization": "', "'authorization'",
                 '"Authorization"', "Authorization")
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


if __name__ == "__main__":
    unittest.main()
