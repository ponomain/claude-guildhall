"""Tests for github_guard (stdlib unittest only).

Run:
    <python312> -I -m unittest discover -s "<repo>/common/hooks/github_guard/tests" -v
"""

import json
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD_DIR = os.path.dirname(HERE)
GUARD = os.path.join(GUARD_DIR, "github_guard.py")
sys.path.insert(0, GUARD_DIR)

import github_guard as gg  # noqa: E402

# The shipped guard has no extra protected roots; the tests exercise the
# mechanism with two fictional workspace roots.
gg.EXTRA_PROTECTED = [r"C:\Work\Alpha", r"C:\Work\Beta"]
gg.PROTECTED = gg._protected()

HOME = os.path.expanduser("~")
CWD = r"C:\Work\Alpha\hooks"


def bash(cmd, cwd=CWD):
    return gg.evaluate({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                      "tool_input": {"command": cmd}, "cwd": cwd})[0]


def ps(cmd, cwd=CWD):
    return gg.evaluate({"hook_event_name": "PreToolUse", "tool_name": "PowerShell",
                      "tool_input": {"command": cmd}, "cwd": cwd})[0]


def tool(name, tool_input):
    return gg.evaluate({"hook_event_name": "PreToolUse", "tool_name": name,
                      "tool_input": tool_input, "cwd": CWD})[0]


class TestGitPush(unittest.TestCase):
    ASK = [
        "git push",
        "git push origin main",
        "git -C some/path push",
        'git -C "C:\\Work\\Beta\\demo" push origin main',
        "git -c http.sslVerify=true push",
        "git --git-dir=.git --work-tree=. push",
        "GIT_TRACE=1 git push",
        "env GIT_SSH_COMMAND=ssh git push",
        "cd x && git push",
        "cd x; git push",
        "false || git push",
        "echo hi | git push",
        "(git push)",
        "{ git push; }",
        "git status\ngit push",
        "git status &\ngit push",
        "echo $(git push)",
        'echo "$(git push)"',
        "echo `git push`",
        "git \\\n  push",
        "git push --set-upstream origin feat",
        "git push -u origin feat",
        "git push --tags",
        "GIT PUSH",
        "Git.exe push",
        "git.EXE Push",
        '"C:\\Program Files\\Git\\bin\\git.exe" push',
        "/usr/bin/git push",
        "\\git push",
        "sudo git push",
        "nohup git push",
        "time git push",
        "command git push",
        "exec git push",
        "xargs git push",
        "git subtree push --prefix d origin b",
        "git lfs push origin main",
        'bash -c "git push"',
        "bash -lc 'git push origin main'",
        'sh -c "cd x && git push"',
        'powershell -Command "git push"',
        'powershell.exe -NoProfile -Command "git push"',
        'pwsh -c "git push"',
        "powershell git push",
        "cmd /c git push",
        'cmd.exe /C "git push"',
        "cmd /c git pu^sh",
        'eval "git push"',
        'echo "git push" | bash',
        "cat <<EOF | bash\ngit push\nEOF",
        "bash <<'EOF'\ngit push\nEOF",
        "cat <<EOF\n$(git push)\nEOF",
        "wsl git push",
        "git -c alias.p=push p",
        "for f in *; do git push; done",
        "if true; then git push; fi",
        "while true; do git push; done",
        "! git push",
        "npm run build && git push",
        "git push origin main 2>&1 | tail -5",
        "x=$(git push)",
    ]
    ALLOW = [
        "git status",
        "git log --oneline -5",
        "git diff HEAD~1",
        "git fetch origin",
        "git pull --ff-only",
        "git clone https://github.com/o/r",
        'echo "git push"',
        "echo 'git push'",
        "echo git push",
        'git commit -m "remember to git push later"',
        'grep -n "git push" README.md',
        "rg 'git push' .",
        "git commit -m \"$(cat <<'EOF'\nFix: do not git push here\nEOF\n)\"",
        "cat <<'EOF'\ngit push\nEOF",
        "cat <<EOF > notes.txt\ngit push --force\nEOF",
        "git log --grep=push",
        "git show HEAD # then git push",
        "git config --get remote.origin.pushurl",
        "printf '%s\\n' 'git push'",
        "git stash push -m wip",
    ]
    DENY = [
        "git push --force",
        "git push -f",
        "git push -uf origin main",
        "git push --force-with-lease",
        "git push --force-with-lease=main:abc123",
        "git push --mirror",
        "git push --delete origin feat",
        "git push -d origin feat",
        "git push origin :feat",
        "git push origin +main",
        "git push origin +HEAD:main",
        "cd x && git push --force origin main",
        'bash -c "git push -f"',
        "GIT PUSH --FORCE",
        "git -C x push --force",
        "git push --prune origin",
    ]

    def test_ask(self):
        for c in self.ASK:
            with self.subTest(c=c):
                self.assertEqual(bash(c), "ask")

    def test_allow(self):
        for c in self.ALLOW:
            with self.subTest(c=c):
                self.assertIsNone(bash(c))

    def test_deny(self):
        for c in self.DENY:
            with self.subTest(c=c):
                self.assertEqual(bash(c), "deny")


class TestPowerShellDialect(unittest.TestCase):
    def test_ask(self):
        for c in [
            "git push",
            "cd x; git push",
            "& git push",
            "& 'C:\\Program Files\\Git\\cmd\\git.exe' push",
            "git `\n  push",
            "Invoke-Expression 'git push'",
            "iex \"git push\"",
            "Start-Process git -ArgumentList 'push'",
            "Start-Process -FilePath git.exe -ArgumentList push,origin",
            "if ($true) { git push }",
            "Write-Output \"$(git push)\"",
            "'git push' | iex",
            "git push 2>&1 | Out-Null",
            "$out = git push",
            "foreach ($r in $repos) { git -C $r push }",
        ]:
            with self.subTest(c=c):
                self.assertEqual(ps(c), "ask")

    def test_allow(self):
        for c in [
            "git status",
            "Write-Output 'git push'",
            'Write-Host "remember: git push"',
            "Get-ChildItem C:\\x",
            "Select-String -Pattern 'git push' -Path *.md",
            "gh pr view 1",
            "'it''s git push' | Out-File notes.txt",
        ]:
            with self.subTest(c=c):
                self.assertIsNone(ps(c))

    def test_deny(self):
        for c in ["git push --force", "cd x; git push -f origin main",
                  "$out = git push --force"]:
            with self.subTest(c=c):
                self.assertEqual(ps(c), "deny")

    def test_encoded_command(self):
        import base64
        enc = base64.b64encode("git push".encode("utf-16-le")).decode()
        self.assertEqual(ps("powershell -EncodedCommand " + enc), "ask")
        self.assertEqual(ps("powershell -enc !!notbase64!!"), "ask")


class TestGh(unittest.TestCase):
    ASK = [
        "gh pr create --fill",
        "gh pr merge 12 --squash",
        "gh pr comment 12 --body x",
        "gh pr edit 12 --title t",
        "gh pr close 12",
        "gh pr review 12 --approve",
        "gh pr ready 12",
        "gh issue create -t x -b y",
        "gh issue comment 3 -b x",
        "gh issue edit 3 --add-label bug",
        "gh issue close 3",
        "gh release create v1.0.0",
        "gh release edit v1",
        "gh release delete v1",
        "gh release upload v1 a.zip",
        "gh repo create o/r --private",
        "gh repo edit --visibility public",
        "gh repo delete o/r --yes",
        "gh repo fork o/r",
        "gh repo rename new",
        "gh repo deploy-key add key.pub",
        "gh workflow run ci.yml",
        "gh workflow enable ci.yml",
        "gh workflow disable ci.yml",
        "gh run rerun 123",
        "gh run cancel 123",
        "gh label create bug",
        "gh label delete bug",
        "gh secret set TOKEN",
        "gh secret delete TOKEN",
        "gh variable set X --body 1",
        "gh pr -R o/r merge 1",
        "gh.exe pr merge 1",
        "GH PR MERGE 1",
        "gh api repos/o/r/issues -f title=x",
        "gh api repos/o/r/issues -F title=x",
        "gh api repos/o/r/issues --field title=x",
        "gh api repos/o/r/issues --raw-field title=x",
        "gh api repos/o/r/issues --input body.json",
        "gh api -X POST repos/o/r/issues",
        "gh api --method PATCH repos/o/r",
        "gh api --method=delete repos/o/r",
        "gh api -XPUT repos/o/r/topics",
        "gh api graphql -f query='mutation { addStar(input:{}) { clientMutationId } }'",
        "gh api graphql -F query=@q.graphql",
        "cd x && gh pr merge 1",
        'bash -c "gh pr merge 1"',
    ]
    ALLOW = [
        "gh pr view 1",
        "gh pr diff 1",
        "gh pr list --state open",
        "gh pr status",
        "gh pr checks 1",
        "gh pr checkout 1",
        "gh run view 123 --log",
        "gh run list",
        "gh issue list",
        "gh issue view 3",
        "gh repo view o/r",
        "gh repo clone o/r",
        "gh release list",
        "gh api repos/o/r",
        "gh api repos/o/r/pulls --paginate",
        "gh api -X GET search/issues -f q=bug",
        "gh api graphql -f query='query { viewer { login } }'",
        "gh auth status",
        "gh pr list --search merge",
        'echo "gh pr merge 1"',
    ]

    def test_ask(self):
        for c in self.ASK:
            with self.subTest(c=c):
                self.assertEqual(bash(c), "ask")

    def test_allow(self):
        for c in self.ALLOW:
            with self.subTest(c=c):
                self.assertIsNone(bash(c))


class TestHttpApi(unittest.TestCase):
    def test_ask(self):
        for c in [
            "curl -X POST https://api.github.com/repos/o/r/issues -d @b.json",
            "curl -XDELETE https://api.github.com/repos/o/r",
            "curl --request PATCH https://api.github.com/repos/o/r",
            "curl -d '{}' https://api.github.com/repos/o/r/issues",
            "curl --json '{}' https://api.github.com/repos/o/r/issues",
            "curl.exe -X PUT https://api.github.com/user/starred/o/r",
            "curl -T a.zip https://uploads.github.com/repos/o/r/releases/1/assets",
        ]:
            with self.subTest(c=c):
                self.assertEqual(bash(c), "ask")
        for c in [
            "Invoke-RestMethod -Uri https://api.github.com/repos/o/r/issues -Method Post -Body $b",
            "irm https://api.github.com/repos/o/r -Method DELETE",
            "Invoke-WebRequest -Method:Patch https://api.github.com/repos/o/r",
            "iwr https://api.github.com/repos/o/r/issues -Body $b",
        ]:
            with self.subTest(c=c):
                self.assertEqual(ps(c), "ask")

    def test_allow(self):
        for c in [
            "curl https://api.github.com/repos/o/r",
            "curl -s -H 'Accept: application/json' https://api.github.com/repos/o/r/pulls",
            "curl -X POST https://example.com/api -d x",
        ]:
            with self.subTest(c=c):
                self.assertIsNone(bash(c))
        self.assertIsNone(ps("Invoke-RestMethod https://api.github.com/repos/o/r"))
        self.assertIsNone(ps("irm -Method Get https://api.github.com/repos/o/r"))


class TestMcp(unittest.TestCase):
    def test_ask(self):
        for name in [
            "mcp__github__create_issue",
            "mcp__github__merge_pull_request",
            "mcp__github__push_files",
            "mcp__github__create_or_update_file",
            "mcp__github__delete_file",
            "mcp__github__add_issue_comment",
            "mcp__github__fork_repository",
            "mcp__github__update_pull_request",
            "mcp__github__submit_pending_pull_request_review",
            "mcp__plugin_github_github__create_pull_request",
            "mcp__GitHub__CreateIssue",
        ]:
            with self.subTest(name=name):
                self.assertEqual(tool(name, {}), "ask")

    def test_allow(self):
        for name in [
            "mcp__github__get_issue",
            "mcp__github__list_pull_requests",
            "mcp__github__search_repositories",
            "mcp__github__get_pull_request_diff",
            "mcp__memory__create_entities",
            "mcp__filesystem__write_file",
        ]:
            with self.subTest(name=name):
                self.assertIsNone(tool(name, {}))


class TestRecursiveDelete(unittest.TestCase):
    DENY_BASH = [
        "rm -rf /",
        "rm -rf /*",
        "rm -fr C:/",
        "rm -r -f C:\\\\",
        "rm -rf /c",
        "rm -rf /c/",
        "rm -rf ~",
        "rm -rf ~/",
        "rm -rf $HOME",
        'rm -rf "$HOME"',
        "rm -rf ${HOME}/",
        "rm -rf ~/.claude",
        "rm -rf ~/.claude/",
        'rm -rf "C:/Work/Alpha"',
        "rm -rf '/c/Work/Beta'",
        "rm -rf .git",
        "rm -rf some/repo/.git",
        "rm -rf ..",
        "rm -rf C:/Users",
        "rm -rf C:/Work*",
        "rm --recursive --force /",
        "cd / && rm -rf *",
        "sudo rm -rf /",
    ]
    ASK_BASH = [
        "rm -rf build",
        "rm -rf ./node_modules",
        "rm -r dist",
        'rm -rf "C:/Work/Beta/demo/build"',
        "rm -rf $SOMEVAR",
        "cd - && rm -rf .",
    ]
    ALLOW_BASH = [
        "rm file.txt",
        "rm -f a.log",
        "rmdir emptydir",
        'echo "rm -rf /"',
    ]

    def test_bash(self):
        for c in self.DENY_BASH:
            with self.subTest(c=c):
                self.assertEqual(bash(c), "deny")
        for c in self.ASK_BASH:
            with self.subTest(c=c):
                self.assertEqual(bash(c), "ask")
        for c in self.ALLOW_BASH:
            with self.subTest(c=c):
                self.assertIsNone(bash(c))

    def test_relative_to_cwd(self):
        self.assertEqual(bash("rm -rf .", cwd=r"C:\Work\Alpha"), "deny")
        self.assertEqual(bash("rm -rf .", cwd=r"C:\Work\Alpha\hooks"), "ask")
        self.assertEqual(bash("cd .. && rm -rf hooks/../*"), "deny")

    def test_home_literal(self):
        self.assertEqual(bash('rm -rf "%s"' % HOME.replace("\\", "/")), "deny")
        self.assertEqual(ps('Remove-Item -Recurse -Force "%s"' % HOME), "deny")

    def test_powershell(self):
        for c in [
            "Remove-Item -Recurse -Force C:\\",
            "Remove-Item C:\\ -Recurse",
            "Remove-Item -Path 'C:\\Work\\Alpha' -Recurse -Force",
            "Remove-Item -LiteralPath \"C:\\Work\\Beta\" -Recurse",
            "Remove-Item -Recurse $env:USERPROFILE",
            "Remove-Item -Recurse -Force ~\\.claude",
            "rm -r -fo .git",
            "ri -rec C:\\Work*",
        ]:
            with self.subTest(c=c):
                self.assertEqual(ps(c), "deny")
        for c in [
            "Remove-Item -Recurse -Force build",
            "Get-ChildItem *.tmp | Remove-Item -Recurse",
        ]:
            with self.subTest(c=c):
                self.assertEqual(ps(c), "ask")
        for c in ["Remove-Item a.txt", "Remove-Item -Force a.txt"]:
            with self.subTest(c=c):
                self.assertIsNone(ps(c))

    def test_cmd(self):
        for c in [
            "cmd /c rd /s /q C:\\",
            "cmd /c rmdir /S /Q \"C:\\Work\\Beta\"",
            "cmd /c del /s /q C:\\",
        ]:
            with self.subTest(c=c):
                self.assertEqual(bash(c), "deny")
        self.assertEqual(bash("cmd /c rd /s /q build"), "ask")


class TestFileTools(unittest.TestCase):
    def test_ask(self):
        claude = os.path.join(HOME, ".claude")
        for name, ti in [
            ("Edit", {"file_path": os.path.join(claude, "settings.json")}),
            ("Write", {"file_path": os.path.join(claude, "settings.local.json")}),
            ("Write", {"file_path": r"C:\Work\Alpha\.claude\settings.json"}),
            ("Edit", {"file_path": r"C:\Work\Beta\demo\.claude\settings.local.json"}),
            ("Edit", {"file_path": os.path.join(claude, "CLAUDE.md")}),
            ("Write", {"file_path": os.path.join(claude, "hooks", "x.ps1")}),
            ("Write", {"file_path": os.path.join(gg.HOOKS_DIR, "github_guard", "github_guard.py")}),
            ("Edit", {"file_path": GUARD}),
            ("Write", {"file_path": os.path.join(gg.HOOKS_DIR, "new.py")}),
            ("Edit", {"file_path": r"C:\Work\Beta\demo\.github\workflows\ci.yml"}),
            ("NotebookEdit", {"notebook_path": os.path.join(claude, "hooks", "n.ipynb")}),
        ]:
            with self.subTest(name=name, ti=ti):
                self.assertEqual(tool(name, ti), "ask")

    def test_allow(self):
        for name, ti in [
            ("Edit", {"file_path": r"C:\Work\Beta\demo\app.py"}),
            ("Write", {"file_path": r"C:\Work\Alpha\CLAUDE.md"}),
            ("Write", {"file_path": r"C:\Work\Beta\demo\settings.json"}),
            ("Read", {"file_path": os.path.join(HOME, ".claude", "settings.json")}),
        ]:
            with self.subTest(name=name, ti=ti):
                self.assertIsNone(tool(name, ti))

    def test_shell_touching_settings(self):
        self.assertEqual(bash("echo '{}' > ~/.claude/settings.json"), "ask")
        self.assertEqual(ps("Set-Content $HOME\\.claude\\settings.json '{}'"), "ask")
        self.assertIsNone(bash("cat ~/.claude/settings.json"))


class TestRobustness(unittest.TestCase):
    def test_unparseable_mention_asks(self):
        self.assertEqual(bash('git push "unterminated'), "ask")

    def test_non_string_command(self):
        self.assertEqual(tool("Bash", {"command": 5}), "ask")
        self.assertEqual(tool("Bash", {}), "ask")

    def test_unknown_tool_allows(self):
        self.assertIsNone(tool("Read", {"file_path": "x"}))
        self.assertIsNone(tool("Glob", {"pattern": "**"}))

    def test_monitor_tool(self):
        self.assertEqual(tool("Monitor", {"command": "git push"}), "ask")

    def test_variable_command_with_push(self):
        self.assertEqual(bash("$G push"), "ask")

    def test_deep_nesting(self):
        c = "git push"
        for _ in range(12):
            c = 'bash -c "%s"' % c.replace("\\", "\\\\").replace('"', '\\"')
        self.assertIn(bash(c), ("ask", "deny"))


def run_hook(stdin_bytes):
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, "-I", GUARD], input=stdin_bytes,
                       capture_output=True, timeout=10)
    return p, time.perf_counter() - t0


class TestProcess(unittest.TestCase):
    def _decision(self, p):
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout.decode("utf-8"))
        h = out["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "PreToolUse")
        self.assertTrue(h["permissionDecisionReason"])
        return h["permissionDecision"], h["permissionDecisionReason"]

    def test_ask_output(self):
        p, dt = run_hook(json.dumps({"tool_name": "Bash",
                                     "tool_input": {"command": "git push"}}).encode())
        d, r = self._decision(p)
        self.assertEqual(d, "ask")
        self.assertIn("git push", r)
        self.assertLess(dt, 1.0)

    def test_deny_output(self):
        p, _ = run_hook(json.dumps({"tool_name": "Bash",
                                    "tool_input": {"command": "git push -f"}}).encode())
        d, r = self._decision(p)
        self.assertEqual(d, "deny")
        self.assertIn("run it yourself", r)

    def test_allow_prints_nothing(self):
        p, _ = run_hook(json.dumps({"tool_name": "Bash",
                                    "tool_input": {"command": "git status"}}).encode())
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.strip(), b"")

    def test_malformed(self):
        for raw in [b"", b"not json", b"[1,2]", b"\xff\xfe\x00garbage", b'{"tool_name": 1}']:
            with self.subTest(raw=raw):
                p, _ = run_hook(raw)
                d, r = self._decision(p)
                self.assertEqual(d, "ask")
                self.assertIn("guard error", r)

    def test_non_ascii_command(self):
        p, _ = run_hook(json.dumps({"tool_name": "Bash", "tool_input": {
            "command": "echo 'привет' && git push"}}, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(self._decision(p)[0], "ask")

    def test_large_input_fast(self):
        cmd = ("echo 'x' && " * 5000) + "git status"
        p, dt = run_hook(json.dumps({"tool_name": "Bash",
                                     "tool_input": {"command": cmd}}).encode())
        self.assertEqual(p.returncode, 0)
        self.assertLess(dt, 1.5)


if __name__ == "__main__":
    unittest.main()
