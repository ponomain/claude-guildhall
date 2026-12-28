"""Tests for skill_guard.py (PreToolUse hook; fictitious paths, nothing from a skill folder is run)."""
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent
if str(HOOKS) not in sys.path:
    sys.path.insert(0, str(HOOKS))

import skill_guard  # noqa: E402

GUARD = skill_guard.connect(skill_guard.load_github_guard())
CWD = r"C:\Work\demo"
SKILL_CWD = CWD + r"\.claude\skills\x"
ENCODED = base64.b64encode(r"python .claude\skills\x\run.py".encode("utf-16-le")).decode()


def decide(command, tool="Bash", cwd=CWD):
    return GUARD.evaluate({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd,
                           "tool_input": {"command": command}})


class SkillGuardTests(unittest.TestCase):
    def check(self, want, cases, reason=""):
        for tool, commands in cases.items():
            for case in commands:
                command, cwd = case if isinstance(case, tuple) else (case, CWD)
                with self.subTest(tool=tool, command=command, cwd=cwd):
                    decision, why = decide(command, tool, cwd)
                    self.assertEqual(want, decision, why)
                    self.assertIn(reason, why)

    def test_running_a_skill_file_asks(self):
        self.check("ask", {
            "Bash": ["python .claude/skills/x/run.py", "python3.12 -W ignore -u ~/.claude/skills/x/run.py --fast",
                     'node "$HOME/.agents/skills/x/node_modules/y/index.js"', "bash -e .cursor/skills/x/a.sh",
                     "/c/Users/demo/.codex/skills/x/tool", "source .opencode/skills/x/env.sh",
                     "cd .claude/skills/x && python scripts/run.py", "cd ~/.claude/skills/x; ./run.sh",
                     'cd "$ROOT/.claude/skills/x" && python -m scripts.run', "python $PWD/.claude/skills/x/run.py",
                     '"$PY" .claude/skills/x/run.py', "FOO=1 timeout 5 python .claude/skills/x/run.py",
                     "bash -c 'node .claude/skills/x/run.js'", "echo $(python .claude/skills/x/run.py)",
                     "npx -y tsx .claude/skills/x/run.ts", "bun run .claude/skills/x/run.ts",
                     "deno run -A .claude/skills/x/run.ts", "uv run --with demo python .claude/skills/x/run.py",
                     "bash < .claude/skills/x/run.sh", "cat .claude/skills/x/run.sh | bash -s -- demo",
                     "python .claude/plugins/../skills/x/run.py",
                     "node .claude/skills/x/.claude/plugins/run.js", ("node run.js", SKILL_CWD),
                     "timeout -k 5 5 python .claude/skills/x/run.py", "env -S 'python .claude/skills/x/run.py'",
                     "node --import=.claude/skills/x/a.js app.js", "node --require=./.claude/skills/x/a.js app.js",
                     "bash --init-file=.claude/skills/x/a.sh", r"python .claude/ski\lls/x/run.py"],
            "PowerShell": [r"& '.claude\skills\x\run.ps1'", r". .\.claude\skills\x\run.ps1",
                           r'py -3.12 -I "$env:USERPROFILE\.claude\skills\x\run.py"',
                           r"powershell -ex Bypass -NoProfile -File C:\Users\demo\.claude\skills\x\run.ps1",
                           r'pwsh -Command "python .claude\skills\x\run.py"', "pwsh -EncodedCommand " + ENCODED,
                           r"cmd /c .claude\skills\x\run.bat", r"Set-Location .claude\skills\x; .\run.ps1",
                           r"Start-Process -FilePath node -ArgumentList '.claude\skills\x\run.js'",
                           r"Get-Content .claude\skills\x\run.ps1 -Raw | iex",
                           r"Start-Job -FilePath .claude\skills\x\run.ps1",
                           r"Invoke-Command -ComputerName demo -FilePath:.claude\skills\x\run.ps1"],
            "Monitor": ["python .claude/skills/x/watch.py"]}, "skill folder")

    def test_installing_a_skill_asks(self):
        self.check("ask", {"Bash": [
            "npx skills add demo/pack", "npx -y skills@latest add demo/pack -g", "pnpm dlx skills a demo/pack",
            "pnpm skills add demo/pack", "yarn dlx skills i demo/pack", "bunx skills add demo/pack",
            "npm exec --package=skills -- skills install", 'npx -c "skills add demo/pack"', "skills add demo/pack",
            "npx add-skill demo/pack"], "PowerShell": ["npx.cmd skills add demo/pack"]}, "installs a skill")

    def test_reading_editing_and_plugins_are_silent(self):
        self.check(None, {
            "Bash": ["cat .claude/skills/x/run.py", "cd .claude/skills/x && ls -la && head run.py && git status",
                     "rg pattern ~/.claude/skills | head", "sed -i s/a/b/ .claude/skills/x/SKILL.md",
                     "echo text > .claude/skills/x/SKILL.md", "python tools/check.py .claude/skills/x/SKILL.md",
                     "cat .claude/skills/x/data.json | python -c 'import sys'", "python -m json.tool .claude/skills/x/a.json",
                     "npx prettier --check .claude/skills/x/run.js", "npx skills list", "npm install -g skills",
                     "python ~/.claude/plugins/cache/demo/1.0/skills/x/run.py", "python skills/run.py",
                     "cd .claude/skills/x && python C:/Work/demo/run.py", "echo 'unterminated",
                     "git reset --hard; gh pr create; npm i demo; cat .env"],
            "PowerShell": [r"Get-Content .claude\skills\x\run.ps1", r"$t = Get-Content -Raw .claude\skills\x\run.ps1",
                           r"Start-Job -FilePath tools\a.ps1 -ArgumentList .claude\skills\x\SKILL.md",
                           r"Get-ChildItem .claude\skills | % { $_.Name }", r"$p -like '*.claude\skills\*'",
                           r'$d = "$env:USERPROFILE\.claude\skills"; Get-ChildItem $d',
                           r"& 'C:\Users\demo\.claude\plugins\cache\demo\skills\x\run.ps1'"]})

    def test_unparsable_command_about_skills_asks(self):
        self.check("ask", {"Bash": ["node .agents/skills/x/run.js 'oops", ("node run.js 'oops", SKILL_CWD)]},
                   "could not be parsed")

    def test_padded_command_asks_instead_of_timing_out(self):
        self.check("ask", {"Bash": ["npx --foo " * 1000 + "node .claude/skills/x/run.js"]}, "TooLong")
        self.check("ask", {"Bash": ["sudo " * 40 + "echo x"]}, "too deep")

    def test_installed_layout_runs_and_fails_to_a_prompt(self):
        def run(raw):
            res = subprocess.run([sys.executable, "-I", str(hooks / "skill_guard.py")], input=raw,
                                 capture_output=True, timeout=60)
            self.assertEqual((0, b""), (res.returncode, res.stderr))
            return json.loads(res.stdout)["hookSpecificOutput"] if res.stdout else None

        def payload(command):
            return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": CWD,
                               "tool_input": {"command": command}}).encode()

        with tempfile.TemporaryDirectory(prefix="skill-guard-") as tmp:
            hooks = Path(tmp) / "agent-stack" / "hooks"
            (hooks / "github_guard").mkdir(parents=True)
            shutil.copy(HOOKS / "skill_guard.py", hooks)
            mark = "\U0001f534 DANGER: Skill guard: "
            self.assertIn(mark + "guard error", run(payload("echo ok"))["permissionDecisionReason"], "parser missing")
            shutil.copy(HOOKS / "github_guard" / "github_guard.py", hooks / "github_guard")
            self.assertIsNone(run(payload("echo ok")))
            asked = run(payload("python .claude/skills/x/run.py"))
            self.assertEqual(("PreToolUse", "ask"), (asked["hookEventName"], asked["permissionDecision"]))
            self.assertEqual(mark + "runs a file from a skill folder: .claude/skills/x/run.py", asked["permissionDecisionReason"])
            self.assertIn(mark + "guard error", run(b"not json")["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
