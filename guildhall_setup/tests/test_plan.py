"""Tests for guildhall_setup.parts, manifest and plan, on a fake home and a repository copy.

Run: <PY> -I -B -m unittest discover -s <REPO>\\guildhall_setup\\tests -t <REPO>
"""
import _winapi
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from guildhall_setup import manifest as mf  # noqa: E402
from guildhall_setup import parts, plan  # noqa: E402
from guildhall_setup.settings import hooks_from_example  # noqa: E402
from guildhall_setup.tests._fake_home import FakeHome, FakeHomeTestCase, tree  # noqa: E402

GUILDHALL = "common/commands/guildhall.md"


def tokens_for(claude: Path) -> dict:
    hd = (claude / "agent-stack" / "hooks").as_posix()
    return {"<PY>": "C:/Python312/python.exe", "<HOOKS_DIR>": hd,
            "<DELEGATION>": (claude / "agent-stack" / "DELEGATION.md").as_posix()}


class PartsTests(unittest.TestCase):
    def test_resolve_tokens_adds_logging(self):
        self.assertEqual({"tokens", "logging"}, parts.resolve({"tokens"}))
        self.assertEqual({"jvm"}, parts.resolve({"jvm"}))
        with self.assertRaises(ValueError):
            parts.resolve({"nope"})

    def test_jvm_only_has_no_hooks_and_has_delegation(self):
        dests = {f.dest for f in parts.files_for(REPO, {"jvm"})}
        for want in ("agent-stack/DELEGATION.md", "commands/jvm.md", "commands/guildhall.md",
                     "agent-stack/hooks/state_tool.py", "agent-stack/hooks/agent_stack_cli.py",
                     "agent-stack/hooks/agent_stack_common.py", "jvm-backend/COMMERCIAL.md",
                     "agents/jvm-engineer.md", "skills/kotlin-backend/SKILL.md"):
            self.assertIn(want, dests)
        for unwanted in ("agent-stack/hooks/agent_log.py", "agent-stack/hooks/github_guard/github_guard.py",
                         "agent-stack/hooks/usage_report.py", "commands/privacy.md", "agents/retro-analyst.md"):
            self.assertNotIn(unwanted, dests)
        example = json.loads((REPO / "common" / "settings.example.json").read_text(encoding="utf-8"))
        self.assertEqual([], hooks_from_example(example, parts.resolve({"jvm"}), tokens_for(Path("C:/x/.claude"))))

    def test_memorize_comes_with_either_stack(self):
        for selected in ({"jvm"}, {"local-ai"}, {"jvm", "local-ai"}):
            with self.subTest(selected=selected):
                dests = {f.dest for f in parts.files_for(REPO, selected)}
                self.assertIn("commands/memorize.md", dests)
                self.assertIn("commands/memorize-clear.md", dests)
                self.assertIn("agent-stack/hooks/state_tool.py", dests, "the script /memorize calls")
                self.assertIn("agent-stack/hooks/session_recover.py", dests, "state_tool.py unsaved imports it")
                self.assertIn("agents/prompt-engineer.md", dests)
                self.assertIn("commands/commit.md", dests)
        for selected in ({"logging"}, {"guard"}, {"tokens"}):
            with self.subTest(selected=selected):
                dests = {f.dest for f in parts.files_for(REPO, selected)}
                self.assertNotIn("commands/memorize.md", dests)
                self.assertNotIn("commands/memorize-clear.md", dests)
                self.assertNotIn("commands/commit.md", dests)
                self.assertNotIn("agents/prompt-engineer.md", dests)
                self.assertEqual("guard" not in selected, "agent-stack/hooks/session_recover.py" in dests)

    def test_guard_only_file_set(self):
        dests = [f.dest for f in parts.files_for(REPO, {"guard"})]
        self.assertEqual(["agent-stack/hooks/explain_guard.py", "agent-stack/hooks/github_guard/github_guard.py",
                          "agent-stack/hooks/skill_guard.py", "commands/explain.md", "commands/guildhall.md"], dests)
        example = json.loads((REPO / "common" / "settings.example.json").read_text(encoding="utf-8"))
        entries = hooks_from_example(example, {"guard"}, tokens_for(Path("C:/x/.claude")))
        scripts = {e.args[1].rsplit("/", 1)[-1] for e in entries}
        self.assertEqual({"explain_guard.py", "github_guard.py", "skill_guard.py"}, scripts,
                         "every hook script of the guard part is installed by it")

    def test_llm_app_installs_its_agents_skills_and_shared_security_skill_only(self):
        dests = {f.dest for f in parts.files_for(REPO, {"llm-app"})}
        skills = {d.split("/")[1] for d in dests if d.startswith("skills/")}
        self.assertEqual({"rag-pgvector", "langgraph-agent", "llm-evals-tracing", "ai-app-security"}, skills)
        self.assertEqual({"agents/llm-app-engineer.md", "agents/llm-app-reviewer.md", "agents/prompt-engineer.md"},
                         {d for d in dests if d.startswith("agents/")})
        self.assertEqual({"commands/guildhall.md", "commands/commit.md"},
                         {d for d in dests if not d.startswith(("skills/", "agents/"))})

    def test_web_installs_its_agents_and_shared_security_skill_only(self):
        dests = {f.dest for f in parts.files_for(REPO, {"web"})}
        self.assertEqual({"ai-app-security"}, {d.split("/")[1] for d in dests if d.startswith("skills/")})
        self.assertEqual({"agents/web-engineer.md", "agents/web-code-reviewer.md", "agents/prompt-engineer.md"},
                         {d for d in dests if d.startswith("agents/")})
        self.assertEqual({"commands/guildhall.md", "commands/commit.md"},
                         {d for d in dests if not d.startswith(("skills/", "agents/"))})

    def test_every_source_file_exists_in_repo(self):
        specs = parts.files_for(REPO, set(parts.PART_NAMES), danger_band=True)
        missing = [s.src for s in specs if not s.src.is_file()
                   and s.src.relative_to(REPO).as_posix() != GUILDHALL]  # Task 4 adds guildhall.md
        self.assertEqual([], missing)
        dests = [s.dest for s in specs]
        self.assertEqual(len(dests), len(set(dests)), "no destination twice")
        self.assertIn("commands/guildhall.md", dests)
        self.assertEqual(11 + 10 + 2 + 2 + 3, sum(1 for d in dests if d.startswith("agents/")))
        self.assertEqual(8 + 15 + 3, len({d.split("/")[1] for d in dests if d.startswith("skills/")}))
        for spec in specs:
            self.assertNotIn("tests", Path(spec.dest).parts)
            self.assertNotEqual("README.md", Path(spec.dest).name)
            self.assertEqual(spec.render, spec.dest.startswith(("commands/", "agents/")) and
                             spec.src.parent.parent.name == "common")

    def test_every_dest_is_allowed(self):
        for spec in parts.files_for(REPO, set(parts.PART_NAMES), danger_band=True):
            mf.check_dest(spec.dest)


class ManifestTests(FakeHomeTestCase):
    def test_roundtrip(self):
        m = mf.Manifest(1, ["guard"], {"commands/guildhall.md": "ab" * 32}, [], {})
        mf.save(self.claude, m)
        self.assertEqual(m, mf.load(self.claude))
        self.assertIsNone(mf.load(self.claude / "nowhere"))

    def test_rejects_unsafe_dest(self):
        for dest in ("../x.md", "C:/x.md", "/x.md", "settings.json", "agents/../../x", "agents\\x.md", "",
                     "agents/.claude-plugin", "skills/x/.claude-plugin/plugin.json",
                     "agent-stack/hooks/mods/danger-band/.claude-plugin/x.json",
                     "agent-stack/backup/20260101-000000/skills/.claude-plugin/plugin.json"):
            with self.subTest(dest=dest), self.assertRaises(mf.ManifestError):
                mf.check_dest(dest)
        path = mf.manifest_path(self.claude)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"version": 1, "parts": [], "files": {"../evil": "00"}, "hooks": [],
                                    "backups": {}}), encoding="utf-8")
        with self.assertRaises(mf.ManifestError):
            mf.load(self.claude)


class PlanTests(FakeHomeTestCase):
    def build(self, selected, manifest=None):
        return plan.build_plan(self.repo, self.claude, parts.resolve(selected), manifest, tokens_for(self.claude))

    def install(self, selected, manifest=None, on_conflict="skip", stamp="20260101-000000"):
        p = self.build(selected, manifest)
        return p, plan.apply(p, self.claude, on_conflict, stamp)

    def test_fresh_install_then_rerun_unchanged(self):
        p, m = self.install({"guard", "logging"})
        self.assertEqual([], p.conflict)
        self.assertTrue(p.create)
        self.assertEqual({a.dest for a in p.create}, set(m.files))
        rendered = (self.claude / "commands" / "privacy.md").read_text(encoding="utf-8")
        self.assertNotIn("<PY>", rendered)
        self.assertIn((self.claude / "agent-stack" / "hooks").as_posix(), rendered)
        p2 = self.build({"guard", "logging"}, m)
        self.assertEqual(([], [], [], []), (p2.create, p2.update, p2.conflict, p2.remove))
        self.assertEqual(len(m.files), len(p2.unchanged))

    def test_memorize_rendered_with_state_tool_path(self):
        self.install({"local-ai"})
        rendered = (self.claude / "commands" / "memorize.md").read_text(encoding="utf-8")
        for token in ("<PY>", "<HOOKS_DIR>", "<DELEGATION>"):
            self.assertNotIn(token, rendered)
        self.assertIn("-I '" + (self.claude / "agent-stack" / "hooks").as_posix() + "/state_tool.py'", rendered)
        self.assertIn("C:/Python312/python.exe", rendered)

    def test_guildhall_lists_memorize_only_with_a_stack(self):
        for selected, listed in (({"jvm"}, True), ({"local-ai"}, True), ({"logging", "guard"}, False)):
            with self.subTest(selected=selected), FakeHome() as fake:
                p = plan.build_plan(self.repo, fake.claude, parts.resolve(selected), None, tokens_for(fake.claude))
                plan.apply(p, fake.claude, "skip", "20260101-000000")
                text = (fake.claude / "commands" / "guildhall.md").read_text(encoding="utf-8")
                self.assertEqual(listed, "`/memorize" in text)

    def test_foreign_file_is_conflict_and_skip_keeps_it(self):
        own = self.claude / "agents" / "git-repo-maintainer.md"
        own.parent.mkdir(parents=True)
        own.write_text("my own agent\n", encoding="utf-8")
        p, m = self.install({"jvm"}, on_conflict="skip")
        self.assertEqual(["agents/git-repo-maintainer.md"], [a.dest for a in p.conflict])
        self.assertEqual("my own agent\n", own.read_text(encoding="utf-8"))
        self.assertNotIn("agents/git-repo-maintainer.md", m.files)
        self.assertFalse((self.claude / "agent-stack" / "backup").exists())

    def test_foreign_file_replace_backs_it_up(self):
        own = self.claude / "agents" / "git-repo-maintainer.md"
        own.parent.mkdir(parents=True)
        own.write_text("my own agent\n", encoding="utf-8")
        _, m = self.install({"jvm"}, on_conflict="replace", stamp="20260102-030405")
        saved = self.claude / "agent-stack" / "backup" / "20260102-030405" / "agents" / "git-repo-maintainer.md"
        self.assertEqual("my own agent\n", saved.read_text(encoding="utf-8"))
        self.assertEqual("agent-stack/backup/20260102-030405/agents/git-repo-maintainer.md",
                         m.backups["agents/git-repo-maintainer.md"])
        self.assertEqual((self.repo / "jvm-backend" / "agents" / "git-repo-maintainer.md").read_bytes(), own.read_bytes())

    def test_modified_after_install_is_conflict_on_update(self):
        _, m = self.install({"jvm"})
        target = self.claude / "agents" / "tutor.md"
        target.write_text("edited by the user\n", encoding="utf-8")
        p = self.build({"jvm"}, m)
        self.assertEqual(["agents/tutor.md"], [a.dest for a in p.conflict])
        m2 = plan.apply(p, self.claude, "skip", "20260103-000000")
        self.assertEqual("edited by the user\n", target.read_text(encoding="utf-8"))
        self.assertEqual(m.files["agents/tutor.md"], m2.files["agents/tutor.md"], "still ours, still modified")

    def test_update_of_unmodified_file(self):
        _, m = self.install({"jvm"})
        target = self.claude / "agents" / "tutor.md"
        # Simulate a newer repository version: the installed copy still matches the manifest.
        newer = self.repo / "jvm-backend" / "agents" / "tutor.md"
        original = newer.read_bytes()
        self.addCleanup(newer.write_bytes, original)
        newer.write_bytes(original + b"\nnew line\n")
        p = self.build({"jvm"}, m)
        self.assertEqual(["agents/tutor.md"], [a.dest for a in p.update])
        plan.apply(p, self.claude, "skip", "20260103-000000")
        self.assertTrue(target.read_bytes().endswith(b"new line\n"))

    def test_failure_midway_restores_tree(self):
        own = self.claude / "agents" / "git-repo-maintainer.md"
        own.parent.mkdir(parents=True)
        own.write_text("my own agent\n", encoding="utf-8")
        before = tree(self.claude)
        p = self.build({"jvm"})
        real = plan._write_file
        calls = []

        def flaky(path, data):
            calls.append(path)
            if len(calls) == 3:
                raise OSError("disk full (simulated)")
            real(path, data)

        with mock.patch.object(plan, "_write_file", flaky), self.assertRaises(OSError):
            plan.apply(p, self.claude, "replace", "20260104-000000")
        self.assertEqual(3, len(calls))
        self.assertEqual(before, tree(self.claude))

    def test_dropping_part_on_update_removes_its_files(self):
        _, m = self.install({"jvm", "guard"})
        guard = self.claude / "agent-stack" / "hooks" / "github_guard" / "github_guard.py"
        self.assertTrue(guard.is_file())
        p = self.build({"jvm"}, m)
        self.assertEqual(["agent-stack/hooks/explain_guard.py", "agent-stack/hooks/github_guard/github_guard.py",
                          "agent-stack/hooks/skill_guard.py", "commands/explain.md"],
                         sorted(a.dest for a in p.remove))
        m2 = plan.apply(p, self.claude, "skip", "20260105-000000")
        self.assertFalse(guard.exists())
        self.assertFalse((self.claude / "agent-stack" / "hooks" / "explain_guard.py").exists())
        self.assertFalse(guard.parent.exists(), "emptied folder removed")
        self.assertTrue((self.claude / "agent-stack" / "hooks" / "state_tool.py").is_file(), "shared file kept")
        self.assertNotIn("agent-stack/hooks/github_guard/github_guard.py", m2.files)
        self.assertEqual(["jvm"], m2.parts)

    def test_dropping_part_keeps_modified_file(self):
        _, m = self.install({"jvm", "guard"})
        guard = self.claude / "agent-stack" / "hooks" / "github_guard" / "github_guard.py"
        guard.write_text("# my change\n", encoding="utf-8")
        p = self.build({"jvm"}, m)
        self.assertEqual(["agent-stack/hooks/explain_guard.py", "agent-stack/hooks/skill_guard.py",
                          "commands/explain.md"],
                         sorted(a.dest for a in p.remove))
        self.assertEqual(["agent-stack/hooks/github_guard/github_guard.py"], [a.dest for a in p.kept])
        plan.apply(p, self.claude, "skip", "20260105-000000")
        self.assertEqual("# my change\n", guard.read_text(encoding="utf-8"))

    def test_link_on_destination_path_refused(self):
        outside = self.fake.root / "outside"
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(self.claude / "commands"))
        with self.assertRaises(plan.PlanError):
            self.build({"guard"})
        self.assertEqual([], list(outside.iterdir()))

    def test_missing_source_refused(self):
        with mock.patch.object(parts, "files_for", return_value=[
                parts.FileSpec(self.repo / "common" / "nope.md", "commands/nope.md", False)]):
            with self.assertRaises(plan.PlanError):
                self.build({"guard"})


class UninstallTests(FakeHomeTestCase):
    def install(self, selected, on_conflict="skip"):
        p = plan.build_plan(self.repo, self.claude, parts.resolve(selected), None, tokens_for(self.claude))
        return plan.apply(p, self.claude, on_conflict, "20260106-000000")

    def test_uninstall_keeps_modified_and_data(self):
        m = self.install({"logging", "guard"})
        data = self.claude / "agent-stack" / "ai-log" / "demo-abc123" / "2026-01-01.jsonl"
        data.parent.mkdir(parents=True)
        data.write_text("{}\n", encoding="utf-8")
        edited = self.claude / "commands" / "privacy.md"
        edited.write_text("my edit\n", encoding="utf-8")
        cache = self.claude / "agent-stack" / "hooks" / "__pycache__"
        cache.mkdir()
        (cache / "agent_stack_common.cpython-312.pyc").write_bytes(b"x")
        report = plan.uninstall(self.claude, m)
        self.assertEqual(["commands/privacy.md"], report.kept_modified)
        self.assertEqual("my edit\n", edited.read_text(encoding="utf-8"))
        self.assertTrue(data.is_file())
        self.assertFalse((self.claude / "agent-stack" / "hooks").exists())
        self.assertFalse((self.claude / "commands" / "retro-review.md").exists())
        self.assertEqual(len(m.files) - 1, len(report.removed))
        self.assertTrue((self.claude / "commands").is_dir(), "top-level folders stay")

    def test_uninstall_restores_backup(self):
        own = self.claude / "agents" / "git-repo-maintainer.md"
        own.parent.mkdir(parents=True)
        own.write_text("my own agent\n", encoding="utf-8")
        m = self.install({"jvm"}, on_conflict="replace")
        report = plan.uninstall(self.claude, m)
        self.assertEqual(["agents/git-repo-maintainer.md"], report.restored)
        self.assertEqual("my own agent\n", own.read_text(encoding="utf-8"))
        self.assertFalse((self.claude / "agent-stack" / "backup").exists())
        left = [p.relative_to(self.claude).as_posix() for p in self.claude.rglob("*") if p.is_file()]
        self.assertEqual(["agents/git-repo-maintainer.md"], left)
        self.assertFalse((self.claude / "jvm-backend").exists())
        self.assertFalse((self.claude / "commands" / "memorize.md").exists())


if __name__ == "__main__":
    unittest.main()
