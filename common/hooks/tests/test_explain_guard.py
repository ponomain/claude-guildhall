"""Tests for explain_guard.py (PermissionRequest hook; fictitious data only).

Each test runs the real script under `python -I` with USERPROFILE, HOME and AGENT_STACK_DATA in a
fresh temp folder, so nothing reaches a real profile.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent
SCRIPT = HOOKS / "explain_guard.py"
GOOD = "lists files in the folder | needed to find the config file"
COMMAND = "Get-ChildItem -Force synthetic-secret-dir-0042"


def payload(**over):
    data = {
        "session_id": "00000000-0000-4000-8000-00000000abcd",
        "cwd": "C:/work/demo",
        "hook_event_name": "PermissionRequest",
        "tool_name": "Bash",
        "tool_input": {"command": COMMAND, "description": GOOD},
        "agent_id": "agent-demo-0001",
        "agent_type": "demo-agent",
    }
    data.update(over)
    return data


def main_payload(**over):
    data = payload(**over)
    del data["agent_id"], data["agent_type"]
    return data


class ExplainGuardCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="explain-guard-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.dd = self.base / "data"
        self.cwd = self.base / "cwd"
        self.cwd.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("AGENT_STACK_DATA", "AGENT_STACK_EXPLAIN", "CLAUDE_CONFIG_DIR")}
        self.env.update(USERPROFILE=str(self.home), HOME=str(self.home), AGENT_STACK_DATA=str(self.dd))
        # The override counts only when the fake home's data-dir.txt lists it.
        self.allow = self.home / ".claude" / "agent-stack" / "data-dir.txt"
        self.allow.parent.mkdir(parents=True)
        self.allow.write_text(f"# allowed data folder\n{self.dd}\n", encoding="utf-8")

    def run_hook(self, data, raw=None, **env):
        stdin = raw if raw is not None else json.dumps(data).encode("utf-8")
        res = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT)], input=stdin, capture_output=True,
                             env={**self.env, **env}, cwd=str(self.cwd), timeout=60)
        self.assertEqual(0, res.returncode, res.stderr)
        self.assertEqual(b"", res.stderr)
        return json.loads(res.stdout) if res.stdout.strip() else None

    def switch(self, *args, **env):
        res = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args], capture_output=True, text=True,
                             env={**self.env, **env}, cwd=str(self.cwd), timeout=60, stdin=subprocess.DEVNULL)
        return res.returncode, res.stdout, res.stderr

    def assert_denied(self, out):
        self.assertIsNotNone(out, "expected a deny decision")
        spec = out["hookSpecificOutput"]
        self.assertEqual("PermissionRequest", spec["hookEventName"])
        self.assertEqual("deny", spec["decision"]["behavior"])
        self.assertIn("|", spec["decision"]["message"])

    def all_state_bytes(self) -> bytes:
        if not self.dd.exists():
            return b""
        return b"".join(p.read_bytes() + p.name.encode() for p in self.dd.rglob("*") if p.is_file())


class ExplainGuardTests(ExplainGuardCase):
    def test_main_session_counts_refusals_in_a_row(self):
        bad = main_payload(tool_input={"command": COMMAND})
        self.assert_denied(self.run_hook(bad))
        self.assert_denied(self.run_hook(bad))
        third = self.run_hook(bad)
        self.assertNotIn("hookSpecificOutput", third)
        self.assertIn("the main session did not explain", third["systemMessage"])
        self.assert_denied(self.run_hook({**bad, "session_id": "00000000-0000-4000-8000-00000000ffff"}))
        self.assertIsNone(self.run_hook(main_payload()))
        self.assert_denied(self.run_hook(bad))
        self.assert_denied(self.run_hook(bad))
        self.assertNotIn("hookSpecificOutput", self.run_hook(bad))

    def test_good_description_silent(self):
        for tool in ("Bash", "PowerShell", "Monitor"):
            with self.subTest(tool=tool):
                self.assertIsNone(self.run_hook(payload(tool_name=tool)))
        cyrillic = "показывает файлы папки | нужно найти файл настроек"
        self.assertIsNone(self.run_hook(payload(tool_input={"command": COMMAND, "description": cyrillic})))
        several = "ls | lists files in the folder | needed to find the config"
        self.assertIsNone(self.run_hook(payload(tool_input={"command": COMMAND, "description": several})))

    def test_missing_description_denied(self):
        for desc in (None, "", "List files", "x" * 40):
            with self.subTest(desc=desc):
                tool_input = {"command": COMMAND} if desc is None else {"command": COMMAND, "description": desc}
                self.assert_denied(self.run_hook(payload(agent_id=f"agent-miss-{len(desc or '')}",
                                                         tool_input=tool_input)))

    def test_one_side_empty_denied(self):
        for i, desc in enumerate(("| needed to find the config file", "lists files in the folder |",
                                  "short | needed to find the config file", "lists files in the folder | why",
                                  "          |          ")):
            with self.subTest(desc=desc):
                self.assert_denied(self.run_hook(payload(agent_id=f"agent-side-{i}",
                                                         tool_input={"command": COMMAND, "description": desc})))

    def test_third_time_passes_with_message(self):
        bad = payload(tool_input={"command": COMMAND, "description": "run it"})
        self.assert_denied(self.run_hook(bad))
        self.assert_denied(self.run_hook(bad))
        self.assertIsNone(self.run_hook(payload()))  # an explained call does not reset a subagent's count
        third = self.run_hook(bad)
        self.assertIsNotNone(third)
        self.assertNotIn("hookSpecificOutput", third, "third request goes to the user undecided")
        self.assertIn("did not explain", third["systemMessage"])
        self.assertIn("demo-agent", third["systemMessage"])
        self.assertNotIn("hookSpecificOutput", self.run_hook(bad))
        other = self.run_hook(payload(agent_id="agent-demo-0002", tool_input=bad["tool_input"]))
        self.assert_denied(other)  # the counter is per agent

    def test_never_allows(self):
        cases = [payload(), payload(tool_input={"command": COMMAND}), payload(tool_name="Edit"),
                 payload(agent_id="../../evil"), payload(hook_event_name="PreToolUse"), payload(tool_input="x"),
                 payload(agent_id=12), payload(tool_input={"command": COMMAND, "description": ["a | b"]})]
        for _ in range(3):
            for data in cases:
                with self.subTest(data=data):
                    out = self.run_hook(data)
                    self.assertNotIn("allow", json.dumps(out).lower())

    def test_bad_input_silent_exit_0(self):
        for raw in (b"", b"not json", b"[1, 2]", b"\xff\xfe\x00", b"{" * 5000, b"9" * 2_000_000):
            with self.subTest(raw=raw[:20]):
                self.assertIsNone(self.run_hook(None, raw=raw))
        for data in (payload(agent_id="../../evil"), payload(agent_id="a" * 200), payload(agent_id=""),
                     payload(agent_id=12), payload(tool_input="x"), payload(hook_event_name="PreToolUse"),
                     main_payload(session_id="../../evil", tool_input={}), main_payload(session_id=None, tool_input={}),
                     payload(tool_name="Edit", tool_input={"file_path": "x"})):
            with self.subTest(data=data):
                self.assertIsNone(self.run_hook(data))
        self.assertFalse((self.base / "evil").exists())
        self.assertEqual(b"", self.all_state_bytes())

    def test_bom_input_accepted(self):
        raw = b"\xef\xbb\xbf" + json.dumps(payload(tool_input={"command": COMMAND})).encode("utf-8")
        self.assert_denied(self.run_hook(None, raw=raw))

    def test_modes(self):
        """The variable wins over the stored mode; an unknown value of either is ignored."""
        cases = [(None, "", "on"), ("on", "", "on"), ("subagents", "", "subagents"), ("off", "", "off"),
                 ("off", "on", "off"), ("on", " Off ", "off"), ("on", "subagents", "subagents"),
                 ("off", "subagents", "subagents"), ("on", "bogus", "on")]
        for n, (stored, env, mode) in enumerate(cases):
            with self.subTest(stored=stored, env=env):
                if stored:
                    self.assertEqual(0, self.switch(stored)[0])
                code, out, err = self.switch("status", AGENT_STACK_EXPLAIN=env)
                self.assertEqual((0, "", 1), (code, err, out.count("\n")))
                self.assertIn(f"command explanations: {mode} (", out)
                self.assertEqual(env.strip().lower() in ("off", "subagents"), "AGENT_STACK_EXPLAIN" in out)
                tool_input = {"command": COMMAND}
                sub = self.run_hook(payload(agent_id=f"agent-{n}", tool_input=tool_input), AGENT_STACK_EXPLAIN=env)
                main = self.run_hook(main_payload(session_id=f"session-{n}", tool_input=tool_input),
                                     AGENT_STACK_EXPLAIN=env)
                self.assertEqual((mode != "off", mode == "on"), (sub is not None, main is not None))

    def test_switch_reports_bad_arguments_and_failed_writes(self):
        mode_file = self.allow.parent / "explain-mode.txt"
        for args in (("OFF",), ("",), ("off", "now")):
            with self.subTest(args=args):
                code, out, err = self.switch(*args)
                self.assertEqual((2, ""), (code, out))
                self.assertIn("usage", err)
        self.assertFalse(mode_file.exists())
        mode_file.mkdir()
        code, out, err = self.switch("off")
        self.assertEqual((2, ""), (code, out))
        self.assertIn("could not save", err)
        self.assertEqual(["data-dir.txt", "explain-mode.txt"], sorted(p.name for p in mode_file.parent.iterdir()))
        self.assert_denied(self.run_hook(payload(tool_input={"command": COMMAND})))  # unreadable counts as on

    def test_no_command_text_stored(self):
        desc = "synthetic-desc-marker"
        bad = payload(tool_input={"command": COMMAND, "description": desc})
        for _ in range(3):
            self.run_hook(bad)
        stored = self.all_state_bytes()
        self.assertTrue(stored, "the deny counter was written")
        for secret in (COMMAND, "synthetic-secret-dir-0042", desc, "demo-agent"):
            self.assertNotIn(secret.encode("utf-8"), stored)
        files = [p for p in self.dd.rglob("*") if p.is_file()]
        self.assertEqual(1, len(files))
        self.assertTrue(files[0].is_relative_to(self.dd / "state"))

    def test_counter_write_failure_does_not_deny(self):
        self.dd.mkdir()
        (self.dd / "state").write_text("not a folder", encoding="utf-8")
        self.assertIsNone(self.run_hook(payload(tool_input={"command": COMMAND})))

    def test_data_dir_inside_cwd_ignored(self):
        bad = payload(tool_input={"command": COMMAND})
        self.assert_denied(self.run_hook(bad, AGENT_STACK_DATA=str(self.cwd / "inside")))
        self.assertFalse((self.cwd / "inside").exists())
        self.assertTrue((self.home / ".claude" / "agent-stack" / "state").is_dir())

    def test_data_dir_not_listed_ignored(self):
        """A project's settings `env` can set AGENT_STACK_DATA; without the user's data-dir.txt it is ignored."""
        contents = (None, "", "# only a comment\n", f"{self.base / 'other'}\n", f"{self.dd}-x\n", "data\n")
        for n, content in enumerate(contents):
            with self.subTest(content=content):
                if content is None:
                    self.allow.unlink(missing_ok=True)
                else:
                    self.allow.write_text(content, encoding="utf-8")
                bad = payload(tool_input={"command": COMMAND}, agent_id=f"agent-unlisted-{n}")
                self.assert_denied(self.run_hook(bad))
                self.assertFalse(self.dd.exists(), "an unlisted override is never written")
        self.assertTrue((self.home / ".claude" / "agent-stack" / "state" / "explain").is_dir())

    def test_data_dir_listed_case_and_slash_insensitive(self):
        self.allow.write_text("﻿" + str(self.dd).upper().replace("\\", "/") + "/\n", encoding="utf-8")
        self.assert_denied(self.run_hook(payload(tool_input={"command": COMMAND})))
        self.assertTrue((self.dd / "state" / "explain").is_dir())

    def test_data_dir_matches_shared_module(self):
        """explain_guard copies agent_stack_common.data_dir (standalone install); keep them equal."""
        if str(HOOKS) not in sys.path:
            sys.path.insert(0, str(HOOKS))
        import agent_stack_common
        import explain_guard
        from unittest import mock
        unlisted = str(self.base / "unlisted")
        for value in (None, str(self.dd), "relative/dir", str(self.cwd / "inside"), unlisted):
            env = {k: v for k, v in self.env.items() if k != "AGENT_STACK_DATA"}
            if value is not None:
                env["AGENT_STACK_DATA"] = value
            with self.subTest(value=value), mock.patch.dict(os.environ, env, clear=True):
                old = os.getcwd()
                os.chdir(self.cwd)
                try:
                    self.assertEqual(agent_stack_common.data_dir(), explain_guard.data_dir())
                    expected = self.dd if value == str(self.dd) else self.home / ".claude" / "agent-stack"
                    self.assertEqual(expected, agent_stack_common.data_dir())
                finally:
                    os.chdir(old)

    def test_explained_matches_reference_rule(self):
        """The linear check gives the same answer as trying every `|` split."""
        if str(HOOKS) not in sys.path:
            sys.path.insert(0, str(HOOKS))
        import itertools
        import explain_guard

        def reference(desc):
            parts = desc.split("|")
            return any(len("|".join(parts[:i]).strip()) >= 10 and len("|".join(parts[i:]).strip()) >= 10
                       for i in range(1, len(parts)))

        alphabet = ("a", " ", "|", "\t")
        for n in range(0, 24):
            for combo in itertools.islice(itertools.product(alphabet, repeat=min(n, 7)), 0, 4000):
                for desc in ("".join(combo) + "a" * (n - 7) if n > 7 else "".join(combo),
                             "a" * (n - 7) + "".join(combo) if n > 7 else "".join(combo)[::-1]):
                    self.assertEqual(reference(desc), explain_guard.explained(desc), desc)
        for desc in (GOOD, "ls | lists files in the folder | needed to find the config",
                     "          |          ", "aaaaaaaaa |aaaaaaaaaa", "aaaaaaaaaa|aaaaaaaaaa", "|" * 30,
                     "a" * 10 + " " * 5 + "|" + " " * 5 + "a" * 10):
            self.assertEqual(reference(desc), explain_guard.explained(desc), desc)

    def test_many_pipes_answer_fast(self):
        """A description of ~1 MB of `|` must not run into the 10 s hook timeout."""
        import time
        desc = "|" * 999_000
        started = time.monotonic()
        out = self.run_hook(payload(tool_input={"command": COMMAND, "description": desc}))
        self.assertLess(time.monotonic() - started, 8)
        self.assertIsNone(out, "every split has at least 10 characters on each side: explained")


if __name__ == "__main__":
    unittest.main()
