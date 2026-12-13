"""Tests for guildhall_setup.settings (pure JSON logic, temp folders only).

Run: <PY> -I -B -m unittest discover -s <REPO>\\guildhall_setup\\tests -t <REPO>
"""
import copy
import json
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
        self.assertEqual(f'"{PY}" -I "{HD}/explain_guard.py"', explain[0].command)
        self.assertEqual({"PreCompact", "SessionEnd"}, {e.event for e in by_part["tokens"]})
        for e in entries:
            self.assertNotIn("<PY>", e.command)
            self.assertNotIn("<HOOKS_DIR>", e.command)
            self.assertIn(f'"{PY}"', e.command)

    def test_unselected_parts_left_out(self):
        entries = settings.hooks_from_example(example(), {"jvm"}, TOKENS)
        self.assertEqual([], entries)
        entries = settings.hooks_from_example(example(), {"guard"}, TOKENS)
        self.assertEqual({"guard"}, {e.part for e in entries})

    def test_unknown_script_raises(self):
        ex = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": '"<PY>" -I "<HOOKS_DIR>/x.py"'}]}]}}
        with self.assertRaises(SettingsError):
            settings.hooks_from_example(ex, ALL_PARTS, TOKENS)


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.entries = settings.hooks_from_example(example(), {"logging", "guard"}, TOKENS)

    def test_merge_keeps_foreign_hooks_and_keys(self):
        original = foreign_settings()
        before = copy.deepcopy(original)
        merged, added, already = settings.merge(original, self.entries)
        self.assertEqual(before, original, "input must not be mutated")
        self.assertEqual(len(self.entries), len(added))
        self.assertEqual([], already)
        for key in ("model", "permissions"):
            self.assertEqual(before[key], merged[key])
        self.assertEqual(before["hooks"]["Stop"], merged["hooks"]["Stop"])
        self.assertEqual(before["hooks"]["UserPromptSubmit"][0], merged["hooks"]["UserPromptSubmit"][0])
        self.assertEqual(2, len(merged["hooks"]["UserPromptSubmit"]))
        self.assertEqual(3, len(merged["hooks"]["PreToolUse"]))

    def test_merge_into_empty(self):
        merged, added, _ = settings.merge({}, self.entries)
        self.assertEqual(len(self.entries), len(added))
        guard = merged["hooks"]["PreToolUse"][0]
        self.assertEqual("Bash|PowerShell|Monitor", guard["matcher"])
        self.assertEqual("command", guard["hooks"][0]["type"])
        self.assertNotIn("matcher", merged["hooks"]["UserPromptSubmit"][0])

    def test_merge_twice_adds_nothing(self):
        once, _, _ = settings.merge(foreign_settings(), self.entries)
        twice, added, already = settings.merge(once, self.entries)
        self.assertEqual([], added)
        self.assertEqual(len(self.entries), len(already))
        self.assertEqual(once, twice)

    def test_same_script_other_python_not_duplicated(self):
        other = {"<PY>": "D:/py/python.exe", "<HOOKS_DIR>": HD.replace("/", "\\")}
        manual = settings.hooks_from_example(example(), {"logging"}, other)
        start, _, _ = settings.merge({}, manual)
        merged, added, already = settings.merge(start, [e for e in self.entries if e.part == "logging"])
        self.assertEqual([], added)
        self.assertEqual(2, len(already))
        self.assertTrue(all("D:/py/python.exe" in e.command for e in already),
                        "already-connected entries carry the command found in the file")
        self.assertEqual(start, merged)

    def test_other_args_or_matcher_is_not_same(self):
        start, _, _ = settings.merge({}, [e for e in self.entries if e.event == "UserPromptSubmit"])
        stop = [e for e in self.entries if e.event == "SubagentStop"]
        _, added, _ = settings.merge(start, stop)
        self.assertEqual(1, len(added))

    def test_bad_shape_refused(self):
        for bad in ({"hooks": []}, {"hooks": {"UserPromptSubmit": {}}},
                    {"hooks": {"UserPromptSubmit": ["x"]}}, {"hooks": {"UserPromptSubmit": [{"hooks": "x"}]}}, []):
            with self.subTest(bad=bad), self.assertRaises(SettingsError):
                settings.merge(bad, self.entries)


class RemoveTests(unittest.TestCase):
    def test_remove_only_listed_entries(self):
        entries = settings.hooks_from_example(example(), {"logging", "guard"}, TOKENS)
        merged, added, _ = settings.merge(foreign_settings(), entries)
        result = settings.remove(merged, added)
        self.assertEqual(foreign_settings(), result)

    def test_remove_drops_empty_event_array(self):
        entries = settings.hooks_from_example(example(), {"guard"}, TOKENS)
        merged, added, _ = settings.merge({"model": "x"}, entries)
        self.assertIn("PreToolUse", merged["hooks"])
        result = settings.remove(merged, added)
        self.assertNotIn("PreToolUse", result.get("hooks", {}))
        self.assertEqual("x", result["model"])

    def test_remove_keeps_foreign_hook_in_shared_group(self):
        entries = settings.hooks_from_example(example(), {"logging"}, TOKENS)
        merged, added, _ = settings.merge({}, entries)
        merged["hooks"]["UserPromptSubmit"][0]["hooks"].append({"type": "command", "command": "mine.exe"})
        result = settings.remove(merged, added)
        self.assertEqual([{"hooks": [{"type": "command", "command": "mine.exe"}]}], result["hooks"]["UserPromptSubmit"])

    def test_remove_unlisted_other_python_kept(self):
        entries = settings.hooks_from_example(example(), {"logging"}, TOKENS)
        other = settings.hooks_from_example(example(), {"logging"}, {"<PY>": "D:/py/python.exe", "<HOOKS_DIR>": HD})
        merged, _, _ = settings.merge({}, other)
        self.assertEqual(merged, settings.remove(merged, entries))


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
