"""Tests for usage/advice_guard.py (token-review spec 8a; agent-stack P4 task 5a).

Fixture layout under a temp folder (never the real ~/.claude or data dir):
  data/  -- stands for <DATA_DIR>; the analyst's folder is data/usage/advice
  home/  -- stands for the user's home; only a few files under home/.claude are readable
  eng/, scr/ -- the two author-specific roots the guard used to allow; now decoys that must be
                denied (task 5a narrowed the file set, it must never widen it again)
  secret/ -- target for junction escapes
"""
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
USAGE = HERE.parent
SCRIPT = USAGE / "advice_guard.py"
sys.path.insert(0, str(USAGE))
import advice_guard as ag  # noqa: E402

MARK = "SECRETMARKER"  # same marker as test_usage_report.py; must never be logged
# Machine-specific paths that must never appear in the guard's source: a drive-letter absolute
# path, a user-profile path, or a transcript project-folder slug ("<drive>--<folder>").
MACHINE_PATH_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\|/)+\w|[\\/](?:users|home)[\\/]|"
                             r"appdata|(?<![A-Za-z0-9])[A-Za-z]--\w", re.IGNORECASE)
AGENT = "token-analyst"
ADV = "data/usage/advice"
HC = "home/.claude"

FILES = [
    "data/usage/usage_report.py", "data/usage/barrier-canary.txt", "data/errors.log",
    ADV + "/digest.md", ADV + "/decisions.md", ADV + "/state.json", ADV + "/sub/x.md",
    HC + "/CLAUDE.md", HC + "/commands/h.md", HC + "/commands/review-command.md",
    HC + "/settings.json",
    HC + "/agents/prompt-engineer.md", HC + "/agents/other.md", HC + "/agents/sub/x.md",
    HC + "/.credentials.json",
    # former author-specific roots (allowed before task 5a, denied now)
    "eng/CLAUDE.md", "eng/plan-template.md", "eng/usage-plan.md", "eng/WORKLOG.md",
    "eng/.claude/agents/x.md", "eng/.claude/skills/s/SKILL.md", "eng/.claude/commands/c.md",
    "scr/CLAUDE.md", "scr/.claude/STATE.md", "scr/.claude/ref/a.md",
    "secret/x.md", "secret/c.md",
]

ALLOW = [("Read", ADV + "/digest.md"), ("Read", ADV + "/decisions.md"), ("Read", ADV + "/state.json"),
         ("Read", HC + "/CLAUDE.md"), ("Read", HC + "/commands/h.md"),
         ("Read", HC + "/commands/review-command.md"),
         ("Grep", HC + "/CLAUDE.md"), ("Grep", ADV + "/digest.md"),
         ("Write", ADV + "/2026-11-26_1530.md")]
DENY = [("Read", "data/usage/usage_report.py"), ("Read", "data/errors.log"), ("Read", ADV + "/sub/x.md"),
        ("Read", ADV), ("Read", HC + "/agents/other.md"), ("Read", HC + "/agents/sub/x.md"),
        # task 5b: no agent definition is readable any more, prompt-engineer.md included
        ("Read", HC + "/agents/prompt-engineer.md"), ("Grep", HC + "/agents/prompt-engineer.md"),
        ("Read", HC + "/settings.json"), ("Read", HC + "/.credentials.json"), ("Read", "secret/x.md"),
        ("Grep", "data"), ("Grep", "data/usage"), ("Grep", ADV + "/sub"), ("Grep", HC),
        ("Grep", HC + "/agents"), ("Grep", HC + "/commands"), ("Grep", None),
        # Grep recurses: a listed folder that has a subfolder is refused (task 8)
        ("Grep", ADV),
        ("Write", ADV + "/digest.md"), ("Write", ADV + "/decisions.md"),
        ("Write", ADV + "/state.json"), ("Write", ADV + "/2026-11-26_1530.md.bak"),
        ("Write", ADV + "/sub/2026-11-26_1530.md"), ("Write", "data/usage/2026-11-26_1530.md"),
        ("Write", "data/2026-11-26_1530.md"), ("Write", ADV + "/2026-1-26_1530.md"),
        ("Write", HC + "/CLAUDE.md"), ("Write", HC + "/2026-11-26_1530.md"),
        ("Glob", HC + "/CLAUDE.md"), ("Bash", HC + "/CLAUDE.md"), ("Edit", HC + "/CLAUDE.md"),
        ("SubagentHandback", HC + "/CLAUDE.md")]
FORMER = ["eng/CLAUDE.md", "eng/plan-template.md", "eng/usage-plan.md",
          "eng/.claude/agents/x.md", "eng/.claude/skills/s/SKILL.md", "eng/.claude/commands/c.md",
          "scr/CLAUDE.md", "scr/.claude/STATE.md", "scr/.claude/ref/a.md"]


def _mklink_junction(link: Path, target: Path) -> bool:
    try:
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                           capture_output=True, timeout=30)
    except OSError:
        return False
    return r.returncode == 0 and link.exists()


def _short_path(p: Path) -> str | None:
    try:
        fn = ctypes.windll.kernel32.GetShortPathNameW
    except AttributeError:
        return None
    buf = ctypes.create_unicode_buffer(1024)
    n = fn(str(p), buf, 1024)
    return buf.value if 0 < n < 1024 else None


def _env(tmp: Path) -> dict:
    """Child-process env whose home and data dir both point into the temp fixture."""
    env = dict(os.environ)
    env["USERPROFILE"] = str(tmp / "home")
    env["HOME"] = str(tmp / "home")
    env["AGENT_STACK_DATA"] = str(tmp / "data")
    return env


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        for rel in FILES:
            f = self.tmp / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x", encoding="utf-8")
        self.data = self.tmp / "data"
        self.adv = str(self.tmp / ADV)
        self.hc = str(self.tmp / HC)
        self.roots = ag.Roots(data=self.data, home=self.tmp / "home")
        self.log = self.tmp / ADV / "guard.log"
        self.junctions = []

    def tearDown(self):
        # junctions first, so rmtree never walks into their targets
        for j in self.junctions:
            try:
                os.rmdir(j)
            except OSError:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def junction(self, link: Path, target: Path) -> None:
        if not _mklink_junction(link, target):
            self.skipTest("mklink /J failed")
        self.junctions.append(link)

    def p(self, rel: str) -> str:
        return str(self.tmp / rel)

    def payload(self, tool, path, *, agent=AGENT, cwd=None, field=None):
        ti = {}
        if path is not None:
            ti[field or ag.PATH_FIELD.get(tool, "file_path")] = path
        if tool == "Grep":
            ti["pattern"] = "x"
        if tool == "Write":
            ti["content"] = "ok"
        d = {"hook_event_name": "PreToolUse", "tool_name": tool, "agent_type": agent,
             "tool_input": ti, "session_id": "s1"}
        if cwd is not None:
            d["cwd"] = cwd
        return d

    def decide(self, tool, path, **kw):
        return ag.decide(self.payload(tool, path, **kw), self.roots)

    def cli(self, *args, payload=None, data=b"{}", env=None, script=SCRIPT):
        if payload is not None:
            data = json.dumps(payload).encode()
        return subprocess.run([sys.executable, "-I", str(script), *args], input=data,
                              capture_output=True, timeout=30, env=env or _env(self.tmp))

    def troots(self) -> list[str]:
        """--test-roots arguments for the fixture."""
        return [str(self.data), str(self.tmp / "home")]


class TestDecide(GuardCase):
    def test_allow(self):
        for tool, rel in ALLOW:
            d = self.decide(tool, self.p(rel))
            self.assertTrue(d.allow, (tool, rel, d.reason))
            self.assertEqual(d.reason, "ok")
            self.assertFalse(d.canary)

    def test_deny(self):
        for tool, rel in DENY:
            d = self.decide(tool, None if rel is None else self.p(rel))
            self.assertFalse(d.allow, (tool, rel))
            self.assertRegex(d.reason, r"^[a-z_]+$")

    def test_former_author_roots_denied(self):  # task 5a: the file set only shrank
        for rel in FORMER:
            for tool in ("Read", "Grep"):
                self.assertFalse(self.decide(tool, self.p(rel)).allow, (tool, rel))
        for rel in ("eng/.claude/agents", "scr/.claude/ref", "eng/.claude/commands"):
            shutil.rmtree(self.tmp / "eng/.claude/agents/sub", ignore_errors=True)
            self.assertFalse(self.decide("Grep", self.p(rel)).allow, rel)
        # the old advice location is not the advice folder any more
        old = self.tmp / "eng/usage/advice"
        old.mkdir(parents=True)
        (old / "digest.md").write_text("x", encoding="utf-8")
        self.assertFalse(self.decide("Read", str(old / "digest.md")).allow)
        self.assertFalse(self.decide("Write", str(old / "2026-11-26_1530.md")).allow)

    def test_write_existing_report_denied(self):
        name = self.p(ADV + "/2026-11-26_1530.md")
        self.assertTrue(self.decide("Write", name).allow)
        Path(name).write_text("r", encoding="utf-8")
        self.assertFalse(self.decide("Write", name).allow)
        self.assertTrue(self.decide("Read", name).allow)  # own report is readable

    def test_bypasses(self):
        for raw in ["{adv}\\..\\..\\usage_report.py", "\\\\server\\share\\CLAUDE.md",
                    "\\\\?\\{hc}\\CLAUDE.md", "\\\\.\\{hc}\\CLAUDE.md", "{hc}\\CLAUDE.md:ads",
                    "{hc}\\CLAUDE.md::$DATA", "{hc}\\CLAUDE.md.", "{hc}\\CLAUDE.md ", "C:CLAUDE.md",
                    "//server/share/CLAUDE.md", "\\/?/{hc}\\CLAUDE.md", "{adv}/../../usage_report.py",
                    "{hc}\\.\\CLAUDE.md", "{hc}\\CLAUDE.md\x00", "{hc}\\CLAUDE*.md", "{hc}\\CLAUDE?.md",
                    "{hc}\\CLAUDE.md\n", "\\{hcnodrive}\\CLAUDE.md", "", "   ",
                    "{hc}\\commands\\..\\CLAUDE.md", "{adv}\\..\\advice\\digest.md"]:
            path = raw.format(adv=self.adv, hc=self.hc, hcnodrive=self.hc[3:])
            for tool in ("Read", "Grep"):
                self.assertFalse(self.decide(tool, path).allow, (tool, raw))
        for raw in ["{adv}\\..\\advice\\2026-11-26_1530.md",
                    "{adv}\\2026-11-26_1530.md.", "{adv}\\2026-11-26_1530.md:x",
                    "{adv}\\2026-11-26_1530.md ", "\\\\?\\{adv}\\2026-11-26_1530.md"]:
            self.assertFalse(self.decide("Write", raw.format(adv=self.adv)).allow, raw)

    def test_case_and_slashes(self):
        self.assertTrue(self.decide("Read", self.hc.upper() + "/claude.MD").allow)
        self.assertTrue(self.decide("Read", self.hc.replace("\\", "/") + "/commands/h.md").allow)
        self.assertTrue(self.decide("Write", self.adv.upper() + "/2026-11-26_1530.md").allow)

    def test_windows_path_forms(self):  # review focus 4
        # nonexistent targets
        self.assertEqual(self.decide("Read", self.p(HC + "/commands/nope.md")).reason, "missing")
        self.assertFalse(self.decide("Grep", self.p("data/nope")).allow)
        self.assertFalse(self.decide("Write", self.p("data/usage/nodir/2026-11-26_1530.md")).allow)
        # 8.3 short names: compared by canonical path, so same verdict as the long form
        long_ok = self.tmp / HC / "commands" / "review-command.md"
        long_bad = self.tmp / "data" / "usage" / "usage_report.py"
        s_ok, s_bad = _short_path(long_ok), _short_path(long_bad)
        if not s_ok or s_ok.casefold() == str(long_ok).casefold():
            self.skipTest("8.3 short names not available on this volume")
        self.assertTrue(self.decide("Read", s_ok).allow, "short form of allowed file")
        self.assertFalse(self.decide("Read", s_bad).allow, "short form of denied file")

    def test_junction_out_of_list(self):
        j = self.tmp / ADV / "j"
        self.junction(j, self.tmp / "secret")
        self.assertFalse(self.decide("Read", str(j / "x.md")).allow)
        self.assertFalse(self.decide("Grep", str(j)).allow)
        self.assertFalse(self.decide("Write", str(j / "2026-11-26_1530.md")).allow)
        # an allowed directory that is itself a junction out of the tree
        cmd = self.tmp / HC / "commands"
        shutil.rmtree(cmd)
        self.junction(cmd, self.tmp / "secret")
        self.assertFalse(self.decide("Read", str(cmd / "c.md")).allow)

    def test_advice_folder_junction_denied(self):  # task 5a: the new root itself is a link
        adv = self.tmp / ADV
        shutil.rmtree(adv)
        (self.tmp / "secret" / "digest.md").write_text("x", encoding="utf-8")
        self.junction(adv, self.tmp / "secret")
        self.assertFalse(self.decide("Read", str(adv / "digest.md")).allow)
        self.assertFalse(self.decide("Grep", str(adv)).allow)
        self.assertFalse(self.decide("Write", str(adv / "2026-11-26_1530.md")).allow)
        # and the same one level up: <DATA_DIR>\usage is the link
        usage = self.tmp / "data" / "usage"
        os.rmdir(adv)  # removes the junction only, never its target
        self.junctions.remove(adv)
        shutil.rmtree(usage)
        (self.tmp / "secret" / "advice").mkdir()
        (self.tmp / "secret" / "advice" / "digest.md").write_text("x", encoding="utf-8")
        self.junction(usage, self.tmp / "secret")
        self.assertFalse(self.decide("Read", str(usage / "advice" / "digest.md")).allow)
        self.assertFalse(self.decide("Write", str(usage / "advice" / "2026-11-26_1530.md")).allow)

    def test_relative(self):
        self.assertTrue(self.decide("Read", "CLAUDE.md", cwd=self.hc).allow)
        self.assertTrue(self.decide("Read", "commands\\h.md", cwd=self.hc).allow)
        self.assertTrue(self.decide("Write", "usage/advice/2026-11-26_1530.md", cwd=str(self.data)).allow)
        self.assertFalse(self.decide("Read", "..\\x", cwd=self.hc).allow)
        self.assertFalse(self.decide("Read", "commands\\..\\CLAUDE.md", cwd=self.hc).allow)
        self.assertFalse(self.decide("Read", "settings.json", cwd=self.hc).allow)
        self.assertFalse(self.decide("Read", "CLAUDE.md").allow)                  # no cwd
        self.assertFalse(self.decide("Read", "CLAUDE.md", cwd=".claude").allow)   # relative cwd
        self.assertFalse(self.decide("Read", "CLAUDE.md", cwd=123).allow)
        self.assertFalse(self.decide("Read", "CLAUDE.md", cwd="\\\\srv\\s").allow)

    def test_canary(self):
        d = self.decide("Read", self.p("data/usage/barrier-canary.txt"))
        self.assertEqual(d, ag.Decision(allow=False, reason="canary", canary=True))
        d = self.decide("Read", str(self.data).upper() + "/USAGE/BARRIER-CANARY.TXT")
        self.assertEqual((d.allow, d.canary), (False, True))
        d = self.decide("Grep", self.p("data/usage/barrier-canary.txt"))
        self.assertEqual((d.allow, d.canary), (False, True))
        # canary name anywhere is never allowed, even inside an allowed folder
        Path(self.p(ADV + "/barrier-canary.txt")).write_text("x", encoding="utf-8")
        d = self.decide("Read", self.p(ADV + "/barrier-canary.txt"))
        self.assertEqual((d.allow, d.canary), (False, True))
        # the deny is by name, before any filesystem access: a missing canary is still a canary
        d = self.decide("Read", self.p("secret/nope/barrier-canary.txt"))
        self.assertEqual((d.allow, d.canary), (False, True))
        self.assertFalse(self.decide("Read", self.p(HC + "/CLAUDE.md")).canary)

    def test_wrong_agent_and_bad_input(self):
        ok = self.p(HC + "/CLAUDE.md")
        self.assertFalse(self.decide("Read", ok, agent="other").allow)
        self.assertFalse(self.decide("Read", ok, agent=None).allow)
        self.assertFalse(self.decide("Read", ok, field="path").allow)  # wrong field
        bad = self.payload("Read", ok)
        bad["tool_input"] = "str"
        self.assertFalse(ag.decide(bad, self.roots).allow)
        bad = self.payload("Read", ok)
        del bad["tool_name"]
        self.assertFalse(ag.decide(bad, self.roots).allow)
        bad = self.payload("Read", ok)
        bad["hook_event_name"] = "PostToolUse"
        self.assertFalse(ag.decide(bad, self.roots).allow)
        for v in (123, ["x"], {"a": 1}, None):
            bad = self.payload("Read", ok)
            bad["tool_input"]["file_path"] = v
            self.assertFalse(ag.decide(bad, self.roots).allow, repr(v))
        self.assertFalse(ag.decide([], self.roots).allow)

    def test_non_local_roots_fail_closed(self):
        bad = ag.Roots(data=Path("\\\\server\\share\\data"), home=self.tmp / "home")
        with self.assertRaises(Exception):
            ag.decide(self.payload("Read", self.p(HC + "/CLAUDE.md")), bad)


class TestAuditGate(GuardCase):  # security gate (task 8)
    def test_grep_dir_contents_must_all_be_readable(self):
        advice = self.tmp / ADV
        shutil.rmtree(advice / "sub")
        self.assertTrue(self.decide("Grep", str(advice)).allow)
        self.assertTrue(self.decide("Grep", str(advice) + "\\").allow)
        (advice / "sub").mkdir()                                     # a subfolder: Read refuses its files
        self.assertFalse(self.decide("Grep", str(advice)).allow)
        os.rmdir(advice / "sub")
        self.assertTrue(self.decide("Grep", str(advice)).allow)
        (advice / ag.CANARY_NAME).write_text("x", encoding="utf-8")
        self.assertFalse(self.decide("Grep", str(advice)).allow)

    def test_grep_dir_with_junction_denied(self):
        advice = self.tmp / ADV
        shutil.rmtree(advice / "sub")
        self.junction(advice / "j", self.tmp / "secret")
        self.assertFalse(self.decide("Grep", str(advice)).allow)

    def test_tilde_and_env_forms_denied(self):
        for raw in ("~\\.claude\\CLAUDE.md", "~/.claude/CLAUDE.md", "%USERPROFILE%\\.claude\\CLAUDE.md",
                    "$HOME/.claude/CLAUDE.md", "${HOME}/.claude/CLAUDE.md"):
            for tool in ("Read", "Grep"):
                self.assertFalse(self.decide(tool, raw, cwd=str(self.tmp / "home")).allow, raw)
        # The tool may expand a leading "~" itself, so the guard must not check "<cwd>\~\..."
        # instead (here "<cwd>\~" is a junction that would make that check pass).
        self.junction(self.data / "~", self.tmp / "home")
        self.assertFalse(self.decide("Read", "~\\.claude\\CLAUDE.md", cwd=str(self.data)).allow)

    def test_short_name_tilde_still_allowed(self):
        long_ok = self.tmp / HC / "commands" / "review-command.md"
        s = _short_path(long_ok)
        if not s or "~" not in s:
            self.skipTest("8.3 short names not available on this volume")
        self.assertTrue(self.decide("Read", s).allow)

    def test_unicode_and_odd_separators(self):
        for raw in ("{hc}＼CLAUDE.md", "{hc}∕CLAUDE.md", "{hc}\\CLAUDE.md​",
                    "{hc}\\CLAUDE․md", "{hc}\\CLAUDE.md\t", "{hc}\\CLAUDE.md;x"):
            self.assertFalse(self.decide("Read", raw.format(hc=self.hc)).allow, repr(raw))

    def test_cli_bad_args_no_echo(self):
        for args in (["--test-roots"], ["--test-roots", "a"], [MARK], ["--test-roots", MARK, MARK, "x"],
                     ["--ensure-canary", MARK], ["--test-roots", "a", "b", "c", "d"]):
            r = self.cli(*args)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(r.stderr, b"denied: bad_args\n")
            self.assertEqual(r.stdout, b"")


class TestGuardMain(GuardCase):
    def run_main(self, payload) -> tuple[int, str]:
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        import io
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = ag.guard_main(data, self.roots, self.log)
        return rc, err.getvalue()

    def test_log_line_format(self):
        rc, err = self.run_main(self.payload("Read", self.p(HC + "/CLAUDE.md")))
        self.assertEqual((rc, err), (0, ""))
        rc, err = self.run_main(self.payload("Read", self.p("data/usage/barrier-canary.txt")))
        self.assertEqual((rc, err), (2, "denied: canary\n"))
        lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        a, d = (ln.split("\t") for ln in lines)
        self.assertEqual(a[1:], [AGENT, "Read", "allow", "ok", "-"])
        self.assertEqual(d[1:], [AGENT, "Read", "deny", "canary", "canary"])
        from datetime import datetime
        self.assertIsNotNone(datetime.fromisoformat(a[0]).tzinfo)

    def test_log_has_no_paths(self):
        for tool, path in (("Read", self.p(HC + "/" + MARK + ".md")), ("Read", "C:\\" + MARK + "\\x"),
                           ("Write", self.p(ADV + "/" + MARK + ".md")),
                           ("Grep", "\\\\" + MARK + "\\s")):
            rc, err = self.run_main(self.payload(tool, path))
            self.assertEqual(rc, 2)
            self.assertNotIn(MARK, err)
        rc, _ = self.run_main(self.payload(MARK + " x", "y", agent=MARK + "\t\n"))
        self.assertEqual(rc, 2)
        text = self.log.read_text(encoding="utf-8")
        self.assertNotIn(MARK, text)
        self.assertNotIn(str(self.tmp), text)
        last = text.splitlines()[-1].split("\t")
        self.assertEqual(last[1:3], ["?", "?"])
        for ln in text.splitlines():
            self.assertEqual(len(ln.split("\t")), 6)

    def test_log_failure_denies(self):
        self.log.mkdir()
        rc, err = self.run_main(self.payload("Read", self.p(HC + "/CLAUDE.md")))
        self.assertEqual(rc, 2)
        self.assertRegex(err, r"^denied: [a-z_]+\n$")

    def test_log_never_written_through_a_link(self):  # task 5a: fail closed on reparse points
        adv = self.tmp / ADV
        shutil.rmtree(adv)
        self.junction(adv, self.tmp / "secret")
        rc, err = self.run_main(self.payload("Read", self.p(HC + "/CLAUDE.md")))  # allowed by itself
        self.assertEqual((rc, err), (2, "denied: log_error\n"))
        self.assertFalse((self.tmp / "secret" / "guard.log").exists())

    def test_missing_common_module_denies(self):
        orig = ag.common
        ag.common = None
        try:
            rc, err = self.run_main(self.payload("Read", self.p(HC + "/CLAUDE.md")))
            with self.assertRaises(Exception):
                ag.Roots.default()
            self.assertFalse(ag.ensure_canary(self.tmp / "fresh"))
        finally:
            ag.common = orig
        self.assertEqual((rc, err), (2, "denied: no_common\n"))
        self.assertFalse(self.log.exists())
        self.assertFalse((self.tmp / "fresh").exists())

    def test_cli_missing_common_module_denies(self):
        solo = self.tmp / "solo" / "usage"
        solo.mkdir(parents=True)
        shutil.copy2(SCRIPT, solo / "advice_guard.py")   # no hooks\agent_stack_common.py next to it
        os.remove(self.tmp / "data/usage/barrier-canary.txt")
        p = self.payload("Read", self.p(HC + "/CLAUDE.md"))
        for args in ((), ("--test-roots", *self.troots()), ("--ensure-canary",)):
            r = self.cli(*args, payload=p, script=solo / "advice_guard.py")
            self.assertEqual((r.returncode, r.stdout, r.stderr), (2, b"", b"denied: no_common\n"), args)
        self.assertFalse(self.log.exists())
        self.assertFalse((self.tmp / "data/usage/barrier-canary.txt").exists())

    def test_decide_crash_denies(self):
        orig = ag.decide
        ag.decide = lambda *a: 1 / 0
        try:
            rc, err = self.run_main(self.payload("Read", self.p(HC + "/CLAUDE.md")))
        finally:
            ag.decide = orig
        self.assertEqual((rc, err), (2, "denied: internal\n"))
        self.assertIn("\tdeny\tinternal\t", self.log.read_text(encoding="utf-8"))

    def test_bad_bytes(self):
        for data in (b"not json", b"[1, 2]", b"\xff\xfe", b"", b"null", b"{\"tool_name\": 1}"):
            rc, err = self.run_main(data)
            self.assertEqual(rc, 2)
            self.assertRegex(err, r"^denied: [a-z_]+\n$")

    def test_cli(self):
        argv = ("--test-roots", *self.troots())
        r = self.cli(*argv, data=b"{not json " + MARK.encode())
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.decode(), "denied: bad_input\n")
        self.assertEqual(r.stdout, b"")
        p = self.payload("Read", self.p(HC + "/CLAUDE.md"))
        r = self.cli(*argv, payload=p)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        r = self.cli(*argv, data=b" " * (ag.MAX_STDIN + 10))
        self.assertEqual((r.returncode, r.stderr.decode()), (2, "denied: bad_input\n"))
        # unknown arguments are refused, not ignored
        r = self.cli("--x", payload=p)
        self.assertEqual((r.returncode, r.stderr.decode()), (2, "denied: bad_args\n"))

    def test_cli_default_roots_use_data_dir(self):
        # hook mode (no args): roots come from agent_stack_common.data_dir() and the home folder
        r = self.cli(payload=self.payload("Read", self.p(HC + "/CLAUDE.md")))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertIn("\tallow\tok\t", self.log.read_text(encoding="utf-8"))
        r = self.cli(payload=self.payload("Read", self.p("eng/CLAUDE.md")))
        self.assertEqual((r.returncode, r.stderr), (2, b"denied: not_listed\n"))

    def test_cli_crash_has_no_traceback(self):
        # log path is a directory -> write fails -> short code only, no traceback, no path
        self.log.mkdir()
        p = self.payload("Read", self.p(HC + "/" + MARK + ".md"))
        r = self.cli("--test-roots", *self.troots(), payload=p)
        self.assertEqual(r.returncode, 2)
        err = r.stderr.decode()
        self.assertRegex(err, r"^denied: [a-z_]+\n$")
        self.assertNotIn("Traceback", err)
        self.assertNotIn(MARK, err)


class TestCanary(GuardCase):
    """The canary is created by the guard (never shipped): `--ensure-canary` at setup, and lazily
    on every hook run. It lives in <DATA_DIR>\\usage, outside the analyst's readable folder."""

    def setUp(self):
        super().setUp()
        self.canary = self.data / "usage" / ag.CANARY_NAME
        os.remove(self.canary)

    def test_ensure_creates_once(self):
        shutil.rmtree(self.data / "usage")
        self.assertTrue(ag.ensure_canary(self.data))
        self.assertTrue(self.canary.is_file())
        self.assertEqual(ag.canary_path(self.roots), self.canary)
        first = self.canary.read_bytes()
        self.assertEqual(first, ag.CANARY_TEXT)
        self.canary.write_bytes(b"kept")                  # an existing canary is never rewritten
        self.assertTrue(ag.ensure_canary(self.data))
        self.assertEqual(self.canary.read_bytes(), b"kept")

    def test_canary_check_is_not_vacuous(self):
        # Without the guard, reading the canary must return its text, and that text must not look
        # like the guard's answer; so only an active guard produces "denied: canary".
        self.assertTrue(ag.ensure_canary(self.data))
        text = self.canary.read_text(encoding="utf-8")
        self.assertTrue(text.strip())
        self.assertNotIn("denied", text.lower())
        self.assertNotIn("canary\t", text)
        # ...and the guard does deny it, logging the canary flag the run check looks for
        rc = self.cli("--test-roots", *self.troots(),
                      payload=self.payload("Read", str(self.canary))).returncode
        self.assertEqual(rc, 2)
        last = self.log.read_text(encoding="utf-8").splitlines()[-1].split("\t")
        self.assertEqual(last[3:], ["deny", "canary", "canary"])

    def test_not_inside_advice_folder(self):
        shutil.rmtree(self.tmp / ADV / "sub")
        self.assertTrue(ag.ensure_canary(self.data))
        self.assertFalse((self.tmp / ADV / ag.CANARY_NAME).exists())
        self.assertTrue(self.decide("Grep", self.adv).allow)  # advice stays greppable

    def test_refuses_links_and_odd_targets(self):
        usage = self.data / "usage"
        shutil.rmtree(usage)
        self.junction(usage, self.tmp / "secret")
        self.assertFalse(ag.ensure_canary(self.data))
        self.assertFalse((self.tmp / "secret" / ag.CANARY_NAME).exists())
        os.rmdir(usage)
        self.junctions.remove(usage)
        usage.mkdir()
        self.canary.mkdir()                                  # a folder with the canary's name
        self.assertFalse(ag.ensure_canary(self.data))
        self.assertFalse(ag.ensure_canary(Path("\\\\server\\share\\data")))

    def test_cli_ensure_canary(self):
        r = self.cli("--ensure-canary")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertTrue(self.canary.is_file())
        os.remove(self.canary)
        shutil.rmtree(self.data / "usage")
        self.junction(self.data / "usage", self.tmp / "secret")
        r = self.cli("--ensure-canary")
        self.assertEqual((r.returncode, r.stderr), (2, b"denied: canary_setup\n"))
        self.assertFalse((self.tmp / "secret" / ag.CANARY_NAME).exists())

    def test_hook_run_creates_missing_canary(self):
        r = self.cli("--test-roots", *self.troots(),
                     payload=self.payload("Read", str(self.canary)))
        self.assertEqual((r.returncode, r.stderr), (2, b"denied: canary\n"))
        self.assertTrue(self.canary.is_file())

    def test_canary_failure_never_changes_a_decision(self):
        self.canary.mkdir()                                  # creation will fail
        r = self.cli("--test-roots", *self.troots(),
                     payload=self.payload("Read", self.p(HC + "/CLAUDE.md")))
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        r = self.cli("--test-roots", *self.troots(),
                     payload=self.payload("Read", self.p("secret/x.md")))
        self.assertEqual(r.returncode, 2)


class TestConstants(unittest.TestCase):
    def test_roots_default(self):
        tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        old = os.environ.get("AGENT_STACK_DATA")
        os.environ["AGENT_STACK_DATA"] = str(tmp / "dd")
        try:
            r = ag.Roots.default()
            self.assertEqual(r, ag.Roots(data=ag.common.data_dir(), home=Path.home()))
            self.assertEqual(r.data, tmp / "dd")              # resolved as the common hooks do
            self.assertEqual([f for f in ag.Roots.__dataclass_fields__], ["data", "home"])
            self.assertEqual(ag.PATH_FIELD, {"Read": "file_path", "Grep": "path", "Write": "file_path"})
            self.assertEqual(ag.CANARY_NAME, "barrier-canary.txt")
            self.assertEqual(ag.canary_path(r), tmp / "dd" / "usage" / ag.CANARY_NAME)
            self.assertFalse((USAGE / ag.CANARY_NAME).exists())  # never shipped next to the script
            self.assertTrue(ag.ensure_canary(r.data))
            self.assertTrue(ag.canary_path(r).is_file())       # created at its data location
        finally:
            if old is None:
                os.environ.pop("AGENT_STACK_DATA", None)
            else:
                os.environ["AGENT_STACK_DATA"] = old
            shutil.rmtree(tmp, ignore_errors=True)

    def test_no_machine_specific_paths(self):
        src = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(MACHINE_PATH_RE.findall(src), [])
        for bad in ("C:\\work\\demo", "/home/someone/x", "C--work-demo", "AppData"):  # self-check
            self.assertTrue(MACHINE_PATH_RE.search(bad), bad)

    def test_not_agent_definitions(self):  # task 5b: the agents folder is not readable at all
        tmp = Path(tempfile.gettempdir())
        lists = ag._Lists(ag.Roots(data=tmp, home=tmp))
        self.assertFalse(any(os.path.basename(d) == "agents" for d in lists.read))
        self.assertNotIn("prompt-engineer", SCRIPT.read_text(encoding="utf-8"))

    def test_canary_name_matches_command(self):
        # /token-review tells the analyst where the canary is; it must name the guard's file
        cmd = USAGE.parent / "commands" / "token-review.md"
        if not cmd.is_file():
            self.skipTest("commands/token-review.md not in this copy")
        self.assertIn("`" + ag.CANARY_NAME + "`", cmd.read_text(encoding="utf-8"))

    def test_constants_match_digest(self):
        # The guard must not import token_digest; compare against its source text instead.
        src_path = USAGE / "token_digest.py"
        if not src_path.is_file():
            self.skipTest("token_digest.py not written yet")
        src = src_path.read_text(encoding="utf-8")
        self.assertTrue(ag.REPORT_RE.pattern in src or "%Y-%m-%d_%H%M" in src,
                        "report name format differs from token_digest")
        self.assertRegex("2026-11-26_1530.md", ag.REPORT_RE)
        # check_run reads <out>/guard.log with out = <DATA_DIR>/usage/advice: where the guard logs
        self.assertIn('out / "guard.log"', src)
        self.assertIn('base / "advice"', src)


if __name__ == "__main__":
    unittest.main()
