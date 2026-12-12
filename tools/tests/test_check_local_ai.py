"""Tests for tools/check_local_ai.py. Stdlib unittest only; every test uses a temp directory."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_agents import SKIP_NOTE, load_private  # noqa: E402
from check_local_ai import check_local_ai  # noqa: E402
from _private_fixture import GPU, NAME_A, clean_env, make_private  # noqa: E402

COMMON_OK = (
    "# Local AI common rules\n\n"
    "## Scope\n\nLocal-inference apps.\n\n"
    "## Rules\n\n1. Read this file only from `~/.claude/local-ai/`.\n"
)
TOOLS = "tools: Read, Grep"


def agent_text(name: str, body: str = "See LOCAL-AI-COMMON.md for shared rules.\n", tools: str | None = TOOLS) -> str:
    tools_line = f"{tools}\n" if tools is not None else ""
    return f"---\nname: {name}\ndescription: test agent\n{tools_line}---\n\n{body}"


class CheckLocalAiTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.local = self.root / "local-ai"
        self.agents = self.local / "agents"
        self.agents.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))  # no CRLF translation: sizes must be exact
        return path

    def agent(self, stem: str = "local-ai-app-a", text: str | None = None) -> Path:
        return self.write(self.agents / f"{stem}.md", agent_text(stem) if text is None else text)

    def common(self, text: str = COMMON_OK) -> Path:
        return self.write(self.local / "LOCAL-AI-COMMON.md", text)

    def rules(self, findings, file: str | None = None) -> list[str]:
        return [f.rule for f in findings if file is None or f.file == file]

    def test_clean_fixture_has_no_findings(self) -> None:
        self.agent()
        self.common()
        self.assertEqual(check_local_ai(self.root), [])

    def test_missing_local_ai_dir_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as other:
            self.assertEqual(check_local_ai(Path(other)), [])

    def test_r25_size_and_name(self) -> None:
        self.agent("local-ai-app-a", agent_text("renamed-agent"))
        self.assertEqual(self.rules(check_local_ai(self.root)), ["R25"])
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", "LOCAL-AI-COMMON.md\n" + "x" * 20480))
        self.assertIn("R25", self.rules(check_local_ai(self.root)))
        ok_body = "LOCAL-AI-COMMON.md\n"
        text = agent_text("local-ai-app-a", ok_body)
        text += "x" * (20480 - len(text.encode("utf-8")))
        self.assertEqual(len(text.encode("utf-8")), 20480)
        self.agent("local-ai-app-a", text)
        self.assertEqual(check_local_ai(self.root), [])

    def test_r26_unknown_agent_ref(self) -> None:
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", "LOCAL-AI-COMMON.md; defer to local-ai-app-ghost.\n"))
        self.agent("local-ai-app-b")
        findings = check_local_ai(self.root)
        self.assertEqual(self.rules(findings), ["R26"])
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", "LOCAL-AI-COMMON.md; defer to local-ai-app-b.\n"))
        self.assertEqual(check_local_ai(self.root), [])

    def test_r26_digit_in_agent_name(self) -> None:
        self.common()
        self.agent("local-ai-app-i18n-engineer")
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", "LOCAL-AI-COMMON.md; defer to local-ai-app-i18n-engineer.\n"))
        self.assertEqual(check_local_ai(self.root), [])

    def test_r26_ignores_known_skill_names(self) -> None:
        self.common()
        body = "LOCAL-AI-COMMON.md; see local-ai-app-gui, local-ai-app-packaging and local-ai-app-extra.\n"
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", body))
        findings = check_local_ai(self.root)
        self.assertEqual(self.rules(findings), ["R26"])  # only local-ai-app-extra is unknown
        self.assertIn("local-ai-app-extra", findings[0].message)
        (self.local / "skills" / "local-ai-app-extra").mkdir(parents=True)  # a skills\ directory name is also a skill
        self.assertEqual(check_local_ai(self.root), [])

    def test_r26_still_flags_unknown_agent(self) -> None:
        self.common()
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", "LOCAL-AI-COMMON.md; defer to local-ai-app-i18n-ghost.\n"))
        findings = check_local_ai(self.root)
        self.assertEqual(self.rules(findings), ["R26"])
        self.assertIn("local-ai-app-i18n-ghost", findings[0].message)

    def test_check_agents_cli_with_local_ai_dir_under_isolated_mode(self) -> None:
        self.common()
        self.agent()
        (self.root / "jvm-backend" / "agents").mkdir(parents=True)
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(TOOLS_DIR / "check_agents.py"), str(self.root)],
            capture_output=True, text=True, timeout=60, env=clean_env(),
        )
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("ModuleNotFoundError", proc.stderr)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)

    def test_standalone_cli_with_and_without_private(self) -> None:
        self.common()
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", f"LOCAL-AI-COMMON.md\nfor {NAME_A}\n"))
        with tempfile.TemporaryDirectory() as other:
            private = make_private(Path(other))

            def run(*extra: str):
                return subprocess.run(
                    [sys.executable, "-I", "-B", str(TOOLS_DIR / "check_local_ai.py"), str(self.root), *extra],
                    capture_output=True, text=True, timeout=60, env=clean_env(),
                )

            without = run()
            self.assertEqual(without.returncode, 0, without.stdout + without.stderr)
            self.assertEqual(without.stderr.strip(), SKIP_NOTE)
            with_private = run("--private", str(private))
            self.assertEqual(with_private.returncode, 1, with_private.stderr)
            self.assertTrue(with_private.stdout.startswith("R28 local-ai/agents/local-ai-app-a.md: "))
            self.assertNotIn(NAME_A.lower(), with_private.stdout.lower())
            missing = run("--private", str(Path(other) / "nowhere"))
            self.assertEqual(missing.returncode, 2)
            self.assertNotIn("Traceback", missing.stderr)

    def test_r27_missing_invariant(self) -> None:
        self.agent()
        self.common()
        inv = self.root / "tools" / "invariants-local-ai.json"
        self.write(inv, json.dumps({
            "local-ai-app-a": ["shared rules"],
            "_common": ["Read this file only from"],
        }))
        self.assertEqual(check_local_ai(self.root), [])
        self.write(inv, json.dumps({
            "local-ai-app-a": ["phrase absent from agent"],
            "_common": ["phrase absent from common"],
        }))
        findings = check_local_ai(self.root)
        self.assertEqual(self.rules(findings), ["R27", "R27"])
        self.assertEqual(
            sorted(f.file for f in findings),
            ["local-ai/LOCAL-AI-COMMON.md", "local-ai/agents/local-ai-app-a.md"],
        )

    def test_r27_missing_target_file_is_a_finding(self) -> None:
        self.agent()  # local-ai\agents exists, but LOCAL-AI-COMMON.md and agent "local-ai-app-gone" do not
        inv = self.root / "tools" / "invariants-local-ai.json"
        self.write(inv, json.dumps({
            "local-ai-app-a": ["shared rules"],
            "local-ai-app-gone": ["anything"],
            "_common": ["anything"],
        }))
        findings = check_local_ai(self.root)
        self.assertEqual(self.rules(findings), ["R27", "R27"])
        by_file = {f.file: f.message for f in findings}
        self.assertEqual(
            sorted(by_file),
            ["local-ai/LOCAL-AI-COMMON.md", "local-ai/agents/local-ai-app-gone.md"],
        )
        for fname, message in by_file.items():
            self.assertIn(Path(fname).name, message)

    def private(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return load_private(make_private(Path(tmp.name)))

    def test_r28_forbidden_patterns_incl_date(self) -> None:
        private_bodies = {
            "name": f"{NAME_A.lower()} was here",
            "gpu": f"RTX {GPU} Ti",
        }
        bodies = {**private_bodies, "date": "decided on 2026-12-10"}
        private = self.private()
        self.common()
        for label, body in bodies.items():
            with self.subTest(label):
                self.agent("local-ai-app-a", agent_text("local-ai-app-a", f"LOCAL-AI-COMMON.md\n{body}\n"))
                findings = check_local_ai(self.root, private)
                self.assertEqual(self.rules(findings), ["R28"])
                for secret in (NAME_A, GPU, "2026-12-10"):
                    self.assertNotIn(secret.lower(), findings[0].message.lower())
                # Without the private folder only the generic date pattern applies.
                expected = [] if label in private_bodies else ["R28"]
                self.assertEqual(self.rules(check_local_ai(self.root)), expected)
        # Also scanned in COMMON and skills.
        self.agent()
        self.common(COMMON_OK + "see 2026-01-02\n")
        self.assertEqual(self.rules(check_local_ai(self.root)), ["R28"])
        self.common()
        self.write(self.local / "skills" / "s" / "SKILL.md", f"---\nname: s\n---\n{NAME_A}\n")
        self.assertEqual(self.rules(check_local_ai(self.root, private)), ["R28"])

    def test_r29_requires_common_ref(self) -> None:
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", "No reference here.\n"))
        findings = check_local_ai(self.root)
        self.assertEqual(self.rules(findings), ["R29"])
        self.agent("local-ai-app-a")
        self.assertEqual(check_local_ai(self.root), [])

    def test_r30_common_shape(self) -> None:
        self.agent()
        cases = {
            "no scope": COMMON_OK.replace("## Scope", "## Purpose"),
            "no rules": COMMON_OK.replace("## Rules", "## Things"),
            "no user path": COMMON_OK.replace("~/.claude/local-ai/", "somewhere"),
            "too big": COMMON_OK + "x" * 6144,
        }
        for label, text in cases.items():
            with self.subTest(label):
                self.common(text)
                self.assertEqual(self.rules(check_local_ai(self.root)), ["R30"])
        self.common()
        self.assertEqual(check_local_ai(self.root), [])

    def test_r31_unresolved_skill_ref(self) -> None:
        self.common()
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", "LOCAL-AI-COMMON.md; use the `my-skill` skill.\n"))
        self.assertEqual(self.rules(check_local_ai(self.root)), ["R31"])
        self.write(self.local / "skills" / "my-skill" / "SKILL.md", "---\nname: my-skill\n---\nbody\n")
        self.assertEqual(check_local_ai(self.root), [])
        (self.local / "skills" / "my-skill" / "SKILL.md").unlink()
        self.assertEqual(self.rules(check_local_ai(self.root)), ["R31"])
        self.write(self.root / "docs" / "plugins.md", "- my-skill: external plugin\n")
        self.assertEqual(check_local_ai(self.root), [])
        self.write(self.root / "docs" / "plugins.md", "- my-skill: bundled\n")
        self.assertEqual(self.rules(check_local_ai(self.root)), ["R31"])

    def test_r32_tools_line_frozen(self) -> None:
        self.agent("local-ai-app-a", agent_text("local-ai-app-a", tools="tools: Read, Grep, Bash"))
        self.common()
        private = self.private()
        # No private folder, or no baseline file for this agent: skipped.
        self.assertEqual(check_local_ai(self.root), [])
        self.assertEqual(check_local_ai(self.root, private), [])
        base = private.local_ai_baseline / "local-ai-app-a.md"
        self.write(base, agent_text("local-ai-app-a", tools="tools: Read, Grep"))
        self.assertEqual(self.rules(check_local_ai(self.root, private)), ["R32"])
        self.assertEqual(check_local_ai(self.root), [])
        # A baseline inside the repo is no longer used.
        self.write(self.root / "_baseline" / "local-ai" / "agents" / "local-ai-app-a.md",
                   agent_text("local-ai-app-a", tools="tools: Read"))
        self.assertEqual(check_local_ai(self.root), [])
        self.write(base, agent_text("local-ai-app-a", tools="tools: Read, Grep, Bash"))
        self.assertEqual(check_local_ai(self.root, private), [])


if __name__ == "__main__":
    unittest.main()
