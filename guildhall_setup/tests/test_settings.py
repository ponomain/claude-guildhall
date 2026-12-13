"""Tests for guildhall_setup.settings (pure JSON logic, temp folders only).

Run: <PY> -I -B -m unittest discover -s <REPO>\\guildhall_setup\\tests -t <REPO>
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from guildhall_setup import settings  # noqa: E402
from guildhall_setup.settings import HookEntry, SettingsError  # noqa: E402

PY = "C:/Program Files/Python312/python.exe"
HD = "C:/Users/demo user/.claude/agent-stack/hooks"
TOKENS = {"<PY>": PY, "<HOOKS_DIR>": HD, "<DELEGATION>": "C:/Users/demo user/.claude/agent-stack/DELEGATION.md"}
ALL_PARTS = {"jvm", "local-ai", "logging", "guard", "tokens"}


def example() -> dict:
    return json.loads((REPO / "common" / "settings.example.json").read_text(encoding="utf-8"))


def foreign_settings() -> dict:
    return {
        "model": "opus",
        "permissions": {"allow": ["Read"]},
        "hooks": {
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "other-tool --log", "timeout": 5}]}],
            "Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "notify.exe"}]}],
        },
    }


def shell_form(entries: list[HookEntry], py: str = PY) -> dict:
    """settings.json as the shell-form installer or the old manual docs wrote it: `"<PY>" -I "<script>" args`."""
    hooks: dict = {}
    for e in entries:
        script, *rest = e.args[1:]
        command = " ".join([f'"{py}"', "-I", f'"{script}"', *rest])
        hook = {"type": "command", "command": command, "timeout": e.timeout}
        group = {"hooks": [hook]} if e.matcher is None else {"matcher": e.matcher, "hooks": [hook]}
        hooks.setdefault(e.event, []).append(group)
    return {"hooks": hooks}


def our_hooks(data: dict) -> list[dict]:
    return [h for groups in data.get("hooks", {}).values() for g in groups for h in g.get("hooks", [])
            if "agent-stack/hooks/" in json.dumps(h)]


class HooksFromExampleTests(unittest.TestCase):
    def test_parts_map_to_scripts(self):
        entries = settings.hooks_from_example(example(), ALL_PARTS, TOKENS)
        by_part = {}
        for e in entries:
            by_part.setdefault(e.part, []).append(e)
        self.assertEqual({"logging", "guard", "tokens"}, set(by_part))
        self.assertEqual(2, len(by_part["logging"]))
        self.assertEqual(4, len(by_part["guard"]))
        explain = [e for e in by_part["guard"] if e.event == "PermissionRequest"]
        self.assertEqual(1, len(explain))
        self.assertEqual("Bash|PowerShell|Monitor", explain[0].matcher)
        self.assertEqual(PY, explain[0].command)
        self.assertEqual(("-I", f"{HD}/explain_guard.py"), explain[0].args)
        self.assertEqual({"PreCompact", "SessionEnd"}, {e.event for e in by_part["tokens"]})
        for e in entries:
            self.assertEqual(PY, e.command, "exec form: command is the python.exe path only")
            self.assertIsInstance(e.args, tuple)
            for word in (e.command, *e.args):
                self.assertNotIn("<PY>", word)
                self.assertNotIn("<HOOKS_DIR>", word)
                self.assertNotIn('"', word, "no quotes inside exec-form elements")
                self.assertNotIn("'", word)

    def test_hook_parts_match_script_parts(self):
        from guildhall_setup import parts
        self.assertEqual(parts.HOOK_PARTS, set(settings.SCRIPT_PARTS.values()))

    def test_example_is_exec_form_only(self):
        for groups in example()["hooks"].values():
            for group in groups:
                for hook in group["hooks"]:
                    self.assertEqual("<PY>", hook["command"])
                    self.assertEqual("-I", hook["args"][0])
                    self.assertTrue(hook["args"][1].startswith("<HOOKS_DIR>/"))

    def test_unselected_parts_left_out(self):
        entries = settings.hooks_from_example(example(), {"jvm"}, TOKENS)
        self.assertEqual([], entries)
        entries = settings.hooks_from_example(example(), {"guard"}, TOKENS)
        self.assertEqual({"guard"}, {e.part for e in entries})

    def test_unknown_script_raises(self):
        ex = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "<PY>", "args": ["-I", "<HOOKS_DIR>/x.py"]}]}]}}
        with self.assertRaises(SettingsError):
            settings.hooks_from_example(ex, ALL_PARTS, TOKENS)

    def test_shell_form_example_refused(self):
        for hook in ({"type": "command", "command": '"<PY>" -I "<HOOKS_DIR>/agent_log.py" prompt'},
                     {"type": "command", "command": "<PY>", "args": "-I <HOOKS_DIR>/agent_log.py"},
                     {"type": "command", "command": "<PY>", "args": ["-I", 3]}):
            ex = {"hooks": {"Stop": [{"hooks": [hook]}]}}
            with self.subTest(hook=hook), self.assertRaises(SettingsError):
                settings.hooks_from_example(ex, ALL_PARTS, TOKENS)

    def test_awkward_paths_substituted_as_plain_strings(self):
        for hd in ("C:/Users/demo's Тест/.claude/agent-stack/hooks", "D:/a b/c'd/Пример"):
            tokens = {"<PY>": "C:/Program Files/Py'thon Тест/python.exe", "<HOOKS_DIR>": hd}
            with self.subTest(hd=hd):
                entries = settings.hooks_from_example(example(), {"logging"}, tokens)
                prompt = [e for e in entries if e.event == "UserPromptSubmit"][0]
                self.assertEqual(tokens["<PY>"], prompt.command)
                self.assertEqual(("-I", f"{hd}/agent_log.py", "prompt"), prompt.args)

    def test_control_character_in_path_refused(self):
        with self.assertRaises(SettingsError):
            settings.hooks_from_example(example(), {"guard"}, {"<PY>": "C:/py\n/python.exe", "<HOOKS_DIR>": HD})


class HookEntryRecordTests(unittest.TestCase):
    def test_round_trip_exec_form(self):
        entry = settings.hooks_from_example(example(), {"logging"}, TOKENS)[0]
        record = json.loads(json.dumps(entry.to_dict()))
        self.assertIsInstance(record["args"], list)
        self.assertEqual(entry, HookEntry.from_dict(record))

    def test_old_record_is_shell_form(self):
        old = {"part": "guard", "event": "PreToolUse", "matcher": "Bash", "timeout": 10,
               "command": f'"{PY}" -I "{HD}/github_guard/github_guard.py"'}
        entry = HookEntry.from_dict(old)
        self.assertIsNone(entry.args)
        self.assertEqual([PY, "-I", f"{HD}/github_guard/github_guard.py"], entry.words())
        self.assertNotIn("args", entry.to_dict(), "an old record stays an old record")

    def test_bad_args_refused(self):
        for bad in ("-I x.py", [1], {"a": 1}):
            rec = {"part": "guard", "event": "Stop", "matcher": None, "command": PY, "timeout": 10, "args": bad}
            with self.subTest(bad=bad), self.assertRaises(SettingsError):
                HookEntry.from_dict(rec)


class SpawnTests(unittest.TestCase):
    """The rendered settings entry runs as an argument list (no shell) from an awkward folder."""

    def test_spawn_hook_from_path_with_apostrophe_space_cyrillic(self):
        with tempfile.TemporaryDirectory(prefix="guildhall-spawn-") as tmp:
            root = Path(tmp).resolve()
            hooks_dir = root / "demo's Тест dir" / ".claude" / "agent-stack" / "hooks"
            hooks_dir.mkdir(parents=True)
            shutil.copy2(REPO / "common" / "hooks" / "explain_guard.py", hooks_dir / "explain_guard.py")
            tokens = {"<PY>": Path(sys.executable).as_posix(), "<HOOKS_DIR>": hooks_dir.as_posix()}
            entries = settings.hooks_from_example(example(), {"guard"}, tokens)
            merged, _, _, _ = settings.merge({}, entries)
            hook = merged["hooks"]["PermissionRequest"][0]["hooks"][0]
            self.assertEqual(["-I", f"{hooks_dir.as_posix()}/explain_guard.py"], hook["args"])
            home = root / "home"
            env = {k: v for k, v in os.environ.items()
                   if k not in ("AGENT_STACK_DATA", "AGENT_STACK_EXPLAIN", "CLAUDE_CONFIG_DIR")}
            env.update(USERPROFILE=str(home), HOME=str(home))
            probe = {"session_id": "00000000-0000-4000-8000-000000000003", "cwd": str(root),
                     "hook_event_name": "PermissionRequest", "tool_name": "Bash",
                     "tool_input": {"command": "git status", "description": "status"},
                     "agent_id": "agent-spawn-0001", "agent_type": "demo-agent"}
            result = subprocess.run([hook["command"], *hook["args"]], shell=False, env=env, cwd=root,
                                    input=json.dumps(probe).encode("utf-8"), capture_output=True, timeout=60)
            self.assertEqual((0, b""), (result.returncode, result.stderr))
            out = json.loads(result.stdout)
            self.assertEqual("deny", out["hookSpecificOutput"]["decision"]["behavior"])
            counters = list((home / ".claude" / "agent-stack" / "state" / "explain").glob("*.count"))
            self.assertEqual(1, len(counters), "the script ran with the fake home")


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.entries = settings.hooks_from_example(example(), {"logging", "guard"}, TOKENS)

    def test_merge_keeps_foreign_hooks_and_keys(self):
        original = foreign_settings()
        before = copy.deepcopy(original)
        merged, added, already, upgraded = settings.merge(original, self.entries)
        self.assertEqual(before, original, "input must not be mutated")
        self.assertEqual(len(self.entries), len(added))
        self.assertEqual(([], []), (already, upgraded))
        for key in ("model", "permissions"):
            self.assertEqual(before[key], merged[key])
        self.assertEqual(before["hooks"]["Stop"], merged["hooks"]["Stop"])
        self.assertEqual(before["hooks"]["UserPromptSubmit"][0], merged["hooks"]["UserPromptSubmit"][0])
        self.assertEqual(2, len(merged["hooks"]["UserPromptSubmit"]))
        self.assertEqual(3, len(merged["hooks"]["PreToolUse"]))

    def test_merge_into_empty(self):
        merged, added, _, _ = settings.merge({}, self.entries)
        self.assertEqual(len(self.entries), len(added))
        guard = merged["hooks"]["PreToolUse"][0]
        self.assertEqual("Bash|PowerShell|Monitor", guard["matcher"])
        self.assertEqual({"type": "command", "command": PY, "args": ["-I", f"{HD}/github_guard/github_guard.py"],
                          "timeout": 10, "onFailure": "block"}, guard["hooks"][0])
        self.assertNotIn("matcher", merged["hooks"]["UserPromptSubmit"][0])

    def test_merge_twice_adds_nothing(self):
        once, _, _, _ = settings.merge(foreign_settings(), self.entries)
        twice, added, already, upgraded = settings.merge(once, self.entries)
        self.assertEqual(([], []), (added, upgraded))
        self.assertEqual(len(self.entries), len(already))
        self.assertEqual(once, twice)

    def test_same_script_other_python_not_duplicated(self):
        other = {"<PY>": "D:/py/python.exe", "<HOOKS_DIR>": HD.replace("/", "\\")}
        manual = settings.hooks_from_example(example(), {"logging"}, other)
        start, _, _, _ = settings.merge({}, manual)
        merged, added, already, _ = settings.merge(start, [e for e in self.entries if e.part == "logging"])
        self.assertEqual([], added)
        self.assertEqual(2, len(already))
        self.assertTrue(all(e.command == "D:/py/python.exe" for e in already),
                        "already-connected entries carry the command found in the file")
        self.assertEqual(start, merged)

    def test_other_args_or_matcher_is_not_same(self):
        start, _, _, _ = settings.merge({}, [e for e in self.entries if e.event == "UserPromptSubmit"])
        stop = [e for e in self.entries if e.event == "SubagentStop"]
        _, added, _, _ = settings.merge(start, stop)
        self.assertEqual(1, len(added))


GUARD_BLOCK_MATCHERS = {"Bash|PowerShell|Monitor", "mcp__.*[Gg][Ii][Tt][Hh][Uu][Bb].*"}


def guard_hooks(data: dict) -> dict[str, dict]:
    """matcher -> github_guard hook object (PreToolUse)."""
    return {g.get("matcher"): h for g in data.get("hooks", {}).get("PreToolUse", []) for h in g.get("hooks", [])
            if "github_guard.py" in json.dumps(h)}


class OnFailureTests(unittest.TestCase):
    """`onFailure: block` on exactly the Bash/PowerShell/Monitor and GitHub MCP github_guard entries."""

    def test_example_carries_block_on_two_guard_entries_only(self):
        found = {}
        for event, groups in example()["hooks"].items():
            for group in groups:
                for hook in group["hooks"]:
                    if "onFailure" in hook:
                        found[(event, group.get("matcher"))] = hook["onFailure"]
                        self.assertIn("github_guard.py", hook["args"][1])
        self.assertEqual({("PreToolUse", m): "block" for m in GUARD_BLOCK_MATCHERS}, found)

    def test_entries_carry_it_unless_disabled(self):
        on = settings.hooks_from_example(example(), ALL_PARTS, TOKENS)
        self.assertEqual({e.matcher for e in on if e.on_failure == "block"}, GUARD_BLOCK_MATCHERS)
        self.assertTrue(all(e.on_failure is None for e in on if e.matcher not in GUARD_BLOCK_MATCHERS))
        off = settings.hooks_from_example(example(), ALL_PARTS, TOKENS, on_failure=False)
        self.assertTrue(all(e.on_failure is None for e in off))
        self.assertEqual(on, off, "onFailure is not part of a hook's identity")

    def test_bad_on_failure_in_example_refused(self):
        ex = example()
        ex["hooks"]["PreToolUse"][0]["hooks"][0]["onFailure"] = 1
        with self.assertRaises(SettingsError):
            settings.hooks_from_example(ex, {"guard"}, TOKENS)

    def test_merge_writes_it_only_on_new_block_entries(self):
        merged, _, _, _ = settings.merge({}, settings.hooks_from_example(example(), ALL_PARTS, TOKENS))
        guards = guard_hooks(merged)
        for matcher, hook in guards.items():
            self.assertEqual("block" if matcher in GUARD_BLOCK_MATCHERS else None, hook.get("onFailure"), matcher)
        others = [h for h in our_hooks(merged) if "github_guard.py" not in json.dumps(h)]
        self.assertTrue(others)
        self.assertTrue(all("onFailure" not in h for h in others))
        old, _, _, _ = settings.merge({}, settings.hooks_from_example(example(), ALL_PARTS, TOKENS, on_failure=False))
        self.assertTrue(all("onFailure" not in h for h in our_hooks(old)))

    def test_apply_adds_to_existing_entries_and_keeps_user_value(self):
        entries = settings.hooks_from_example(example(), {"guard"}, TOKENS)
        start, _, _, _ = settings.merge({}, settings.hooks_from_example(example(), {"guard"}, TOKENS, on_failure=False))
        mcp = "mcp__.*[Gg][Ii][Tt][Hh][Uu][Bb].*"
        guard_hooks(start)[mcp]["onFailure"] = "allow"  # the user's own choice
        before = copy.deepcopy(start)
        merged, _, already, _ = settings.merge(start, entries)
        self.assertEqual(len(entries), len(already))
        result, added_to, kept = settings.apply_on_failure(merged, entries)
        self.assertEqual(before, start, "input must not be mutated")
        self.assertEqual(["Bash|PowerShell|Monitor"], [e.matcher for e in added_to])
        self.assertEqual([(mcp, "allow")], [(e.matcher, value) for e, value in kept])
        guards = guard_hooks(result)
        self.assertEqual("block", guards["Bash|PowerShell|Monitor"]["onFailure"])
        self.assertEqual("allow", guards[mcp]["onFailure"], "a user's own value is never changed")
        self.assertNotIn("onFailure", guards["Edit|Write|NotebookEdit"])
        again, added_to, kept = settings.apply_on_failure(result, entries)
        self.assertEqual((result, []), (again, added_to))
        self.assertEqual(1, len(kept))
        disabled = settings.hooks_from_example(example(), {"guard"}, TOKENS, on_failure=False)
        self.assertEqual((merged, [], []), settings.apply_on_failure(merged, disabled))

    def test_apply_reaches_upgraded_shell_form_entries(self):
        entries = settings.hooks_from_example(example(), {"guard"}, TOKENS)
        merged, _, _, upgraded = settings.merge(shell_form(entries), entries)
        self.assertEqual(len(entries), len(upgraded))
        result, added_to, _ = settings.apply_on_failure(merged, entries)
        self.assertEqual(GUARD_BLOCK_MATCHERS, {e.matcher for e in added_to})
        self.assertEqual(GUARD_BLOCK_MATCHERS, {m for m, h in guard_hooks(result).items() if h.get("onFailure") == "block"})

    def test_remove_ignores_on_failure(self):
        entries = settings.hooks_from_example(example(), ALL_PARTS, TOKENS)
        merged, _, _, _ = settings.merge(foreign_settings(), entries)
        self.assertEqual(foreign_settings(), settings.remove(merged, entries))
        self.assertEqual([], settings.stale_entries(entries, settings.hooks_from_example(
            example(), ALL_PARTS, TOKENS, on_failure=False)))


class UpgradeTests(unittest.TestCase):
    """settings.json holding our shell-form entries (old installer or old manual docs)."""

    def setUp(self):
        self.entries = settings.hooks_from_example(example(), ALL_PARTS, TOKENS)

    def test_shell_form_replaced_in_place_not_duplicated(self):
        start = shell_form(self.entries)
        start["hooks"]["UserPromptSubmit"].insert(0, foreign_settings()["hooks"]["UserPromptSubmit"][0])
        start["hooks"]["Stop"] = foreign_settings()["hooks"]["Stop"]
        start["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] = 25
        start["hooks"]["PreToolUse"][0]["hooks"][0]["onFailure"] = "block"
        merged, added, already, upgraded = settings.merge(start, self.entries)
        self.assertEqual(([], []), (added, already))
        self.assertEqual(len(self.entries), len(upgraded))
        ours = our_hooks(merged)
        self.assertEqual(len(self.entries), len(ours), "replaced, not duplicated")
        for hook in ours:
            self.assertEqual(PY, hook["command"])
            self.assertIsInstance(hook["args"], list)
        guard = merged["hooks"]["PreToolUse"][0]
        self.assertEqual("Bash|PowerShell|Monitor", guard["matcher"], "matcher kept")
        self.assertEqual(25, guard["hooks"][0]["timeout"], "user timeout kept")
        self.assertEqual("block", guard["hooks"][0]["onFailure"], "other options kept")
        self.assertEqual(25, [u for u in upgraded if u.matcher == "Bash|PowerShell|Monitor"][0].timeout)
        self.assertEqual(foreign_settings()["hooks"]["UserPromptSubmit"][0], merged["hooks"]["UserPromptSubmit"][0])
        self.assertEqual(foreign_settings()["hooks"]["Stop"], merged["hooks"]["Stop"])
        again, added, already, upgraded = settings.merge(merged, self.entries)
        self.assertEqual((merged, [], []), (again, added, upgraded))
        self.assertEqual(len(self.entries), len(already))

    def test_shell_form_with_other_python_gets_installer_python(self):
        start = shell_form(self.entries, py="D:/old py/python.exe")
        merged, added, _, upgraded = settings.merge(start, self.entries)
        self.assertEqual([], added)
        self.assertEqual(len(self.entries), len(upgraded))
        self.assertTrue(all(h["command"] == PY for h in our_hooks(merged)))

    def test_shell_copy_next_to_exec_entry_is_dropped(self):
        logging = [e for e in self.entries if e.part == "logging"]
        exec_form, _, _, _ = settings.merge({}, logging)
        both = copy.deepcopy(exec_form)
        for event, groups in shell_form(logging)["hooks"].items():
            both["hooks"][event].extend(groups)
        merged, added, already, upgraded = settings.merge(both, logging)
        self.assertEqual(exec_form, merged)
        self.assertEqual([], added)
        self.assertEqual(2, len(upgraded) + len(already))
        self.assertEqual(2, len(upgraded), "the settings changed, so the entries count as upgraded")

    def test_foreign_shell_hook_with_similar_name_untouched(self):
        foreign = {"hooks": {"UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": '"D:/py/python.exe" -I "D:/tools/agent_log.py" prompt'}]}]}}
        merged, added, _, upgraded = settings.merge(foreign, [e for e in self.entries if e.part == "logging"])
        self.assertEqual([], upgraded)
        self.assertEqual(2, len(added))
        self.assertEqual(foreign["hooks"]["UserPromptSubmit"][0], merged["hooks"]["UserPromptSubmit"][0])

    def test_bad_shape_refused(self):
        for bad in ({"hooks": []}, {"hooks": {"UserPromptSubmit": {}}},
                    {"hooks": {"UserPromptSubmit": ["x"]}}, {"hooks": {"UserPromptSubmit": [{"hooks": "x"}]}}, []):
            with self.subTest(bad=bad), self.assertRaises(SettingsError):
                settings.merge(bad, self.entries)


class RemoveTests(unittest.TestCase):
    def test_remove_only_listed_entries(self):
        entries = settings.hooks_from_example(example(), {"logging", "guard"}, TOKENS)
        merged, added, _, _ = settings.merge(foreign_settings(), entries)
        result = settings.remove(merged, added)
        self.assertEqual(foreign_settings(), result)

    def test_remove_drops_empty_event_array(self):
        entries = settings.hooks_from_example(example(), {"guard"}, TOKENS)
        merged, added, _, _ = settings.merge({"model": "x"}, entries)
        self.assertIn("PreToolUse", merged["hooks"])
        result = settings.remove(merged, added)
        self.assertNotIn("PreToolUse", result.get("hooks", {}))
        self.assertEqual("x", result["model"])

    def test_remove_keeps_foreign_hook_in_shared_group(self):
        entries = settings.hooks_from_example(example(), {"logging"}, TOKENS)
        merged, added, _, _ = settings.merge({}, entries)
        merged["hooks"]["UserPromptSubmit"][0]["hooks"].append({"type": "command", "command": "mine.exe"})
        result = settings.remove(merged, added)
        self.assertEqual([{"hooks": [{"type": "command", "command": "mine.exe"}]}], result["hooks"]["UserPromptSubmit"])

    def test_remove_unlisted_other_python_kept(self):
        entries = settings.hooks_from_example(example(), {"logging"}, TOKENS)
        other = settings.hooks_from_example(example(), {"logging"}, {"<PY>": "D:/py/python.exe", "<HOOKS_DIR>": HD})
        merged, _, _, _ = settings.merge({}, other)
        self.assertEqual(merged, settings.remove(merged, entries))
        self.assertEqual(shell_form(other, py="D:/py/python.exe"),
                         settings.remove(shell_form(other, py="D:/py/python.exe"), entries))

    def test_remove_both_forms(self):
        entries = settings.hooks_from_example(example(), ALL_PARTS, TOKENS)
        old_records = [HookEntry.from_dict({k: v for k, v in e.to_dict().items() if k != "args"} |
                                           {"command": f'"{PY}" -I "{e.args[1]}"' + "".join(f" {a}" for a in e.args[2:])})
                       for e in entries]
        self.assertTrue(all(r.args is None for r in old_records))
        exec_settings, _, _, _ = settings.merge(foreign_settings(), entries)
        shell_settings = shell_form(entries)
        shell_settings["hooks"]["Stop"] = foreign_settings()["hooks"]["Stop"]
        mixed = copy.deepcopy(exec_settings)
        for event, groups in shell_form(entries)["hooks"].items():
            mixed["hooks"][event].extend(groups)
        for name, data in (("exec", exec_settings), ("shell", shell_settings), ("mixed", mixed)):
            for label, listed in (("new manifest", entries), ("old manifest", old_records)):
                with self.subTest(settings=name, manifest=label):
                    result = settings.remove(data, listed)
                    self.assertEqual([], our_hooks(result))
                    self.assertEqual(foreign_settings()["hooks"]["Stop"], result["hooks"]["Stop"])


class FileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "settings.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_load_missing_is_empty(self):
        self.assertEqual({}, settings.load(self.path))

    def test_load_bom_ok(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + json.dumps(foreign_settings()).encode("utf-8"))
        self.assertEqual(foreign_settings(), settings.load(self.path))

    def test_load_bad_json_raises(self):
        for raw in (b"{", b"", b"\xff\xfe{}"):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                with self.assertRaises(SettingsError):
                    settings.load(self.path)

    def test_load_bad_shape_raises(self):
        for bad in ([], {"hooks": "x"}, {"hooks": {"Stop": {}}}, {"hooks": {"Stop": [{"hooks": {}}]}},
                    {"hooks": {"Stop": [{"matcher": 3, "hooks": []}]}}):
            with self.subTest(bad=bad):
                self.path.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(SettingsError):
                    settings.load(self.path)

    def test_backup_keeps_older_copies(self):
        self.path.write_text("{}", encoding="utf-8")
        first = settings.backup(self.path, "20260101-000000")
        self.path.write_text('{"a": 1}', encoding="utf-8")
        second = settings.backup(self.path, "20260101-000000")
        self.assertNotEqual(first, second)
        self.assertEqual("{}", first.read_text(encoding="utf-8"))
        self.assertEqual('{"a": 1}', second.read_text(encoding="utf-8"))
        self.assertEqual(self.dir, first.parent)

    def test_write_atomic_utf8_without_bom(self):
        data = {"note": "Тест", "hooks": {}}
        settings.write_atomic(self.path, data)
        raw = self.path.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(data, json.loads(raw.decode("utf-8")))
        self.assertEqual(["settings.json"], [p.name for p in self.dir.iterdir()], "no temp file left")


if __name__ == "__main__":
    unittest.main()
