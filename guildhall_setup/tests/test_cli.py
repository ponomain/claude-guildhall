"""End-to-end tests for install.py on a fake home and a repository copy.

Every test runs inside FakeHome and checks that `.claude` resolves inside it before install.main
runs. `claude --version` is never called.
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import install  # noqa: E402
from guildhall_setup import settings as st  # noqa: E402
from guildhall_setup.tests._fake_home import FakeHomeTestCase, tree  # noqa: E402

ALL = "jvm,local-ai,llm-app,web,logging,guard,tokens"
FOREIGN = {
    "model": "opus",
    "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "other-tool --log", "timeout": 5}]}]},
}


class Answers:
    """input() replacement: returns the given answers in order, then raises EOFError."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def __call__(self, prompt=""):
        self.asked.append(prompt)
        if not self.answers:
            raise EOFError
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


class CliTestCase(FakeHomeTestCase):
    def setUp(self):
        super().setUp()
        for name, value in (("REPO", self.repo), ("claude_version", lambda: (2, 1, 300))):
            patcher = mock.patch.object(install, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.lines = []
        self.settings_path = self.claude / "settings.json"

    def run_main(self, *argv, answers=None):
        self.fake.assert_inside(install.claude_home())
        return install.main(list(argv), input_fn=answers or Answers(), out=self.lines.append)

    def output(self) -> str:
        return "\n".join(str(x) for x in self.lines)

    def write_settings(self, data):
        self.settings_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def files_tree(self):
        """Tree of .claude without the timestamped settings backups."""
        return {k: v for k, v in tree(self.claude).items() if not k.startswith("settings.json.")}


class InstallTests(CliTestCase):
    def test_dry_run_changes_nothing(self):
        self.write_settings(FOREIGN)
        before = tree(self.claude)
        self.assertEqual(0, self.run_main("--dry-run", "--parts", ALL))
        self.assertEqual(before, tree(self.claude))
        self.assertIn("Dry run", self.output())
        self.assertIn("agent_log.py", self.output(), "the plan lists the hooks to add")

    def test_no_answer_or_eof_cancels_with_3(self):
        self.write_settings(FOREIGN)
        before = tree(self.claude)
        cases = (Answers(), Answers(KeyboardInterrupt()), Answers("n", "n", "n", "n", "y", "y", "n"),
                 Answers("n", "n", "n", "n", "y", "y", "n", "n", "", ""),
                 Answers("n", "n", "n", "n", "y", "y", "n", "n", "y", "y"))
        for answers in cases:
            with self.subTest(answers=answers.answers[:]):
                self.assertEqual(3, self.run_main(answers=answers))
                self.assertEqual(before, tree(self.claude))

    def test_interactive_install_with_yes(self):
        answers = Answers("n", "n", "", "", "", "", "", "y", "D:/work/client-a", "", "", "", "yes")
        self.assertEqual(0, self.run_main(answers=answers), self.output())
        excludes = (self.claude / "agent-stack" / "ai-log-exclude.txt").read_text(encoding="utf-8")
        self.assertIn("client-a", excludes)
        self.assertTrue((self.claude / "commands" / "guildhall.md").is_file())
        self.assertFalse((self.claude / "commands" / "token-review.md").exists(), "tokens defaults to no")
        self.assertFalse((self.claude / "skills").exists(), "llm-app and web default to no")

    def test_stack_questions_name_memorize(self):
        answers = Answers("y")
        self.assertEqual(3, self.run_main(answers=answers))
        self.assertIn("/memorize", answers.asked[0], "the jvm question")
        self.assertIn("/memorize", answers.asked[1], "the local-ai question")
        for name in ("jvm", "local-ai"):
            with self.subTest(part=name):
                self.assertIn("/memorize", install.DESCRIPTIONS[name])
        for name in ("llm-app", "web", "logging", "guard", "tokens"):
            with self.subTest(part=name):
                self.assertNotIn("/memorize", install.DESCRIPTIONS[name])

    def test_memorize_clear_points_at_the_installed_memorize(self):
        self.assertEqual(0, self.run_main("--yes", "--parts", "jvm"), self.output())
        commands = self.claude / "commands"
        text = (commands / "memorize-clear.md").read_text(encoding="utf-8")
        self.assertNotIn("<COMMANDS_DIR>", text)
        self.assertIn(f"`{commands.as_posix()}/memorize.md`", text)
        self.assertTrue((commands / "memorize.md").is_file())

    def test_yes_with_logging_requires_exclude_choice(self):
        before = tree(self.claude)
        self.assertEqual(2, self.run_main("--yes", "--parts", "logging"))
        self.assertEqual(2, self.run_main("--yes", "--parts", "tokens"), "tokens pulls in logging")
        self.assertEqual(2, self.run_main("--yes", "--parts", "guard", "--exclude", "D:/x", "--no-exclude"))
        self.assertEqual(2, self.run_main("--yes", "--parts", "logging", "--exclude", "relative/path"))
        self.assertEqual(2, self.run_main("--parts", "nope"))
        self.assertEqual(before, tree(self.claude))

    def test_exclusions_written_before_hooks(self):
        events = []
        real_cli, real_write = install.run_cli, st.write_atomic

        def cli(hooks_dir, *args):
            events.append(("cli",) + args)
            return real_cli(hooks_dir, *args)

        def write(path, data):
            has_ours = "agent_log.py" in json.dumps(data)
            events.append(("settings", has_ours))
            return real_write(path, data)

        with mock.patch.object(install, "run_cli", cli), mock.patch.object(st, "write_atomic", write):
            code = self.run_main("--yes", "--parts", "logging,guard", "--exclude", "D:/work/client-a",
                                 "--exclude", "E:/nda/project b")
        self.assertEqual(0, code, self.output())
        first_hooks = events.index(("settings", True))
        cli_calls = [i for i, e in enumerate(events) if e[0] == "cli" and e[1] in ("exclude", "setup")]
        self.assertTrue(cli_calls)
        self.assertLess(max(cli_calls), first_hooks, events)
        self.assertIn(("cli", "exclude", "add", "E:/nda/project b"), events)
        self.assertIn(("cli", "setup", "done"), events)

    def test_fresh_install_then_rerun_is_noop(self):
        self.write_settings(FOREIGN)
        self.assertEqual(0, self.run_main("--yes", "--parts", ALL, "--no-exclude"), self.output())
        data = st.load(self.settings_path)
        self.assertEqual(FOREIGN["hooks"]["UserPromptSubmit"][0], data["hooks"]["UserPromptSubmit"][0])
        self.assertEqual("opus", data["model"])
        self.assertEqual(1 + 10, sum(len(g["hooks"]) for groups in data["hooks"].values() for g in groups))
        manifest = json.loads((self.claude / "agent-stack" / "install-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(10, len(manifest["hooks"]))
        self.assertEqual(sorted(ALL.split(",")), sorted(manifest["parts"]))
        before = tree(self.claude)
        self.assertEqual(0, self.run_main("--yes", "--no-exclude"), self.output())
        self.assertEqual(before, tree(self.claude))
        self.assertIn("Nothing to change", self.output())

    def test_manual_install_without_manifest_not_duplicated(self):
        tokens = install.make_tokens(self.claude)
        example = json.loads((self.repo / "common" / "settings.example.json").read_text(encoding="utf-8"))
        manual = st.hooks_from_example(example, {"logging"}, dict(tokens, **{"<PY>": "D:/py/python.exe"}))
        self.write_settings(st.merge(FOREIGN, manual)[0])
        own = self.claude / "commands" / "privacy.md"
        own.parent.mkdir()
        own.write_text("an older manual copy\n", encoding="utf-8")
        self.assertEqual(0, self.run_main("--yes", "--parts", "logging", "--no-exclude"), self.output())
        data = st.load(self.settings_path)
        self.assertEqual(3, len(data["hooks"]["UserPromptSubmit"]) + len(data["hooks"]["SubagentStop"]))
        self.assertIn("privacy.md", self.output())
        self.assertEqual("an older manual copy\n", own.read_text(encoding="utf-8"))

    def test_bad_settings_aborts_without_copying(self):
        for raw in (b"{", b'{"hooks": []}', b'{"hooks": {"Stop": {}}}'):
            with self.subTest(raw=raw):
                self.settings_path.write_bytes(raw)
                before = tree(self.claude)
                self.assertEqual(1, self.run_main("--yes", "--parts", "guard"))
                self.assertEqual(before, tree(self.claude))

    def test_failure_after_files_rolls_back(self):
        self.write_settings(FOREIGN)
        before = self.files_tree()
        real_cli = install.run_cli

        def failing(hooks_dir, *args):
            if args[:2] == ("exclude", "add"):
                return 2, "", "refused: simulated"
            return real_cli(hooks_dir, *args)

        with mock.patch.object(install, "run_cli", failing):
            code = self.run_main("--yes", "--parts", "logging,guard,jvm", "--exclude", "D:/work/client-a")
        self.assertEqual(1, code)
        self.assertEqual(before, self.files_tree())
        self.assertIn("rolled back", self.output())

    def test_refusals(self):
        before = tree(self.claude)
        with mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(self.fake.root / "elsewhere")}):
            self.assertEqual(1, self.run_main("--yes", "--parts", "guard"))
        with mock.patch.object(install, "in_venv", lambda: True):
            self.assertEqual(1, self.run_main("--yes", "--parts", "guard"))
        with mock.patch.object(install.sys, "executable", "C:/it's/python.exe"):
            self.assertEqual(1, self.run_main("--yes", "--parts", "guard"))
        self.assertEqual(before, tree(self.claude))

    def allow_data_dir(self, path: str) -> None:
        allow = self.claude / "agent-stack" / "data-dir.txt"
        allow.parent.mkdir(parents=True, exist_ok=True)
        allow.write_text(path + "\n", encoding="utf-8")

    def test_unlisted_data_dir_override_does_not_refuse_logging(self):
        """The hooks ignore an override missing from data-dir.txt, so the installer goes ahead."""
        other = (self.fake.root / "otherdata").as_posix()
        self.write_settings({"env": {"AGENT_STACK_DATA": other}})
        self.assertEqual(0, self.run_main("--yes", "--parts", "logging", "--exclude", "D:/work/client-a"),
                         self.output())
        self.assertIn("client-a", (self.claude / "agent-stack" / "ai-log-exclude.txt").read_text(encoding="utf-8"))
        self.assertIn("ignored", self.output())
        self.assertFalse(Path(other).exists())
        with mock.patch.dict("os.environ", {"AGENT_STACK_DATA": "relative/dir"}):
            self.assertEqual(0, self.run_main("--yes", "--parts", "logging", "--exclude", "D:/work/client-b"),
                             self.output())

    def test_data_dir_override_refuses_logging(self):
        """Exclusions go to ~/.claude/agent-stack; with a listed AGENT_STACK_DATA the hooks read elsewhere."""
        other = (self.fake.root / "otherdata").as_posix()
        self.allow_data_dir(other.upper())
        self.write_settings({"env": {"AGENT_STACK_DATA": other}})
        before = tree(self.claude)
        self.assertEqual(1, self.run_main("--yes", "--parts", "logging", "--exclude", "D:/work/client-a"))
        self.assertEqual(1, self.run_main("--yes", "--parts", "logging", "--no-exclude"), "first logging install")
        self.assertEqual(0, self.run_main("--dry-run", "--parts", "logging", "--exclude", "D:/work/client-a"))
        self.assertIn("AGENT_STACK_DATA is set", self.output())
        self.assertEqual(before, tree(self.claude))
        self.write_settings({})
        before = tree(self.claude)
        with mock.patch.dict("os.environ", {"AGENT_STACK_DATA": other}):
            self.assertEqual(1, self.run_main("--yes", "--parts", "logging", "--no-exclude"))
            self.assertEqual(before, tree(self.claude))
            self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), "no logging: not affected")

    def guard_hooks(self) -> dict:
        data = st.load(self.settings_path)
        return {g.get("matcher"): h for g in data.get("hooks", {}).get("PreToolUse", []) for h in g["hooks"]
                if "github_guard.py" in json.dumps(h)}

    def test_guard_blocks_on_failure_with_new_claude_code(self):
        self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
        guards = self.guard_hooks()
        self.assertEqual({"Bash|PowerShell|Monitor": "block", "mcp__.*[Gg][Ii][Tt][Hh][Uu][Bb].*": "block",
                          "Edit|Write|NotebookEdit": None}, {m: h.get("onFailure") for m, h in guards.items()})
        self.assertNotIn("fails open", self.output())

    def test_guard_fails_open_with_old_or_unknown_claude_code(self):
        for version in ((2, 1, 294), None):
            with self.subTest(version=version), mock.patch.object(install, "claude_version", lambda v=version: v):
                self.write_settings({})
                self.lines.clear()
                self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
                self.assertTrue(all("onFailure" not in h for h in self.guard_hooks().values()))
                self.assertIn("fails open", self.output())
                self.assertIn("2.1.295", self.output())
                self.assertIn("run install.py again", self.output())
        self.lines.clear()
        with mock.patch.object(install, "claude_version", lambda: (2, 1, 294)):
            self.assertEqual(0, self.run_main("--yes", "--parts", "jvm"), self.output())
        self.assertNotIn("fails open", self.output(), "no guard: no warning")

    def test_rerun_after_update_turns_blocking_on(self):
        with mock.patch.object(install, "claude_version", lambda: (2, 1, 200)):
            self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
        self.assertTrue(all("onFailure" not in h for h in self.guard_hooks().values()))
        mcp = "mcp__.*[Gg][Ii][Tt][Hh][Uu][Bb].*"
        data = st.load(self.settings_path)
        for group in data["hooks"]["PreToolUse"]:
            if group.get("matcher") == mcp:
                group["hooks"][0]["onFailure"] = "allow"  # the user's own value
        self.write_settings(data)
        self.lines.clear()
        self.assertEqual(0, self.run_main("--dry-run", "--parts", "guard"))
        self.assertIn("onFailure", self.output())
        self.assertIn("allow", self.output(), "the plan says the user's value is kept")
        self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
        guards = self.guard_hooks()
        self.assertEqual("block", guards["Bash|PowerShell|Monitor"]["onFailure"])
        self.assertEqual("allow", guards[mcp]["onFailure"])
        self.assertNotIn("onFailure", guards["Edit|Write|NotebookEdit"])
        before = tree(self.claude)
        self.lines.clear()
        self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
        self.assertIn("Nothing to change", self.output())
        self.assertEqual(before, tree(self.claude))

    def test_guard_self_check_runs_exact_command_before_settings(self):
        events = []
        real_hook, real_write = install.run_hook, st.write_atomic

        def hook(command, args, payload, timeout, cwd):
            events.append(("hook", command, tuple(args), payload.get("hook_event_name"), payload.get("tool_name")))
            return real_hook(command, args, payload, timeout, cwd)

        def write(path, data):
            events.append(("settings",))
            return real_write(path, data)

        with mock.patch.object(install, "run_hook", hook), mock.patch.object(st, "write_atomic", write):
            self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
        hooks = [e for e in events if e[0] == "hook"]
        guard_script = (self.claude / "agent-stack" / "hooks" / "github_guard" / "github_guard.py").as_posix()
        self.assertEqual(1, len(hooks), "the three entries share one command: checked once")
        self.assertEqual((Path(sys.executable).as_posix(), ("-I", guard_script), "PreToolUse", "Bash"), hooks[0][1:])
        self.assertLess(events.index(hooks[0]), events.index(("settings",)))
        events.clear()
        with mock.patch.object(install, "run_hook", hook):
            self.assertEqual(0, self.run_main("--yes", "--parts", "jvm"), self.output())
        self.assertEqual([], [e for e in events if e[0] == "hook"], "no guard: no self-check")

    def test_broken_guard_connects_nothing_and_rolls_back(self):
        self.write_settings(FOREIGN)
        before = self.files_tree()
        results = ((1, "", "Traceback: boom"), (0, '{"hookSpecificOutput": {"permissionDecision": "ask"}}', ""),
                   (2, "", ""), (0, "", "warning on stderr"), subprocess.TimeoutExpired("py", 10), OSError("spawn"))
        for result in results:
            def broken(command, args, payload, timeout, cwd, result=result):
                if isinstance(result, BaseException):
                    raise result
                return result

            with self.subTest(result=result), mock.patch.object(install, "run_hook", broken):
                self.lines.clear()
                self.assertEqual(1, self.run_main("--yes", "--parts", "guard,jvm"))
                self.assertEqual(before, self.files_tree())
                self.assertIn("github_guard", self.output())
                self.assertIn("rolled back", self.output())

    def test_run_hook_reports_exit_code_and_output(self):
        script = self.fake.root / "probe.py"
        script.write_text("import sys, json\nd = json.load(sys.stdin)\nprint(d['tool_name'])\nsys.exit(3)\n",
                          encoding="utf-8")
        code, out, err = install.run_hook(sys.executable, ["-I", "-B", str(script)], {"tool_name": "Bash"}, 30,
                                          str(self.fake.root))
        self.assertEqual((3, "Bash", ""), (code, out.strip(), err))

    def test_claude_not_looked_up_in_current_folder(self):
        planted = self.fake.root / "cwd"
        planted.mkdir()
        (planted / "claude.cmd").write_text("@echo 9.9.9\r\n", encoding="utf-8")
        old = Path.cwd()
        os.chdir(planted)
        try:
            with mock.patch.dict("os.environ", {"PATH": "", "PATHEXT": ".CMD;.EXE"}):
                os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
                self.assertIsNone(install.find_on_path("claude"))
            with mock.patch.dict("os.environ", {"PATH": str(planted), "PATHEXT": ".CMD"}):
                self.assertEqual(str(planted / "claude.CMD").casefold(), install.find_on_path("claude").casefold())
        finally:
            os.chdir(old)

    def test_legacy_hooks_need_separate_confirmation(self):
        legacy = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "powershell -File C:/x/ai-log-response.ps1"}]}]}}
        self.write_settings(legacy)
        before = tree(self.claude)
        self.assertEqual(1, self.run_main("--yes", "--parts", "guard"))
        self.assertEqual(3, self.run_main("--parts", "guard", answers=Answers("n")))
        self.assertEqual(before, tree(self.claude))
        self.assertEqual(0, self.run_main("--parts", "guard", answers=Answers("y", "", "", "yes")), self.output())
        self.assertIn("ai-log-response.ps1", json.dumps(st.load(self.settings_path)), "never removed by the installer")
        exec_legacy = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "C:/x/pwsh.exe",
                                                      "args": ["-File", "C:/x/ai-log-prompt.ps1"]}]}]}}
        self.assertEqual(["ai-log-prompt.ps1"], install.legacy_hooks(exec_legacy), "exec form is seen too")

    def test_claude_code_without_hook_args_refuses_hooks(self):
        before = tree(self.claude)
        with mock.patch.object(install, "claude_version", lambda: (2, 1, 138)):
            for parts in ("guard", "logging", "tokens", "jvm,guard"):
                with self.subTest(parts=parts):
                    self.assertEqual(1, self.run_main("--yes", "--parts", parts, "--no-exclude"))
                    answers = Answers("yes", "y", "y", "yes")
                    self.assertEqual(1, self.run_main("--parts", parts, answers=answers), "interactive too")
                    self.assertEqual([], answers.asked, "refused before any question")
                    self.assertEqual(before, tree(self.claude))
            self.assertIn("2.1.139", self.output())
            self.lines.clear()
            self.assertEqual(0, self.run_main("--dry-run", "--parts", "guard"))
            self.assertIn("2.1.139", self.output())
            self.assertEqual(before, tree(self.claude))
            self.assertEqual(0, self.run_main("--yes", "--parts", "jvm"), "no hooks: allowed")
        with mock.patch.object(install, "claude_version", lambda: (2, 1, 139)):
            self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())

    def test_old_claude_code_warns_before_analysts(self):
        before = tree(self.claude)
        with mock.patch.object(install, "claude_version", lambda: (2, 1, 200)):
            self.assertEqual(1, self.run_main("--yes", "--parts", "logging", "--no-exclude"))
            self.assertEqual(0, self.run_main("--yes", "--parts", "guard,jvm"), "no analysts: no warning")
        with mock.patch.object(install, "claude_version", lambda: None):
            self.assertEqual(0, self.run_main("--dry-run", "--parts", "logging"))
            self.assertIn("could not determine", self.output())
        self.assertNotEqual(before, tree(self.claude))

    def test_no_logging_marks_setup_done_and_late_logging_resets(self):
        self.assertEqual(0, self.run_main("--yes", "--parts", "jvm"), self.output())
        flag = self.claude / "agent-stack" / "setup-done"
        self.assertTrue(flag.is_file())
        events = []
        real_cli = install.run_cli

        def cli(hooks_dir, *args):
            events.append(args)
            return real_cli(hooks_dir, *args)

        with mock.patch.object(install, "run_cli", cli):
            self.assertEqual(0, self.run_main("--yes", "--parts", "jvm,logging", "--no-exclude"), self.output())
        self.assertLess(events.index(("setup", "reset")), events.index(("setup", "done")))
        self.assertTrue(flag.is_file())

    def test_uninstall_end_to_end(self):
        self.write_settings(FOREIGN)
        original_settings = st.load(self.settings_path)
        own = self.claude / "agents" / "git-repo-maintainer.md"
        own.parent.mkdir(exist_ok=True)
        own.write_text("my own agent\n", encoding="utf-8")
        self.assertEqual(0, self.run_main("--yes", "--parts", ALL, "--no-exclude", "--on-conflict", "replace"),
                         self.output())
        self.assertNotEqual("my own agent\n", own.read_text(encoding="utf-8"))
        log = self.claude / "agent-stack" / "ai-log" / "demo-abc123" / "2026-01-01.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text("{}\n", encoding="utf-8")
        self.assertEqual(3, self.run_main("--uninstall", answers=Answers("no")))
        self.assertEqual(0, self.run_main("--uninstall", "--yes"), self.output())
        self.assertEqual(original_settings, st.load(self.settings_path))
        self.assertEqual("my own agent\n", own.read_text(encoding="utf-8"))
        self.assertTrue(log.is_file(), "logs are kept")
        self.assertFalse((self.claude / "agent-stack" / "install-manifest.json").exists())
        self.assertFalse((self.claude / "agent-stack" / "hooks").exists())
        left = sorted(p.relative_to(self.claude).as_posix() for p in self.claude.rglob("*") if p.is_file())
        left = [p for p in left if not p.startswith(("settings.json", "agent-stack/"))]
        self.assertEqual(["agents/git-repo-maintainer.md"], left)
        self.assertIn("ai-log", self.output())
        self.assertEqual(1, self.run_main("--uninstall", "--yes"), "nothing left to uninstall")


class SkillLimitsTests(CliTestCase):
    KEY = st.SKILL_SHELL_KEY
    RULES = ["Bash(npx skills*)", "Bash(npx -y skills*)", "PowerShell(npx skills*)", "PowerShell(npx -y skills*)"]

    def current(self):
        data = st.load(self.settings_path)
        return data.get(self.KEY), data.get("permissions", {}).get("ask")

    def test_added_values_only_and_removed_exactly(self):
        for before, want in [
            ({"model": "opus"}, (True, self.RULES)),
            ({"permissions": {"allow": ["Bash(ls *)"], "ask": ["Bash(rm *)", self.RULES[1]]}},
             (True, ["Bash(rm *)", self.RULES[1], self.RULES[0], *self.RULES[2:]])),
            ({self.KEY: True, "permissions": {"ask": self.RULES}}, (True, self.RULES)),
            ({self.KEY: False}, (False, self.RULES)),
        ]:
            for undo in (["--uninstall", "--yes"], ["--yes", "--parts", "guard", "--skill-limits", "no"],
                         ["--yes", "--parts", "jvm"]):
                with self.subTest(before=before, undo=undo):
                    self.write_settings(before)
                    self.lines.clear()
                    self.assertEqual(0, self.run_main("--yes", "--parts", "guard", "--skill-limits", "yes"), self.output())
                    self.assertEqual(want, self.current())
                    self.assertEqual(before.get(self.KEY) is False, "kept your own" in self.output())
                    self.assertEqual(0, self.run_main(*undo), self.output())
                    data = st.load(self.settings_path)
                    data.pop("hooks", None)
                    data.pop("env", None)  # the danger card's entry, see DangerBandTests
                    self.assertEqual(before, data)

    def test_answer_is_shown_confirmed_and_remembered(self):
        for answer, want in (("", (True, self.RULES)), ("n", (None, None))):
            with self.subTest(answer=answer):
                self.write_settings({})
                self.assertEqual(3, self.run_main("--parts", "guard", answers=Answers(answer, "", "no")))
                self.assertEqual((None, None), self.current(), "nothing without the final yes")
                self.assertEqual(want[0] is True, f"{self.KEY}: true" in self.output())
                self.assertEqual(0, self.run_main("--parts", "guard", answers=Answers(answer, "", "yes")), self.output())
                self.assertEqual(want, self.current())
                before = tree(self.claude)
                for argv, answers in ((["--yes"], None), (["--parts", "guard"], Answers("", ""))):
                    self.lines.clear()
                    self.assertEqual(0, self.run_main(*argv, answers=answers), self.output())
                    self.assertIn("Nothing to change", self.output())
                self.assertEqual(before, tree(self.claude))
                self.assertEqual(0, self.run_main("--uninstall", "--yes"))
                self.lines.clear()

    def test_install_from_before_the_question_gets_it(self):
        self.assertEqual(0, self.run_main("--yes", "--parts", "guard", "--skill-limits", "no"), self.output())
        path = self.claude / "agent-stack" / "install-manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        del manifest["skill_limits"], manifest["settings"]
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(0, self.run_main("--parts", "guard", answers=Answers("", "", "yes")), self.output())
        self.assertEqual((True, self.RULES), self.current())

    def test_malformed_permissions_stop_before_any_change(self):
        self.write_settings({"permissions": {"ask": "Bash"}})
        before = tree(self.claude)
        self.assertEqual(1, self.run_main("--yes", "--parts", "guard"))
        self.assertEqual(2, self.run_main("--yes", "--parts", "jvm", "--skill-limits", "yes"), "needs guard")
        self.assertEqual(before, tree(self.claude))


class DangerBandTests(CliTestCase):
    KEY = st.PLUGIN_DIRS_KEY
    OTHERS = os.pathsep.join(["D:/mods/one", "~/mods/two"])
    INSTALL = ("--yes", "--parts", "guard", "--no-exclude")

    def setUp(self):
        super().setUp()
        self.mod = self.claude / "agent-stack" / "hooks" / "mods" / "danger-band"
        self.ours = self.mod.as_posix()

    def value(self):
        return st.load(self.settings_path).get("env", {}).get(self.KEY)

    def test_install_adds_the_dir_and_keeps_others(self):
        self.write_settings({"env": {self.KEY: self.OTHERS}})
        self.assertEqual(0, self.run_main(*self.INSTALL), self.output())
        self.assertEqual(self.OTHERS + os.pathsep + self.ours, self.value())
        installed = {k for k, v in tree(self.mod).items() if v is not None}
        self.assertEqual({".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/register.tsx", "types/index.d.ts"},
                         installed)
        self.lines.clear()
        self.assertEqual(0, self.run_main(*self.INSTALL))
        self.assertIn("Nothing to change", self.output())

    def test_no_and_uninstall_remove_only_ours(self):
        for before in ({"env": {self.KEY: self.OTHERS, "OTHER": "1"}}, {"env": {"OTHER": "1"}}, {}):
            for undo in ((*self.INSTALL, "--danger-band", "no"), ("--yes", "--parts", "jvm"), ("--uninstall", "--yes")):
                with self.subTest(before=before, undo=undo):
                    self.write_settings(before)
                    self.assertEqual(0, self.run_main(*self.INSTALL, "--danger-band", "yes"), self.output())
                    self.assertIn(self.ours, self.value())
                    self.assertEqual(0, self.run_main(*undo), self.output())
                    self.assertEqual(before.get("env"), st.load(self.settings_path).get("env"))
                    self.assertFalse(self.mod.exists())
        self.assertNotIn("did not add that entry", self.output())

    def test_users_own_entry_is_not_repeated_and_stays(self):
        for spelling in (str(self.mod), "~/.claude/agent-stack/hooks/mods/danger-band/", self.ours.upper()):
            for undo in ((*self.INSTALL, "--danger-band", "no"), ("--uninstall", "--yes")):
                with self.subTest(spelling=spelling, undo=undo):
                    self.write_settings({"env": {self.KEY: spelling}})
                    self.assertEqual(0, self.run_main(*self.INSTALL, "--danger-band", "yes"), self.output())
                    self.assertEqual(spelling, self.value())
                    self.lines.clear()
                    self.assertEqual(0, self.run_main(*undo), self.output())
                    self.assertEqual(spelling, self.value())
                    self.assertIn("did not add that entry", self.output())

    def test_refusals(self):
        for env in ([], {self.KEY: ["D:/mods/one"]}, {self.KEY: None}):
            with self.subTest(env=env):
                self.write_settings({"env": env})
                before = tree(self.claude)
                self.assertEqual(1, self.run_main(*self.INSTALL))
                self.assertEqual(before, tree(self.claude))
        self.write_settings({})
        before = tree(self.claude)
        self.assertEqual(2, self.run_main("--yes", "--parts", "jvm", "--danger-band", "yes"), "needs guard")
        self.assertEqual(before, tree(self.claude))

    def test_files_without_the_entry_when_it_cannot_be_added(self):
        self.write_settings({})
        with mock.patch.dict("os.environ", {self.KEY: "D:/mods/one"}):
            self.assertEqual(0, self.run_main(*self.INSTALL), self.output())
        self.assertIsNone(self.value())
        self.assertIn("is set in your environment", self.output())
        split = self.fake.home / f"a{os.pathsep}b" / ".claude"
        split.mkdir(parents=True)
        with mock.patch.object(install, "claude_home", lambda: split):
            self.assertEqual(0, self.run_main(*self.INSTALL), self.output())
        self.assertNotIn("env", st.load(split / "settings.json"))
        self.assertIn("its path contains", self.output())

    def test_folder_with_a_kept_foreign_file_is_not_connected(self):
        self.write_settings({})
        theirs = self.mod / "hooks" / "register.tsx"
        theirs.parent.mkdir(parents=True)
        theirs.write_text("theirs", encoding="utf-8")
        self.assertEqual(0, self.run_main("--parts", "guard", answers=Answers("", "", "n", "yes")), self.output())
        self.assertIsNone(self.value())
        self.assertEqual("theirs", theirs.read_text(encoding="utf-8"))
        self.assertIn("did not write (hooks/register.tsx)", self.output())
        self.assertNotIn(f"add to env.{self.KEY}", self.output())
        self.assertEqual(0, self.run_main("--parts", "guard", answers=Answers("", "", "y", "yes")), self.output())
        self.assertEqual(self.ours, self.value())

    def test_value_inherited_from_a_session_does_not_block_the_card(self):
        self.write_settings({})
        self.assertEqual(0, self.run_main(*self.INSTALL), self.output())
        with mock.patch.dict("os.environ", {self.KEY: self.ours}):
            for answer, want in (("no", None), ("yes", self.ours)):
                self.assertEqual(0, self.run_main(*self.INSTALL, "--danger-band", answer), self.output())
                self.assertEqual(want, self.value())

    def test_dry_run_changes_nothing(self):
        self.write_settings({"env": {self.KEY: self.OTHERS}})
        before = tree(self.claude)
        self.assertEqual(0, self.run_main("--dry-run", "--parts", "guard"))
        self.assertIn(f"add to env.{self.KEY}", self.output())
        self.assertEqual(before, tree(self.claude))

    def test_answer_is_remembered(self):
        self.assertEqual(0, self.run_main("--parts", "guard", answers=Answers("", "n", "yes")), self.output())
        self.assertIn("desktop app", self.output())
        self.assertIn("settings.json", self.output())
        self.assertEqual(0, self.run_main(*self.INSTALL), self.output())
        self.assertIsNone(self.value())
        self.assertFalse(self.mod.exists())


class CyrillicHomeTests(CliTestCase):
    home_name = "Тест User"

    def test_path_with_space_and_cyrillic_home(self):
        self.assertEqual(0, self.run_main("--yes", "--parts", "logging,guard", "--no-exclude"), self.output())
        data = st.load(self.settings_path)
        hook = data["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        self.assertEqual(Path(sys.executable).as_posix(), hook["command"], "exec form: python.exe only")
        self.assertEqual(["-I", (self.claude / "agent-stack" / "hooks" / "agent_log.py").as_posix(), "prompt"],
                         hook["args"])
        self.assertIn("Тест User", hook["args"][1])
        project = self.fake.root / "demo project"
        (project / ".git").mkdir(parents=True)
        payload = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(project),
                   "hook_event_name": "UserPromptSubmit", "prompt": "hello synthetic prompt"}
        result = subprocess.run([hook["command"], *hook["args"]], shell=False,
                                input=json.dumps(payload).encode("utf-8"), capture_output=True, cwd=project,
                                timeout=60)
        self.assertEqual(0, result.returncode, result.stderr)
        logs = list((self.claude / "agent-stack" / "ai-log").rglob("*.jsonl"))
        self.assertEqual(1, len(logs), result.stderr)
        self.assertIn("hello synthetic prompt", logs[0].read_text(encoding="utf-8"))
        guard = data["hooks"]["PreToolUse"][0]["hooks"][0]
        probe = {"session_id": payload["session_id"], "cwd": str(project), "hook_event_name": "PreToolUse",
                 "tool_name": "Bash", "tool_input": {"command": "git push"}}
        result = subprocess.run([guard["command"], *guard["args"]], shell=False,
                                input=json.dumps(probe).encode("utf-8"), capture_output=True, cwd=project, timeout=60)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("ask", json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"],
                         "the guard really ran")


class UpgradeFromShellFormTests(CliTestCase):
    """settings.json and manifest as the shell-form installer (or the old manual docs) left them."""

    home_name = "Тест User"

    def to_shell_form(self, data: dict) -> dict:
        for groups in data["hooks"].values():
            for group in groups:
                for hook in group["hooks"]:
                    if "args" in hook:
                        script, *rest = hook.pop("args")[1:]
                        hook["command"] = " ".join([f'"{hook["command"]}"', "-I", f'"{script}"', *rest])
        return data

    def old_install(self, parts: str) -> dict:
        """A fresh install rewritten into the shell-form state; returns the settings before the install."""
        self.write_settings(FOREIGN)
        original = st.load(self.settings_path)
        self.assertEqual(0, self.run_main("--yes", "--parts", parts, "--no-exclude"), self.output())
        self.write_settings(self.to_shell_form(st.load(self.settings_path)))
        path = self.claude / "agent-stack" / "install-manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        for record in manifest["hooks"]:
            script, *rest = record.pop("args")[1:]
            record["command"] = " ".join([f'"{record["command"]}"', "-I", f'"{script}"', *rest])
        path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        self.lines.clear()
        return original

    def our_hooks(self):
        data = st.load(self.settings_path)
        return [h for groups in data.get("hooks", {}).values() for g in groups for h in g["hooks"]
                if "agent-stack/hooks/" in json.dumps(h, ensure_ascii=False)]

    def test_rerun_replaces_shell_form(self):
        original = self.old_install(ALL)
        self.assertTrue(all("args" not in h for h in self.our_hooks()))
        self.assertEqual(0, self.run_main("--dry-run", "--parts", ALL), self.output())
        self.assertIn("exec form", self.output())
        self.assertEqual(0, self.run_main("--yes", "--no-exclude"), self.output())
        ours = self.our_hooks()
        self.assertEqual(10, len(ours), "replaced, not duplicated")
        self.assertTrue(all(h["command"] == Path(sys.executable).as_posix() and h["args"][0] == "-I" for h in ours))
        data = st.load(self.settings_path)
        self.assertEqual(FOREIGN["hooks"]["UserPromptSubmit"][0], data["hooks"]["UserPromptSubmit"][0])
        manifest = json.loads((self.claude / "agent-stack" / "install-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(10, len(manifest["hooks"]))
        self.assertTrue(all(isinstance(r["args"], list) for r in manifest["hooks"]))
        self.lines.clear()
        self.assertEqual(0, self.run_main("--yes", "--no-exclude"))
        self.assertIn("Nothing to change", self.output())
        self.assertEqual(0, self.run_main("--uninstall", "--yes"), self.output())
        self.assertEqual(original, st.load(self.settings_path))

    def test_uninstall_old_manifest_removes_both_forms(self):
        for form in ("shell", "exec"):
            with self.subTest(form=form):
                original = self.old_install("logging,guard")
                if form == "exec":  # the user followed the new manual docs, the manifest is still old
                    self.assertEqual(0, self.run_main("--yes", "--no-exclude"))
                    path = self.claude / "agent-stack" / "install-manifest.json"
                    manifest = json.loads(path.read_text(encoding="utf-8"))
                    for record in manifest["hooks"]:
                        script, *rest = record.pop("args")[1:]
                        record["command"] = " ".join([f'"{record["command"]}"', "-I", f'"{script}"', *rest])
                    path.write_text(json.dumps(manifest), encoding="utf-8")
                    self.assertTrue(all("args" in h for h in self.our_hooks()))
                self.assertEqual(0, self.run_main("--uninstall", "--yes"), self.output())
                self.assertEqual([], self.our_hooks())
                self.assertEqual(original, st.load(self.settings_path))

    def test_manual_shell_form_install_replaced(self):
        tokens = install.make_tokens(self.claude)
        example = json.loads((self.repo / "common" / "settings.example.json").read_text(encoding="utf-8"))
        manual = st.hooks_from_example(example, {"guard"}, dict(tokens, **{"<PY>": "D:/py/python.exe"}))
        self.write_settings(self.to_shell_form(st.merge(FOREIGN, manual)[0]))
        self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
        ours = self.our_hooks()
        self.assertEqual(5, len(ours))
        self.assertTrue(all(h["command"] == Path(sys.executable).as_posix() for h in ours))
        self.assertEqual(0, self.run_main("--uninstall", "--yes"), self.output())
        self.assertEqual(FOREIGN, st.load(self.settings_path))


class GuardOnlyInstallTests(CliTestCase):
    """An install with only `guard` gives a working explain_guard hook and /explain switch from the installed tree."""

    home_name = "Тест User"

    def run_hook(self, hook, payload, cwd):
        result = subprocess.run([hook["command"], *hook["args"]], shell=False,
                                input=json.dumps(payload).encode("utf-8"), capture_output=True, cwd=cwd, timeout=60)
        self.assertEqual((0, b""), (result.returncode, result.stderr))
        return json.loads(result.stdout) if result.stdout.strip() else None

    def test_explain_guard_runs_from_installed_tree(self):
        self.assertEqual(0, self.run_main("--yes", "--parts", "guard"), self.output())
        installed = self.claude / "agent-stack" / "hooks" / "explain_guard.py"
        self.assertTrue(installed.is_file())
        self.assertEqual((self.repo / "common" / "hooks" / "explain_guard.py").read_bytes(), installed.read_bytes())
        self.assertFalse((self.claude / "agent-stack" / "hooks" / "agent_stack_common.py").exists(),
                         "standalone: the guard part needs no shared module")
        groups = st.load(self.settings_path)["hooks"]["PermissionRequest"]
        self.assertEqual(1, len(groups))
        self.assertEqual("Bash|PowerShell|Monitor", groups[0]["matcher"])
        command = groups[0]["hooks"][0]
        self.assertEqual(["-I", installed.as_posix()], command["args"])
        project = self.fake.root / "demo project"
        project.mkdir()
        probe = {"session_id": "00000000-0000-4000-8000-000000000002", "cwd": str(project),
                 "hook_event_name": "PermissionRequest", "tool_name": "Bash",
                 "tool_input": {"command": "git status", "description": "status"},
                 "agent_id": "agent-demo-0001", "agent_type": "demo-agent"}
        out = self.run_hook(command, probe, project)
        self.assertEqual("deny", out["hookSpecificOutput"]["decision"]["behavior"])
        counters = list((self.claude / "agent-stack" / "state" / "explain").glob("*.count"))
        self.assertEqual(1, len(counters), "state is written inside the fake home")
        main_session = {k: v for k, v in probe.items() if k not in ("agent_id", "agent_type")}
        out = self.run_hook(command, main_session, project)
        self.assertEqual("deny", out["hookSpecificOutput"]["decision"]["behavior"])
        probe["tool_input"]["description"] = "shows the repository state | needed to check for changes"
        self.assertIsNone(self.run_hook(command, probe, project))
        text = (self.claude / "commands" / "explain.md").read_text(encoding="utf-8")
        self.assertIn(f"'{command['command']}' -I '{installed.as_posix()}'", text)
        subprocess.run([command["command"], *command["args"], "off"], check=True, capture_output=True, timeout=60)
        self.assertIsNone(self.run_hook(command, main_session, project))
        self.assertEqual(0, self.run_main("--uninstall", "--yes"), self.output())
        self.assertFalse(installed.exists())
        self.assertTrue((self.claude / "agent-stack" / "explain-mode.txt").is_file(), "kept like the other settings")


if __name__ == "__main__":
    unittest.main()
