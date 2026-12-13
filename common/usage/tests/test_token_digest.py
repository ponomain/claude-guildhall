"""Tests for token_digest.py. Only synthetic transcripts in temp folders."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "token_digest.py"
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import token_digest as td  # noqa: E402
from test_usage_report import (  # noqa: E402
    asst, tool_result, user_text, write_jsonl, build_session, build_fork, make_dir_link, MARK, SID,
    FORK, CWD, PROJ, OTHER_CWD, OTHER_PROJ)
import usage_report as ur  # noqa: E402

sys.path.insert(0, str(HERE.parent.parent / "hooks" / "tests"))
from _isolation import isolated_env  # noqa: E402

F = "FAKE" * 8
OTHER = td.OTHER
NOW = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)

CASES = [  # (command, shell, expected skeleton)
    ("python -m pytest tests/test_a.py -q", "bash", "python -m pytest <path> -q"),
    ("HF_TOKEN=hf_" + F + " python x.py", "bash", "python <path>"),
    ("$env:HF_TOKEN='hf_" + F + "'; python -m pip list", "powershell", "python -m pip list"),
    ("pip install --index-url=https://u:" + MARK + "@h/ -rreq.txt", "bash",
     "pip install --index-url -r"),
    ("ls -la", "bash", "ls -l"),
    ("python -c \"import os; print('" + MARK + "')\"", "bash", "python -c <code>"),
    ("git push --force origin main", "bash", "git push --force <arg> <arg>"),
    ("echo \"abc", "bash", OTHER),
    ("weirdtool --x 1", "bash", OTHER),
    ("echo $(cat " + MARK + ")", "bash", OTHER),
    # one case per further rule
    ("git status && git diff --stat", "bash", "git status && git diff --stat"),
    ("git status || ls", "bash", "git status || ls"),
    ("ls ; pwd", "bash", "ls ; pwd"),
    ("git log --oneline | head -n 5", "bash", "git log --oneline | head -n <val>"),
    ("git " + MARK + " x", "bash", "git <arg> <arg>"),                 # unknown subcommand
    ("python -m " + MARK + "mod", "bash", "python -m <module>"),      # unknown module
    ("git log --" + MARK + " x", "bash", "git log <opt> <arg>"),       # unknown option
    ("git log --a=b=" + MARK, "bash", "git log <opt>"),
    ("ls -Z" + MARK, "bash", "ls <opt>"),                               # -Z not in ls list
    ("ls -la" + MARK, "bash", "ls -l"),                                  # glued short value
    ("FOO=1 BAR='" + MARK + "' git status", "bash", "git status"),
    ("$x = '" + MARK + "'; git status", "powershell", "git status"),
    ("$env:A='" + MARK + "'", "powershell", OTHER),                   # nothing left
    ("echo " + MARK + " > out.txt", "bash", "echo <arg> > <path>"),
    ("python x.py 2>&1 >> log.txt", "bash", "python <path> 2>&1 > <path>"),
    ("cat < in.txt", "bash", "cat > <path>"),
    ("echo '" + MARK + "' \"" + MARK + "\"", "bash", "echo <str> <str>"),
    ("echo `whoami`", "bash", OTHER),
    ("Get-ChildItem -Path x { $_ }", "powershell", OTHER),
    ("ls C:\\" + MARK + " ~/" + MARK + " a.txt plain", "bash",
     "ls <path> <path> <path> <arg>"),
    ("git status \u201c" + MARK + "\u201d", "bash", OTHER),            # unicode quotes
    ("python --% -c " + MARK, "powershell", OTHER),                    # stop-parsing token
    ("cmd /c " + MARK, "bash", OTHER),
    ("& \"C:\\Py\\python.exe\" -m pip list", "powershell", "python -m pip list"),
    ("Get-Content -Path " + MARK + ".txt -Tail 5", "powershell",
     "Get-Content -Path <val> -Tail <val>"),
    ("get-content -path:" + MARK, "powershell", "Get-Content -Path"),
    ("python -m pytest -k slow", "bash", "python -m pytest -k <val>"),
    ("git status # " + MARK, "bash", "git status"),
    ("python x.py --" + MARK + "=1 -v", "bash", "python <path> <opt> <opt>"),  # script args
    ("echo a & echo b", "bash", OTHER),
    ("git status\ngit diff", "bash", "git status ; git diff"),
    # -c is code only for interpreters
    ("tail -c 100 log.txt", "bash", "tail -c <val> <path>"),
    ("head -c 64 a.txt", "bash", "head -c <val> <path>"),
    ("wc -c a.txt", "bash", "wc -c <path>"),
    ("grep -c foo a.txt", "bash", "grep -c <arg> <path>"),
    ("pip install -c cons.txt x", "bash", "pip install -c <val> <arg>"),
    ("tail -c" + MARK, "bash", "tail -c"),
    ("python3 -c " + MARK, "bash", "python3 -c <code>"),
    ("python -I -c " + MARK, "bash", "python -I -c <code>"),
]


class TestSkeleton(unittest.TestCase):
    def test_cases(self):
        for cmd, sh, exp in CASES:
            self.assertEqual(td.skeleton(cmd, sh), exp, cmd)

    def test_heredoc_and_herestring_dropped(self):
        s1 = td.skeleton("cat > f.py <<'EOF'\n" + MARK + "\nEOF\npython f.py", "bash")
        s2 = td.skeleton("@'\n" + MARK + "\n'@ | Set-Content x.txt", "powershell")
        for s in (s1, s2):
            self.assertNotIn(MARK, s)
            self.assertNotEqual(s, "")
        self.assertEqual(s1, "cat > <path> ; python <path>")
        s3 = td.skeleton("cat <<-EOF > a.txt\n\t" + MARK + "\n\tEOF", "bash")
        self.assertEqual(s3, "cat > <path>")
        s4 = td.skeleton("cat <<EOF\n" + MARK + " never closed", "bash")
        self.assertEqual(s4, "cat")
        s5 = td.skeleton("$t = @\"\n" + MARK + "\n\"@; git status", "powershell")
        self.assertEqual(s5, "git status")

    def test_windows_quoted_program(self):          # review focus 1
        s = td.skeleton('"C:\\Program Files\\Py\\python.exe" -I -m unittest discover -s tests -v',
                        "powershell")
        self.assertTrue(s.startswith("python -I -m unittest"), s)
        s = td.skeleton('git commit -m "a && ' + MARK + '; b | c"', "bash")
        self.assertNotIn(MARK, s)
        self.assertEqual(s.count("&&"), 0)
        s = td.skeleton("'C:\\Program Files\\Git\\bin\\git.EXE' status", "powershell")
        self.assertEqual(s, "git status")

    def test_no_leak_any_case(self):
        for cmd, sh, _ in CASES:
            s = td.skeleton(cmd, sh)
            self.assertNotIn(MARK, s)
            self.assertNotIn(F, s)

    def test_never_raises(self):
        for junk in ("", "   ", "\x00", "'", "\"", "\\", "`", "@'", "<<", ">", "|", "&&",
                     "-", "--", "=", "$", "${", "a" * 10000):
            for sh in ("bash", "powershell"):
                self.assertIsInstance(td.skeleton(junk, sh), str)
        self.assertEqual(td.skeleton("git status", "zsh"), OTHER)

    def test_pytest_target(self):
        self.assertTrue(td.pytest_target("python -m pytest <path> -q"))
        self.assertFalse(td.pytest_target("python -m pytest -q"))
        self.assertFalse(td.pytest_target(td.skeleton("python -m pytest -k slow", "bash")))
        self.assertIsNone(td.pytest_target("git status"))
        self.assertIsNone(td.pytest_target(OTHER))
        self.assertTrue(td.pytest_target(td.skeleton("pytest tests/x.py::test_a", "bash")))
        self.assertFalse(td.pytest_target(td.skeleton("pytest -q > log.txt", "bash")))


class TestMask(unittest.TestCase):
    def test_mask(self):
        for secret in ("hf_" + F, "sk-ant-api03-" + F, "ghp_" + F, "github_pat_" + F,
                       "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc123DEF456",
                       "QWxhZGRpbjpvcGVuIHNlc2FtZQ==", "0123456789abcdef" * 3):
            out = td.mask("x " + secret + " y")
            self.assertNotIn(secret, out)
            self.assertIn(td.MASK, out)
        for ok in ("token-review-implementation-plan.md", "523b07bc-0631-4741-bcad-d12133ddb96f",
                   "claude-sonnet-4-5-20250929"):
            self.assertEqual(td.mask(ok), ok)
        lab = "advice/2026-11-26_1530.md"
        self.assertEqual(td.mask(lab, frozenset({lab})), lab)
        self.assertNotIn("hf_" + F, td.mask("hf_" + F, frozenset({"hf_" + F})))

    def test_mask_more_prefixes_and_context(self):
        for secret in ("glpat-" + F, "xoxb-" + F, "AKIA" + "ABCDEFGH12345678", "AIza" + F,
                       "gho_" + F):
            self.assertNotIn(secret, td.mask("[" + secret + "]"))
        self.assertEqual(td.mask("Русский текст, 123 456."), "Русский текст, 123 456.")
        # a safe label protects only itself, not a longer run around it
        lab = "advice/2026-11-26_1530.md"
        self.assertIn(td.MASK, td.mask("Zz9" + lab, frozenset({lab})))


# ---------------------------------------------------------------- task 5 helpers

def local(y, m, d, hh=0, mm=0, ss=0):
    return datetime(y, m, d, hh, mm, ss).astimezone()


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def err_result(tid, ts):
    r = tool_result(tid, ts, 100)
    r["message"]["content"][0]["is_error"] = True
    return r


def untimed_asst(mid):
    r = asst(mid, "x")
    del r["timestamp"]
    return r


def bash(tid, cmd):
    return (tid, "Bash", {"command": cmd})


def read(tid, path, offset=None, limit=None):
    inp = {"file_path": path}
    if offset is not None:
        inp["offset"] = offset
    if limit is not None:
        inp["limit"] = limit
    return (tid, "Read", inp)


def stamp_cwd(folder: Path, cwd: str = CWD):
    """Give every main transcript of `folder` a working folder (as Claude Code records one), so the
    exclude check can decide; a transcript without any cwd is skipped (fail closed)."""
    for p in Path(folder).glob("*.jsonl"):
        if '"cwd"' not in p.read_text(encoding="utf-8", errors="replace"):
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps({"type": "system", "subtype": "info", "cwd": cwd}) + "\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.projects = self.home / ".claude" / "projects"
        self.dd = self.tmp / "data"
        env = mock.patch.dict(os.environ, isolated_env(self.tmp, self.dd))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AGENT_STACK_LOG", None)  # restored by env.stop
        # hard guard: never touch the real profile or data folder
        self.assertEqual(Path.home(), self.home)
        self.assertEqual(ur.projects_dir(), self.projects)
        self.assertEqual(ur.default_out(), self.dd / "usage")
        self.root = self.projects / PROJ
        self.out = self.tmp / "advice"
        self.root.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sel(self, arg="all"):
        return td.select(td.load_sessions(self.root), td.parse_period(arg, NOW, None))

    def ncalls(self, sel):
        return sum(len(p.calls) for p in sel.parts)


class TestPeriod(unittest.TestCase):
    def test_days_and_mark(self):
        now = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)
        self.assertEqual(td.parse_period("3d", now, None).start, now - timedelta(hours=72))
        self.assertEqual(td.parse_period(None, now, None).start, now - timedelta(days=7))
        m = now - timedelta(days=2)
        p = td.parse_period(None, now, m)
        self.assertEqual((p.kind, p.start, p.end), ("mark", m, now))
        self.assertEqual(td.parse_period("3650d", now, None).kind, "days")

    def test_range_local_inclusive(self):
        p = td.parse_period("2026-11-20..2026-11-21", NOW, None)
        self.assertEqual(p.start, datetime(2026, 11, 20).astimezone())
        self.assertEqual(p.end, datetime(2026, 11, 22).astimezone())
        self.assertEqual(p.kind, "range")

    def test_last_all(self):
        self.assertEqual(td.parse_period("last", NOW, None).kind, "last")
        p = td.parse_period("all", NOW, None)
        self.assertEqual((p.kind, p.start, p.end), ("all", None, None))

    def test_bad_period(self):
        for a in ("7", "0d", "3651d", "2026-11-22..2026-11-20", "lastt", "2026-13-01..2026-13-02",
                  "all; rm x", " 3d", "3D", "\uff13d"):
            with self.assertRaises(td.DigestError) as c:
                td.parse_period(a, NOW, None)
            self.assertEqual(c.exception.code, "bad_period")
        with self.assertRaises(td.DigestError) as c:
            td.parse_period("all; rm x", NOW, None)
        self.assertNotIn("rm x", c.exception.hint)   # the user's argument is not echoed


class TestScan(Base):
    def test_boundary_half_open(self):            # review focus 3
        write_jsonl(self.root / (SID + ".jsonl"), [
            asst("b0", iso(local(2026, 11, 19, 23, 59, 59))),
            asst("b1", iso(local(2026, 11, 20))),
            asst("b2", iso(local(2026, 11, 21, 23, 59, 59))),
            asst("b3", iso(local(2026, 11, 22)))])
        self.assertEqual(self.ncalls(self.sel("2026-11-20..2026-11-21")), 2)

    def test_calls_split_by_timestamp(self):     # session 11-19..11-21, period 11-20 only
        write_jsonl(self.root / (SID + ".jsonl"), [
            asst("d19", iso(local(2026, 11, 19, 12)), tools=[bash("t19", "git status")]),
            asst("d20a", iso(local(2026, 11, 20, 9)), tools=[bash("t20", "git diff")]),
            tool_result("t20", iso(local(2026, 11, 20, 9)), 10),
            asst("d20b", iso(local(2026, 11, 20, 18))),
            asst("d21", iso(local(2026, 11, 21, 12)))])
        sel = self.sel("2026-11-20..2026-11-20")
        self.assertEqual(sorted(c.mid for p in sel.parts for c in p.calls), ["d20a", "d20b"])
        self.assertEqual([t.tid for p in sel.parts for t in p.tools], ["t20"])
        self.assertEqual([r.tid for p in sel.parts for r in p.results], ["t20"])
        self.assertEqual(len(sel.sessions), 1)
        self.assertEqual(sel.earliest, local(2026, 11, 19, 12))

    def test_untimed_counted(self):
        write_jsonl(self.root / (SID + ".jsonl"), [
            asst("t1", "2026-11-20T10:00:00Z"), untimed_asst("t2")])
        sel = self.sel()
        self.assertEqual([c.mid for p in sel.parts for c in p.calls], ["t1"])
        self.assertEqual(sel.untimed, 1)

    def test_fork_not_double_counted(self):
        build_session(self.root)
        build_fork(self.root)
        sel = self.sel()
        mids = [c.mid for p in sel.parts for c in p.calls]
        self.assertEqual(len(mids), len(set(mids)))
        self.assertIn("m9", mids)
        # the fork's copy of the 10:06 compaction is not counted again
        comps = [c for p in sel.parts for c in p.compactions]
        self.assertEqual(len(comps), 2)

    def test_parts_labels_and_meta(self):
        build_session(self.root)
        [parts] = td.load_sessions(self.root)
        self.assertEqual([p.label for p in parts], ["main", "A1", "A2"])
        a1 = parts[1]
        self.assertEqual((a1.agent_type, a1.tag, a1.kind), ("local-ai-app-tech-lead", "alpha", "agent"))
        main = parts[0]
        self.assertEqual(sorted(c.mid for c in main.calls), ["m1", "m2", "m3"])  # no <synthetic>
        m1 = next(c for c in main.calls if c.mid == "m1")
        self.assertEqual(m1.vals, (10, 120, 1000, 5000))               # larger output wins
        bash_t = next(t for t in main.tools if t.name == "Bash")
        self.assertEqual(bash_t.skel, OTHER)
        self.assertIsNone(bash_t.file)
        grep_t = parts[1].tools[0]
        self.assertEqual((grep_t.name, grep_t.file, grep_t.skel), ("Grep", None, None))

    def test_last_skips_current(self):
        a, b = SID, "aaaaaaaa-2222-3333-4444-555555555555"
        write_jsonl(self.root / (a + ".jsonl"), [asst("x1", "2026-11-20T10:00:00Z")])
        write_jsonl(self.root / (b + ".jsonl"), [asst("x2", "2026-11-21T10:00:00Z")])
        os.utime(self.root / (a + ".jsonl"), (1_000_000, 1_000_000))
        self.assertEqual(td.resolve_last(self.root, b).session, a)
        self.assertEqual(td.resolve_last(self.root, a).session, b)
        p = td.resolve_last(self.root, "${CLAUDE_SESSION_ID}")
        self.assertEqual(p.session, a)            # b was modified last: skipped
        self.assertTrue(p.note)
        self.assertEqual(td.resolve_last(self.root, b).note, "")
        sel = td.select(td.load_sessions(self.root), td.resolve_last(self.root, b))
        self.assertEqual([c.mid for pp in sel.parts for c in pp.calls], ["x1"])

    def test_odd_records_survive(self):          # review focus 2
        p = self.root / (SID + ".jsonl")
        write_jsonl(p, [
            asst("o1", "2026-11-20T10:00:00Z", tools=[
                ("u1", "Read", {"__unparsedToolInput": {"file_path": MARK}}),
                ("u2", "Read", "строка " + MARK),
                ("u3", "Bash", {"command": ["list", MARK]}),
                ("u4", "Read", {"file_path": "C:\\a\\b.py", "offset": "5", "limit": True}),
                (["unhashable"], "Read", {"file_path": "C:\\a\\c.py"}),
                ("u5", {"name": MARK}, {})]),
            {"type": MARK, "timestamp": "2026-11-20T10:00:01Z", "message": {"content": MARK}},
            {"type": "assistant", "message": "not a dict"},
            {"type": "user", "timestamp": "2026-11-20T10:00:02Z",
             "message": {"content": [{"type": "tool_result", "tool_use_id": ["x"],
                                      "content": {"x": MARK}}, "junk"]}},
            ["not", "a", "dict"],
            {"type": "assistant", "timestamp": "not a time",
             "message": {"id": "o2", "model": 5, "usage": {"input_tokens": "x"}}},
        ])
        with open(p, "ab") as f:
            f.write(b'{"type":"assistant","timestamp":"2026-11-20T10:00:03Z","message":'
                    b'{"id":"o3","content":"\xff\xfe","usage":{"input_tokens":1}}}\n\xff\xfe\n')
        sessions = td.load_sessions(self.root)
        tools = [t for parts in sessions for pp in parts for t in pp.tools]
        u = {t.tid: t for t in tools}
        self.assertIsNone(u["u1"].file)
        self.assertIsNone(u["u2"].file)
        self.assertEqual(u["u3"].skel, None)
        self.assertEqual((u["u4"].file, u["u4"].offset, u["u4"].limit), ("a/b.py", None, None))
        self.assertEqual(u["u5"].name, "?")
        sel = td.select(sessions, td.parse_period("all", NOW, None))
        self.assertEqual(sorted(c.mid for pp in sel.parts for c in pp.calls), ["o1", "o3"])
        self.assertEqual(sel.untimed, 0)
        td.findings(sel)
        td.metrics(sel)

    def test_only_allowed_files(self):
        build_session(self.root)
        write_jsonl(self.root / "notes" / "x.jsonl", [asst("n1", "2026-11-20T10:00:00Z")])
        write_jsonl(self.root / SID / "other" / "agent-x.jsonl", [asst("n2", "2026-11-20T10:00:00Z")])
        write_jsonl(self.root / "not-a-session id!.jsonl", [asst("n3", "2026-11-20T10:00:00Z")])
        mids = {c.mid for parts in td.load_sessions(self.root) for pp in parts for c in pp.calls}
        self.assertFalse(mids & {"n1", "n2", "n3"})


class TestFindings(Base):
    def test_cache_rewrites(self):
        t0 = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
        write_jsonl(self.root / (SID + ".jsonl"), [
            asst("c1", iso(t0), inp=10, cw=30000, cr=10000),
            asst("c2", iso(t0 + timedelta(seconds=400)), model="claude-sonnet-4-5",
                 inp=0, cw=25000, cr=15000),
            asst("c3", iso(t0 + timedelta(seconds=500)), inp=0, cw=15000, cr=5000),
            {"type": "system", "subtype": "compact_boundary",
             "timestamp": iso(t0 + timedelta(seconds=600)),
             "compactMetadata": {"trigger": "auto", "preTokens": 170000}},
            asst("c4", iso(t0 + timedelta(seconds=700)), inp=0, cw=25000, cr=15000),
        ])
        f = td.findings(self.sel())
        r = f["cache_rewrites"]
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0][4], 400)
        self.assertTrue(r[0][5])
        self.assertEqual((r[0][2], r[0][3]), (40000, 25000))
        self.assertEqual(len(f["compactions"]), 1)
        self.assertEqual(f["compactions"][0][2:], ("auto", 170000))

    def test_metrics_keys_and_values(self):
        build_session(self.root)
        m = td.metrics(self.sel())
        self.assertEqual(set(m), {"main_share", "avg_ctx_main", "avg_ctx_agents", "eff_per_call",
                                  "cache_write_share", "rereads_per_100", "errors_per_100"})
        o = "claude-opus-5-5"  # main dialog: no split -> cache write at 1h
        main_eff = sum(td.eff(v, o, True) for v in ((10, 120, 1000, 5000),
                                                    (20, 200, 2000, 150000), (5, 10, 100, 1000)))
        total = (main_eff + td.eff((3, 300, 3000, 10000), o) + td.eff((3, 30, 300, 12000), o)
                 + td.eff((1, 10, 10, 100), "claude-sonnet-4-5"))   # unknown -> sonnet 5.5
        self.assertAlmostEqual(m["main_share"], main_eff / total)
        self.assertAlmostEqual(m["avg_ctx_main"], (6010 + 152020 + 1105) / 3)
        self.assertAlmostEqual(m["avg_ctx_agents"], (13003 + 12303 + 111) / 3)
        self.assertAlmostEqual(m["eff_per_call"], total / 6)
        self.assertAlmostEqual(m["cache_write_share"], 6410 / 184552)
        self.assertAlmostEqual(m["rereads_per_100"], 20.0)   # 1 extra read / 5 tool calls
        self.assertAlmostEqual(m["errors_per_100"], 0.0)

    def test_metrics_empty(self):
        m = td.metrics(td.Selection([], [], 0, None))
        self.assertTrue(all(v == 0 for v in m.values()))

    def test_rereads_ranges_pytest_errors(self):
        t = "2026-11-20T10:00:{:02d}Z".format
        cmd = "python -m pytest tests/x.py"
        write_jsonl(self.root / (SID + ".jsonl"), [
            asst("r1", t(1), tools=[read("a", "C:\\p\\f.py", 0, 50), read("b", "C:\\p\\f.py", 0, 50),
                                    read("c", "C:\\p\\f.py", 100, 50), read("d", "C:\\p\\g.py")]),
            asst("r2", t(2), tools=[bash("p1", cmd), bash("p2", cmd), bash("p3", cmd),
                                    bash("p4", "python -m pytest -q"),
                                    bash("o1", "weird " + MARK), bash("o2", "weird"),
                                    bash("o3", "weird")]),
            tool_result("p1", t(3), 10), err_result("p2", t(3)), tool_result("p3", t(3), 99999),
        ])
        f = td.findings(self.sel())
        rr = f["rereads"]
        self.assertEqual(len(rr), 1)
        self.assertEqual((rr[0][1], rr[0][2]), ("p/f.py", 3))
        self.assertEqual(rr[0][3], [(0, 50), (0, 50), (100, 50)])
        runs = {(x[2], x[3]) for x in f["pytest_runs"]}
        self.assertEqual(runs, {(True, 3), (False, 1)})
        errs = {k: n for _, k, n in f["errors_by_skeleton"]}
        self.assertEqual(errs, {"python -m pytest <path>": 1})
        rep = [x[1] for x in f["repeated_skeletons"]]
        self.assertEqual(rep, ["python -m pytest <path>"])          # OTHER is not an item
        top = f["top_results"][0]
        self.assertEqual((top[1], top[2], top[3]), ("Bash", "python -m pytest <path>", 99999))
        self.assertEqual(set(f), {"repeated_skeletons", "errors_by_skeleton", "rereads",
                                  "top_results", "pytest_runs", "cache_rewrites", "compactions"})


# ---------------------------------------------------------------- task 6

WL_HEAD = ["# Work log", "", "| Дата | Проект | Задача | Исполнитель | Файлы | Итог |",
           "|---|---|---|---|---|---|"]


def wl_row(d, task, who, extra=""):
    return f"| {d} | P | {task} | {who} | f.py | ok{extra} |"


class TestWorklog(Base):
    def setUp(self):
        super().setUp()
        build_session(self.root)  # a1 tech-lead [wl:alpha] and a2 Explore, both on 2026-11-20
        self.wl = self.tmp / "WORKLOG.md"
        self.period = td.parse_period("2026-11-20..2026-11-21", NOW, None)
        self.s = td.select(td.load_sessions(self.root), self.period)

    def match(self, lines):
        self.wl.write_text("\n".join(WL_HEAD + lines) + "\n", encoding="utf-8")
        return td.match_worklog(self.wl, self.s, self.period)

    def test_worklog_matching(self):
        rows = self.match([
            wl_row("2026-11-19", "Task [wl:alpha]", "agent"),
            wl_row("2026-11-20", "Something", "local-ai-app-tech-lead"),
            wl_row("2026-11-21", "Look", "Explore"),
            wl_row("2026-11-25", "Later", "Explore"),
            wl_row("2026-11-21", "Tag of nobody [wl:zzz]", "agent"),
        ])
        marks = [m for _, m in rows]
        self.assertEqual(marks, ["by tag", "matched by date, approximate",
                                 "usage not found", "usage not found"])
        self.assertIn("[wl:alpha]", rows[0][0])
        long = self.match([wl_row("2026-11-20", "x" * 500, "Explore")])
        self.assertEqual(len(long[0][0]), 300)
        many = self.match([wl_row("2026-11-21", f"t{i}", "Explore") for i in range(50)])
        self.assertEqual(len([r for r in many if r[1]]), 40)
        self.assertIn("dropped 10", many[-1][0])

    def test_worklog_escaped_pipe(self):  # review focus 5
        rows = self.match([
            "Some text outside a table | with a pipe",
            "| not a date | P | t | local-ai-app-tech-lead | f | ok |",
            "|",
            "| 2026-11-20 | P | a \\| b \\| c | local-ai-app-tech-lead | f | ok |",
            "| 2026-11-20 |",
            "| 2026-02-30 | P | t | local-ai-app-tech-lead | f | ok |",
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "matched by date, approximate")
        self.assertIn("a \\| b", rows[0][0])

    def test_missing_worklog(self):
        self.assertEqual(td.match_worklog(self.tmp / "nope.md", self.s, self.period), [])


class CliBase(Base):
    def setUp(self):
        super().setUp()
        self.wl = self.tmp / "WORKLOG.md"
        self.wl.write_text("\n".join(WL_HEAD) + "\n", encoding="utf-8")

    def run_main(self, argv):
        stamp_cwd(self.root)
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = td.main(list(argv) + ["--root", str(self.root), "--out", str(self.out),
                                       "--worklog", str(self.wl)])
        return rc, o.getvalue(), e.getvalue()

    def state(self):
        return json.loads((self.out / "state.json").read_text(encoding="utf-8"))

    def read_all(self, d):
        return "\n".join(p.read_text(encoding="utf-8", errors="replace")
                         for p in Path(d).rglob("*") if p.is_file())

    def fake_guard_log(self, after, decision="deny", canary=True, tool="Read"):
        t = (datetime.fromisoformat(after) + timedelta(seconds=1)).isoformat(timespec="seconds")
        line = "\t".join([t, "token-analyst", tool, decision, "canary" if canary else "not_listed",
                          "canary" if canary else "-"])
        with open(self.out / "guard.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def recent_session(self, sid=SID, hours_ago=1.0, n=2, mid="r"):
        t = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        write_jsonl(self.root / (sid + ".jsonl"), [
            asst(f"{mid}{i}", iso(t + timedelta(seconds=i)), tools=[bash(f"{mid}t{i}", "git status")])
            for i in range(n)])


class TestRender(CliBase):
    def test_size_cap(self):      # 2000 different files and skeletons
        t = datetime.now(timezone.utc) - timedelta(hours=1)
        tools = []
        for i in range(2000):
            tools += [read(f"r{i}a", f"C:\\proj\\d{i}\\file_{i}.py", i, 10),
                      read(f"r{i}b", f"C:\\proj\\d{i}\\file_{i}.py", i + 10, 10),
                      bash(f"b{i}", ("git log -n 5", "git status", "pip list", "ls -l")[i % 4] +
                           " && " + "git diff" * (1 + i % 3) if i % 2 else "pytest -q")]
        write_jsonl(self.root / (SID + ".jsonl"), [asst("big", iso(t), tools=tools)])
        self.assertEqual(self.run_main(["all"])[0], 0)
        b = (self.out / "digest.md").read_bytes()
        self.assertLessEqual(len(b), td.DIGEST_LIMIT)
        self.assertIn("dropped", b.decode("utf-8"))

    def test_header_and_sections(self):
        build_session(self.root)
        sel = td.select(td.load_sessions(self.root), td.parse_period("all", NOW, None))
        txt = td.render(sel, td.Period("all", None, None, note="заметка"), td.metrics(sel), None,
                        td.findings(sel), [("| 2026-11-20 | строка |", "by tag")],
                        "2026-11-26_1530.md")
        self.assertIn("Report file: usage\\advice\\2026-11-26_1530.md", txt)
        self.assertIn(SID[:8], txt)
        self.assertIn("заметка", txt)
        for h in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5."):
            self.assertIn(h, txt)
        self.assertIn("local-ai-app-tech-lead", txt)
        self.assertNotIn(MARK, txt.replace("SECRETMARKERa.py", ""))  # only the file label

    def test_mask_before_cut(self):
        build_session(self.root)
        meta = self.root / SID / "subagents" / "agent-a1.meta.json"
        meta.write_text(json.dumps({"agentType": "Explore",
                                    "description": "x" * 105 + " hf_" + F}), encoding="utf-8")
        wl = self.tmp / "W.md"
        wl.write_text("\n".join(WL_HEAD + [wl_row("2026-11-20", "a" * 262 + " sk-ant-" + F,
                                                  "agent")]) + "\n", encoding="utf-8")
        p = td.parse_period("all", NOW, None)
        sel = td.select(td.load_sessions(self.root), p)
        rows = td.match_worklog(wl, sel, p)
        txt = td.render(sel, p, td.metrics(sel), None, td.findings(sel), rows, "2026-11-26_1530.md")
        for frag in ("hf_FA", "sk-ant-FA", "FAKE"):
            self.assertNotIn(frag, txt)
            self.assertNotIn(frag, rows[0][0])


class TestCli(CliBase):
    def leaky_fixture(self):
        t = datetime.now(timezone.utc) - timedelta(hours=1)
        ts = lambda s: iso(t + timedelta(seconds=s))  # noqa: E731
        a = asst("e1", ts(1), tools=[
            bash("k1", "echo " + MARK + " && HF_TOKEN=hf_" + F + " python -c 'x'"),
            ("k2", "PowerShell", {"command": "$env:K='" + MARK + "'; Get-Content " + MARK}),
            ("k3", "Grep", {"pattern": MARK, "path": "C:\\proj\\src"}),
            ("k4", "WebFetch", {"url": "https://example.invalid/" + MARK, "prompt": MARK}),
            ("k5", "WebSearch", {"query": MARK}),
            ("k6", "Write", {"file_path": "C:\\proj\\w.py", "content": MARK}),
            ("k7", "Edit", {"file_path": "C:\\proj\\e.py", "old_string": MARK,
                            "new_string": MARK}),
            ("k8", "Agent", {"description": "d", "prompt": MARK, "subagent_type": "Explore"})])
        a["message"]["content"].insert(0, {"type": "thinking", "thinking": MARK,
                                           "signature": MARK})
        rows = [user_text(ts(0)), a]
        for i in range(1, 9):
            r = tool_result(f"k{i}", ts(2), 50)
            r["toolUseResult"] = {"stdout": MARK, "file": {"content": MARK}}
            rows.append(r)
        rows.append({"type": "system", "subtype": "compact_boundary", "timestamp": ts(3),
                     "content": MARK, "compactMetadata": {"trigger": "manual", "preTokens": 9}})
        rows.append(asst("e2", ts(4)))
        write_jsonl(self.root / (SID + ".jsonl"), rows)
        sub = self.root / SID / "subagents"
        write_jsonl(sub / "agent-q.jsonl", [user_text(ts(5)), asst("q1", ts(6), side=True)])
        (sub / "agent-q.meta.json").write_text(json.dumps({
            "agentType": "local-ai-app-tech-lead", "description": "Задача hf_" + F + " [wl:alpha]"}),
            encoding="utf-8")
        today = (t.astimezone()).date().isoformat()
        self.wl.write_text("\n".join(WL_HEAD + [
            wl_row(today, "Leak sk-ant-" + F + " [wl:alpha]", "agent"),
            wl_row(today, "Other", "Explore")]) + "\n", encoding="utf-8")

    def test_no_leak_end_to_end(self):
        self.leaky_fixture()
        rc, out, err = self.run_main([])
        self.assertEqual(rc, 0, out)
        blob_files = self.read_all(self.out)
        self.assertIn("by tag", blob_files)
        self.assertIn("echo <arg> && python -c <code>", blob_files)
        for blob in (blob_files, out, err):
            for bad in (MARK, F):
                self.assertNotIn(bad, blob)

    def test_stdout_only_status(self):
        self.leaky_fixture()
        rc, out, _ = self.run_main(["all"])
        self.assertEqual(out.strip().splitlines(), ["Digest: " + str(self.out / "digest.md")])

    def test_empty_period(self):
        self.recent_session()
        rc, out, _ = self.run_main(["2020-01-01..2020-01-02"])
        self.assertEqual(rc, 3)
        self.assertEqual(out.strip(), "Empty period: nothing to analyze")
        self.assertFalse((self.out / "digest.md").exists())
        self.assertFalse((self.out / "state.json").exists())

    def test_bad_period_cli(self):
        rc, out, err = self.run_main(["7; rm " + MARK])
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines()[0], "Error: bad_period")
        self.assertNotIn(MARK, out + err)
        self.assertEqual(self.run_main(["--bogus"])[0], 1)
        self.assertEqual(self.run_main(["3d", "all"])[0], 1)

    def test_arg_run_keeps_mark(self):
        self.recent_session()
        self.assertEqual(self.run_main(["3d"])[0], 0)
        s = self.state()
        self.assertIsNone(s["mark"])
        self.assertIsNone(s["pending"])
        self.assertEqual(s["last_build"]["kind"], "days")
        self.assertRegex(s["last_build"]["report"], r"^\d{4}-\d{2}-\d{2}_\d{4}\.md$")

    def test_commit_requires_barrier(self):
        self.recent_session()
        self.run_main([])
        self.assertEqual(self.run_main(["--commit"])[0], 1)
        self.assertIsNone(self.state()["mark"])
        self.fake_guard_log(after=self.state()["last_build"]["time"], decision="deny", canary=True)
        (self.out / self.state()["last_build"]["report"]).write_text("r", encoding="utf-8")
        rc, out, _ = self.run_main(["--commit"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("Mark: "))
        self.assertEqual(self.state()["mark"], self.state()["history"][-1]["time"])
        self.assertIsNone(self.state()["pending"])
        self.assertEqual(self.run_main(["--commit"])[0], 1)  # nothing pending any more

    def test_check_run_codes(self):
        self.assertEqual(td.check_run(self.out), (False, "no_build"))
        self.recent_session()
        self.run_main([])
        self.assertEqual(td.check_run(self.out), (False, "no_canary_deny"))
        lb = self.state()["last_build"]
        # an old deny from before this build does not count
        old = (datetime.fromisoformat(lb["time"]) - timedelta(hours=1)).isoformat()
        self.fake_guard_log(after=old)
        self.assertEqual(td.check_run(self.out), (False, "no_canary_deny"))
        self.fake_guard_log(after=lb["time"])
        self.assertEqual(td.check_run(self.out), (False, "no_report"))
        rp = self.out / lb["report"]
        rp.write_text("r", encoding="utf-8")
        os.utime(rp, (1_000_000, 1_000_000))                  # stale report
        self.assertEqual(td.check_run(self.out), (False, "no_report"))
        os.utime(rp, None)
        self.assertEqual(td.check_run(self.out), (True, "ok"))
        rc, out, _ = self.run_main(["--check-run"])
        self.assertEqual((rc, out.strip()), (0, "Barrier: ok"))

    def test_canary_allowed_fails(self):
        self.recent_session()
        self.run_main([])
        lb = self.state()["last_build"]
        (self.out / lb["report"]).write_text("r", encoding="utf-8")
        self.fake_guard_log(after=lb["time"], decision="deny")
        self.fake_guard_log(after=lb["time"], decision="allow")
        self.assertEqual(td.check_run(self.out), (False, "canary_allowed"))
        rc, out, _ = self.run_main(["--check-run"])
        self.assertEqual((rc, out.strip()), (1, "Barrier: NOT CONFIRMED (canary_allowed)"))

    def test_next_run_starts_at_mark_and_compares(self):
        old = "aaaaaaaa-2222-3333-4444-555555555555"
        self.recent_session(sid=old, hours_ago=3, mid="o")
        self.run_main([])
        lb = self.state()["last_build"]
        self.fake_guard_log(after=lb["time"])
        (self.out / lb["report"]).write_text("r", encoding="utf-8")
        self.assertEqual(self.run_main(["--commit"])[0], 0)
        # move the mark back so that a new session falls after it
        s = self.state()
        mark = (datetime.now(timezone.utc) - timedelta(hours=2)).astimezone()
        s["mark"] = mark.isoformat(timespec="seconds")
        (self.out / "state.json").write_text(json.dumps(s), encoding="utf-8")
        self.recent_session(sid=SID, hours_ago=1, mid="n")
        self.assertEqual(self.run_main([])[0], 0)
        d = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertIn(SID[:8], d)
        self.assertNotIn(old[:8], d)
        self.assertIn("Previous run", d)
        self.assertEqual(self.state()["last_build"]["kind"], "mark")
        self.assertIsNotNone(self.state()["pending"])

    def test_internal_error_logged_without_content(self):
        self.recent_session()
        self.out.mkdir(parents=True)
        (self.out / "state.json").write_text("{" + MARK, encoding="utf-8")
        with mock.patch.object(td, "render", side_effect=RuntimeError(MARK)):
            rc, out, err = self.run_main([])
        self.assertEqual(rc, 2)
        self.assertEqual(out.strip(), "Error: internal")
        log = (self.out / "errors.log").read_text(encoding="utf-8")
        self.assertIn("digest", log)
        self.assertNotIn(MARK, log + out + err)

    def test_bad_state_treated_as_empty(self):
        self.recent_session()
        self.out.mkdir(parents=True)
        (self.out / "state.json").write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(self.run_main([])[0], 0)
        self.assertTrue((self.out / "state.json.bad").exists())
        self.assertEqual(self.state()["version"], 1)

    def test_cli_isolated_subprocess(self):
        self.recent_session()
        stamp_cwd(self.root)
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "all", "--root", str(self.root),
                            "--out", str(self.out), "--worklog", str(self.wl)],
                           capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)
        self.assertEqual(r.stderr, b"")

    def test_constants(self):
        self.assertEqual(td.DIGEST_LIMIT, 30_720)
        self.assertEqual(td.default_out(), self.dd / "usage" / "advice")
        # no canary of its own (task 5b): the real one is advice_guard's, in the parent of the
        # advice folder, where /token-review looks for it
        self.assertFalse(hasattr(td, "CANARY"))
        import advice_guard as ag
        roots = ag.Roots(data=self.dd, home=self.tmp)
        self.assertEqual(ag.advice_dir(roots), td.default_out())
        self.assertEqual(ag.canary_path(roots), td.default_out().parent / "barrier-canary.txt")

    def test_error_log_failure_has_no_traceback(self):  # security gate (task 8)
        self.recent_session()
        with mock.patch.object(td, "render", side_effect=RuntimeError(MARK)), \
                mock.patch.object(td, "log_error", side_effect=OSError(MARK)):
            rc, out, err = self.run_main([])
        self.assertEqual(rc, 2)
        self.assertEqual(out.strip(), "Error: internal")
        self.assertNotIn(MARK, out + err)


# ---------------------------------------------------------------- security gate (task 8)

def _vocabulary() -> set:
    v = {td.P_PATH, td.P_ARG, td.P_STR, td.P_VAL, td.P_OPT, td.P_MOD, td.P_CODE,
         "&&", "||", ";", "|", ">", "--", "-c", "-m", "…"}
    specs = list(td._SPECS.values()) + list(td._MODULES.values()) + [td._PS_SPEC]
    v |= set(td._SPECS) | set(td._MODULES) | set(td._PS_NAMES.values()) | set(td._PS_ALIASES)
    for s in specs:
        v |= set(s.opts) | set(s.subs)
    return v


class TestSkeletonAudit(unittest.TestCase):
    VOCAB = _vocabulary()

    def assert_whitelisted(self, cmd, sh):
        s = td.skeleton(cmd, sh)
        self.assertNotIn(MARK, s, (cmd, sh))
        if s == OTHER:
            return
        for tok in s.split(" "):
            self.assertTrue(tok in self.VOCAB or re_fixed_redir(tok), (tok, cmd, sh, s))

    def test_bypass_inputs(self):
        m = MARK
        for cmd in [
            "git status\r\ngit diff " + m, "git status\r\n" + m,
            "cmd /c \"git status && echo " + m + "\"", "cmd.exe /C git " + m,
            "powershell -Command \"git status; " + m + "\"", "pwsh -c " + m,
            "bash -c 'echo " + m + "'", "python -c" + m, "python -X" + m + " x.py",
            "git status --% " + m, "python --% " + m, "git commit -m \u2018" + m + "\u2019",
            "echo \u201c" + m + "\u201d", "echo \u00ab" + m + "\u00bb", "echo \uff02" + m + "\uff02",
            "echo `" + m + "`", "echo $(" + m + ")", "echo \"$(" + m + ")\"", "echo ${" + m + "}",
            "git log {" + m + "}", "@'\n" + m, "@\"\n" + m + "\n", "$x = @'\n" + m + "\n'@x",
            "cat <<EOF\n" + m, "cat <<'E O'\n" + m + "\nE O", "echo a\\\n" + m,
            "git status ; git commit -m \"a;" + m + "\"", "ls '" + m + ";x' && ls",
            "echo " + m + "=1", m + "=1 git status", "$env:" + m + "=1; git status",
            "git -c core.x=" + m + " status", "git -C" + m + " status", "pip install -r" + m,
            "pip install --index-url " + m, "python -m pip install " + m + "==1.0",
            "& '" + m + "\\python.exe' -m pip list", ". ./" + m + ".ps1", "git status 2>" + m,
            "git status 3>&" + m, "git status >" + m + " 2>&1", "\"" + m + "\" status",
            "python " + m + ".py --token " + m, "uv run --with " + m + " pytest",
            "git push https://u:" + m + "@h/r.git", "curl -H \"Authorization: " + m + "\" x",
            "Get-Content -Path:" + m + " -Raw", "Get-Content -" + m + " x",
            "Set-Content -Value " + m + " -Path x", "git status\x00" + m, "git\t" + m,
        ]:
            for sh in ("bash", "powershell"):
                self.assert_whitelisted(cmd, sh)
        self.assertEqual(td.skeleton("git status\r\ngit diff", "bash"), "git status ; git diff")
        self.assertEqual(td.skeleton("cmd /c git status", "powershell"), OTHER)

    def test_random_commands_only_whitelisted_words(self):
        import random
        rnd = random.Random(20261126)
        pool = ["git", "python", "-m", "pytest", "pip", "install", "ls", "Get-Content", "-Path",
                "--token=" + MARK, "-p" + MARK, MARK, "'" + MARK + "'", "\"" + MARK + "\"",
                "'", "\"", "`", "$(", ")", "{", "}", "@'", "'@", "@\"", "\"@", "--%", "&&", "||",
                ";", "|", "&", ">", ">>", "2>&1", "<", "<<EOF", "EOF", "\n", "\r\n", "\\", "=",
                ":", "$env:X=" + MARK, "X=" + MARK, "#", "-c", "/c", "cmd", "\u201c", "~/" + MARK,
                "C:\\" + MARK + "\\a b", "-", "--", "-X", "status", "commit"]
        for _ in range(4000):
            cmd = " ".join(rnd.choice(pool) for _ in range(rnd.randint(1, 9)))
            for sh in ("bash", "powershell"):
                self.assert_whitelisted(cmd, sh)


def re_fixed_redir(tok: str) -> bool:
    import re
    return re.fullmatch(r"\d>&\d", tok) is not None


class TestMaskAudit(unittest.TestCase):
    def test_unprefixed_alnum_tokens_masked(self):
        for secret in ("JBSWY3DP" * 3,                       # base32 (upper + digits)
                       "q7w8e9r0t1y2u3i4o5p6a7s8d9",         # lower + digits, not hex
                       "Zx" * 6 + "9" * 12):
            out = td.mask("key " + secret + " end")
            self.assertNotIn(secret, out)
            self.assertIn(td.MASK, out)
        for ok in ("test_windows_quoted_program", "TokenReviewImplementationPlan",
                   "523b07bc-0631-4741-bcad-d12133ddb96f", "claude-opus-4-1-20250805",
                   "Ran 24 tests in 0.5s OK", "2026-11-26_1530.md"):
            self.assertEqual(td.mask(ok), ok)

    def test_worklog_and_description_secrets_masked(self):
        secret = "JBSWY3DP" * 3
        self.assertNotIn(secret, td.mask("| 2026-11-26 | X | задача " + secret + " | agent | f | ok |"))


# ---------------------------------------------------------------- first real run fixes

def _secrets() -> list:
    """Fake secrets built by concatenation (no real token shapes in the source)."""
    return [
        "hf_" + F, "sk-" + "ant-api03-" + F, "ghp_" + F, "github_" + "pat_11ABCDEFG0" + F,
        "eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxIn0" + "." + "abc123DEF456",   # JWT
        "QWxhZGRpbjpvcGVu" + "IHNlc2FtZQ==",                                       # base64
        "dGhpcyBpcyBh" + "IHRlc3Qga2V5",                                           # base64, no pad
        "dGhp/cyBp+cyBhIHRl" + "c3Qga2V5Zm9vYmFy",                                 # base64 + /
        "dGhpcy1pcy" + "_hIHRlc3-Qga2V5",                                          # base64url
        "JBSWY3DP" * 3, "MFRGGZDF" + "MZTWQ2LK" + "NNWG23TP",                       # base32
        "a3f9c2e1b7d4" + "f6a8c0e2b4d6",                                           # hex-like, 24
        "0123456789abcdef" * 2,                                                     # hex, 32
        "q7w8e9r0t1y2" + "u3i4o5p6a7s8d9", "k3j5h7g9f2d4" + "s6a8p0o1i3u5",       # lower+digit
        "deadbeef1234" + "5678cafebabe",                                            # few groups
        "ab12-cd34-ef56" + "-gh78-ij90-kl12",                                       # dashed key
        "Zx" * 6 + "9" * 12, "AKIA" + "ABCDEFGH12345678",
    ]


GLUE = [("{}", ""), ("name_{}", "name_"), ("{}.py", ".py"), ("app_ui/{}.py", "app_ui/"),
        ("local-ai-app-{}", "local-ai-app-"), ("i18n_{}_v2.md", "i18n_"), ("[{}]", "[")]


class TestMaskIdentifiers(unittest.TestCase):
    OK = ["local-ai-app-i18n-engineer", "local-ai-app-performance-engineer",
          "app_ui/main_window_i18n.py", "app_ui/i18n_catalog_loader.py",
          "tests/test_i18n_catalog_plural_forms.py", "2026-11-20-gui-i18n-pass-notes",
          "Session_Report_Final_Draft", "TokenReviewImplementationPlan",
          "speech-large-v3-turbo-ct2-int8", "qwen2.5-7b-instruct-q4_k_m.gguf",
          "local-ai-app-i18n-engineer/opus", "convert_with_options_v2.py",
          "test_token_digest.TestMaskIdentifiers.test_ok", "HANDOFF.md",
          "usage/tests/test_usage_report_2026.py", "ABC5000-sm90-cuda12-build-notes"]

    def test_ordinary_identifiers_kept(self):
        for ok in self.OK:
            self.assertEqual(td.mask(ok), ok, ok)
        row = ("| 2026-11-25 | ProjA | i18n pass, see HANDOFF.md#2026-11-20-gui-i18n-pass | "
               "local-ai-app-i18n-engineer | app_ui/main_window_i18n.py | ok |")
        self.assertEqual(td.mask(row), row)

    def test_secrets_still_masked_bare_and_glued(self):
        for s in _secrets():
            for fmt, _ in GLUE:
                text = "x " + fmt.format(s) + " y"
                out = td.mask(text)
                self.assertNotIn(s, out, text)
                self.assertIn(td.MASK, out, text)
                # no 12+ char tail of the secret survives either
                for i in range(0, len(s) - 12):
                    frag = s[i:i + 12]
                    if not frag.isalpha() or s.startswith(("hf_", "sk-", "ghp_", "github_", "AKIA")):
                        self.assertNotIn(frag, out, (text, frag))

    def test_random_tokens_masked(self):
        import random
        import string
        rnd = random.Random(20261126)
        b64 = string.ascii_letters + string.digits + "+/"
        b64u = string.ascii_letters + string.digits + "-_"
        b32 = string.ascii_uppercase + "234567"
        hexs = "0123456789abcdef"
        lowd = string.ascii_lowercase + string.digits

        def gen(alpha, need):
            while True:
                s = "".join(rnd.choice(alpha) for _ in range(rnd.randint(24, 44)))
                if all(any(c in grp for c in s) for grp in need):
                    return s
        kinds = [(b64, (string.ascii_uppercase, string.ascii_lowercase, string.digits)),
                 (b64u, (string.ascii_uppercase, string.ascii_lowercase, string.digits)),
                 (b32, (string.ascii_uppercase, string.digits)),
                 (hexs, (string.digits, "abcdef")),
                 (lowd, (string.ascii_lowercase, string.digits))]
        for alpha, need in kinds:
            for _ in range(400):
                s = gen(alpha, need)
                for fmt, _ in GLUE:
                    out = td.mask("k " + fmt.format(s) + " e")
                    self.assertNotIn(s, out, fmt.format(s))

    def test_grouped_keys_masked(self):
        """License/recovery-key shapes: equal-length groups joined by - _ . (security gate)."""
        import random
        import string
        rnd = random.Random(20261127)
        alphas = (string.ascii_uppercase + "234567", string.ascii_lowercase + string.digits,
                  string.ascii_uppercase + string.digits, "0123456789abcdef",
                  "abcdefghjkmnpqrstuvwxyz23456789")
        shapes = ((4, 6), (4, 8), (5, 5), (6, 4), (8, 3), (8, 4), (12, 2), (3, 8), (2, 12))
        mixed = td._MIXED_PIECE

        def has_mixed(groups):
            return any(any(c.isdigit() for c in g) and any(c.isalpha() for c in g)
                       for g in groups)
        for alpha in alphas:
            for g, k in shapes:
                for sep in "-_.":
                    for _ in range(60):
                        while True:
                            groups = ["".join(rnd.choice(alpha) for _ in range(g))
                                      for _ in range(k)]
                            if has_mixed(groups):
                                break
                        s = sep.join(groups)
                        for fmt, _ in GLUE:
                            out = td.mask("k " + fmt.format(s) + " e")
                            self.assertNotIn(s, out, fmt.format(s))
        self.assertTrue(mixed.fullmatch("sm900"))
        for ok in ("cp312-cp312-win_amd64", "test_2026_data_flow", "int8_fp16_runs_notes",
                   "local-ai-app-i18n-engineer", "py312-cu128-notes-for-build"):
            self.assertEqual(td.mask(ok), ok, ok)

    def test_render_keeps_agent_type_and_files(self):
        sid = "523b07bc-0631-4741-bcad-d12133ddb96f"
        t = datetime(2026, 11, 25, 10, tzinfo=timezone.utc)
        p = td.Part(sid, "A1", "agent", "local-ai-app-i18n-engineer",
                    "[wl:i18n-pass] i18n pass for app_ui/main_window_i18n.py", "i18n-pass",
                    calls=[td.Call("m1", t, (10, 10, 100, 1000), "claude-opus-4-1-20250805")],
                    tools=[td.ToolUse("t1", "Read", "m1", t, None, "app_ui\\main_window_i18n.py",
                                      None, None)])
        sel = td.Selection([p], [(sid, t, t)], 0, t)
        txt = td.render(sel, td.Period("all", None, None), td.metrics(sel), None, td.findings(sel),
                        [], "2026-11-26_1530.md")
        self.assertIn("| local-ai-app-i18n-engineer |", txt)
        self.assertIn("main_window_i18n.py", txt)
        self.assertNotIn(td.MASK, txt)


class TestCapLayout(unittest.TestCase):
    """Invented large data set: header sessions, totals, agent types, top-10 are never cut."""
    WHY = ("repeated_skeletons", "errors_by_skeleton", "rereads", "top_results", "pytest_runs",
           "cache_rewrites", "compactions")

    def big(self, n_sess=40, n_types=25, wl_rows=None):
        t0 = datetime(2026, 11, 1, 8, tzinfo=timezone.utc)
        sids = [f"{i:08x}-0000-4000-8000-{i:012x}" for i in range(n_sess)]
        parts, sessions = [], []
        for i, sid in enumerate(sids):
            t = t0 + timedelta(hours=i)
            sessions.append((sid, t, t + timedelta(minutes=30)))
            parts.append(td.Part(sid, "main", "main", "", "", None,
                                 calls=[td.Call(f"m{i}", t, (1, 1, 10, 100), "claude-opus-4-1")]))
            for j in range(3):
                k = (i * 3 + j) % n_types
                parts.append(td.Part(
                    sid, f"A{j}", "agent", f"agent-type-{k:02d}-engineer",
                    "Описание задачи агента с кириллицей и подробностями " * 3, f"tag-{k}",
                    calls=[td.Call(f"a{i}{j}{n}", t, (5, 5, 1000 * (i + j), 9000), "claude-sonnet")
                           for n in range(3)]))
        sel = td.Selection(parts, sessions, 0, t0)
        f = {k: [] for k in self.WHY}
        for n in range(600):
            who = f"{sids[n % n_sess][:8]} A{n % 3}"
            f["repeated_skeletons"].append((who, f"git log -n <val> ; ls -l #{n}", 3 + n))
            f["errors_by_skeleton"].append((who, "python -m pytest <path> -q", n))
            f["rereads"].append((who, f"proj\\file_{n}.py", 5, [(n, 10)] * 5))
            f["top_results"].append((who, "Read", f"proj\\file_{n}.py", 1000 + n))
            f["pytest_runs"].append((who, "python -m pytest -q", False, n))
            f["cache_rewrites"].append((who, t0, 40000, 30000, 300, False))
            f["compactions"].append((who, t0, "auto", 150000))
        if wl_rows is None:
            wl_rows = [(f"| 2026-11-{1 + n % 28:02d} | Proj | task {n} " + "word " * 35 + "|", "by tag")
                       for n in range(40)]
        return sel, f, wl_rows

    def render(self, sel, f, wl):
        return td.render(sel, td.Period("all", None, None), td.metrics(sel), None, f, wl,
                         "2026-11-26_1530.md")

    def assert_fixed_intact(self, sel, txt):
        self.assertLessEqual(len(txt.encode("utf-8")), td.DIGEST_LIMIT)
        self.assertNotIn("digest cut", txt)
        for sid, _, _ in sel.sessions:
            self.assertIn(sid[:8], txt.split("## 2.")[0])
        self.assertIn("Model calls:", txt)
        types = {p.agent_type for p in sel.parts if p.kind == "agent"}
        sec3 = txt.split("## 3.")[1].split("## 4.")[0]
        for k in types:
            self.assertIn(f"| {k} |", sec3)
        top = sorted(sel.parts, key=lambda p: -sum(td.eff(c.vals) for c in p.calls))[:10]
        top_sec = sec3.split("### 10")[1]
        self.assertNotIn("dropped", sec3)
        for p in top:
            self.assertIn(f"| {td._who(p)} |", top_sec)

    def test_why_lists_absorb_trimming(self):
        sel, f, wl = self.big()
        txt = self.render(sel, f, wl)
        self.assert_fixed_intact(sel, txt)
        sec4 = txt.split("## 4.")[1].split("## 5.")[0]
        self.assertGreaterEqual(sec4.count("… dropped"), len(self.WHY))
        sec5 = txt.split("## 5.")[1]
        self.assertNotIn("dropped", sec5)                 # 40 rows of WORKLOG all kept
        self.assertEqual(sec5.count("\n- [by tag]"), 40)

    def test_worklog_trimmed_last_with_count(self):
        rows = [(f"| 2026-11-{1 + n % 28:02d} | П | " + "очень длинная строка " * 14, "by tag")
                for n in range(40)]
        sel, f, wl = self.big(n_sess=60, n_types=30, wl_rows=rows)
        txt = self.render(sel, f, wl)
        self.assert_fixed_intact(sel, txt)
        sec5 = txt.split("## 5.")[1]
        shown = sec5.count("\n- [by tag]")
        self.assertLess(shown, 40)
        self.assertIn(f"… dropped {40 - shown}", sec5)
        sec4 = txt.split("## 4.")[1].split("## 5.")[0]
        for k in self.WHY:                                   # why lists already at minimum
            self.assertIn(f"… dropped {len(f[k]) - 1}", sec4)


class TestConsoleUtf8(CliBase):
    def run_sub(self, args):
        stamp_cwd(self.root)
        r = subprocess.run([sys.executable, "-I", str(SCRIPT)] + args +
                           ["--root", str(self.root), "--out", str(self.out), "--worklog", str(self.wl)],
                           capture_output=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def test_stdout_is_utf8_bytes(self):
        rc, out, err = self.run_sub(["--check-run"])
        self.assertEqual(rc, 1)
        self.assertEqual(out.strip(), "Barrier: NOT CONFIRMED (no_build)".encode("utf-8"))
        self.recent_session()
        self.run_main([])
        lb = self.state()["last_build"]
        self.fake_guard_log(after=lb["time"])
        (self.out / lb["report"]).write_text("r", encoding="utf-8")
        rc, out, err = self.run_sub(["--check-run"])
        self.assertEqual((rc, out.strip(), err), (0, "Barrier: ok".encode("utf-8"), b""))
        rc, out, _ = self.run_sub(["7; x"])
        self.assertEqual(out.splitlines()[0].strip(), "Error: bad_period".encode("utf-8"))
        rc, out, _ = self.run_sub(["all"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("Digest: ".encode("utf-8")), out[:40])


def call(mid, t, inp, out, cw, cr, model="claude-sonnet-5-5", tools=(), split=None):
    a = asst(mid, iso(t), model=model, inp=inp, out=out, cw=cw, cr=cr, tools=tools)
    if split is not None:
        a["message"]["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": split[0],
                                                   "ephemeral_1h_input_tokens": split[1]}
    return a


def edit_err(tid, t, text, as_list=False):
    c = [{"type": "text", "text": text}] if as_list else text
    return {"type": "user", "timestamp": iso(t), "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": c, "is_error": True}]}}


def add_agent(root, name, agent_type, rows, sid=SID):
    sub = root / sid / "subagents"
    write_jsonl(sub / f"agent-{name}.jsonl", rows)
    (sub / f"agent-{name}.meta.json").write_text(json.dumps(
        {"agentType": agent_type, "description": "d"}), encoding="utf-8")


T0 = datetime(2026, 11, 25, 9, tzinfo=timezone.utc)


class TestEditErrors(CliBase):
    MESSAGES = {
        "not_found": "<tool_use_error>String to replace not found in file.\nString: " + MARK,
        "multiple": "<tool_use_error>Found 2 matches of the string to replace, but " + MARK,
        "not_read": "<tool_use_error>File has not been read yet. Read it first " + MARK,
        "changed": "File has been modified since read, either by the user " + MARK,
        "no_change": "<tool_use_error>No changes to make: old_string and " + MARK,
        "missing": "<tool_use_error>File does not exist. " + MARK,
        "blocked": "The user doesn't want to proceed with this tool use. " + MARK,
        "other": MARK + " something else entirely",
    }

    def test_error_cause_prefixes(self):
        for k, msg in self.MESSAGES.items():
            self.assertEqual(td.error_cause(msg), k, k)
            self.assertEqual(td.error_cause([{"type": "text", "text": msg}]), k, k)
        self.assertEqual(td.error_cause(None), "other")
        self.assertEqual([k for k, _ in td.EDIT_CAUSES], list(self.MESSAGES))

    def test_section_counts_without_text(self):
        main, i = [], 0
        for k, msg in self.MESSAGES.items():
            t = T0 + timedelta(seconds=10 * i)
            main += [call(f"m{i}", t, 1, 1, 0, 0, tools=[(f"e{i}", "Edit", {
                "file_path": "C:\\p\\a.py", "old_string": MARK, "new_string": MARK})]),
                     edit_err(f"e{i}", t + timedelta(seconds=1), msg, as_list=i % 2 == 1)]
            i += 1
        main += [call("ok", T0 + timedelta(minutes=5), 1, 1, 0, 0,
                      tools=[("eok", "Edit", {"file_path": "C:\\p\\a.py"})]),
                 tool_result("eok", iso(T0 + timedelta(minutes=5, seconds=1)), 10)]
        write_jsonl(self.root / (SID + ".jsonl"), main)
        add_agent(self.root, "x", "Explore", [
            call("x1", T0, 1, 1, 0, 0, tools=[("ex", "Edit", {"file_path": "C:\\p\\b.py"})]),
            edit_err("ex", T0 + timedelta(seconds=1), self.MESSAGES["not_read"])])
        ee = td.edit_errors(self.sel())
        self.assertEqual(ee[""]["calls"], 9)
        self.assertEqual(ee[""]["errors"], 8)
        self.assertTrue(all(ee[""][k] == 1 for k in self.MESSAGES))
        self.assertEqual((ee["Explore"]["calls"], ee["Explore"]["not_read"]), (1, 1))
        self.assertEqual(self.run_main(["all"])[0], 0)
        txt = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertIn("## 3b. Edit errors", txt)
        self.assertIn("Edit calls: 10; errors: 9 (90.0%)", txt)
        self.assertIn("| **All** | 10 | 9 | 1 | 1 | 2 | 1 | 1 | 1 | 1 | 1 |", txt)
        for frag in (MARK, "String to replace", "something else", "doesn't want"):
            self.assertNotIn(frag, self.read_all(self.out))


class TestPauses(CliBase):
    def write(self):
        write_jsonl(self.root / (SID + ".jsonl"), [
            call("m1", T0, 1, 1, 1000, 0, model="claude-opus-5-5"),
            call("m2", T0 + timedelta(hours=2), 1, 1, 500, 200, model="claude-opus-5-5")])
        add_agent(self.root, "a", "Explore", [
            call("a1", T0, 10, 10, 20000, 0),
            call("a2", T0 + timedelta(seconds=600), 10, 10, 15000, 5000),
            call("a3", T0 + timedelta(seconds=600 + 7200), 10, 10, 30000, 0)])
        add_agent(self.root, "b", "Explore", [  # no pause; model switch after 10 min
            call("b1", T0, 10, 10, 1000, 0),
            call("b2", T0 + timedelta(seconds=200), 10, 10, 0, 1000),
            call("b3", T0 + timedelta(seconds=900), 10, 10, 1000, 0, model="claude-opus-5-5")])

    def test_figures(self):
        self.write()
        pz = td.pauses(self.sel())
        g = pz["types"]["Explore"]
        self.assertEqual((g["runs"], g["runs_mid"], g["mid"], g["long"], g["rew"]),
                         (2, 2, 2, 1, 35000))
        self.assertAlmostEqual(g["save"], 15000 * (2.5 - 0.1) / 2)
        # 5m writes of the type: 65000 (a) + 1000 + 1000 (b; b3 is opus)
        extra = (65000 + 1000) * 1.5 / 2 + 1000 * 3 / 2 - 15000 * 1.5 / 2
        self.assertAlmostEqual(g["extra"], extra)
        self.assertEqual(pz["main"], {"runs": 1, "long": 1, "rew": 500})
        self.assertEqual(self.run_main(["all"])[0], 0)
        txt = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertIn("## 3a. Pauses between calls and the cache (estimate)", txt)
        self.assertIn("pauses > 60 min 1, tokens rewritten 500", txt)
        self.assertIn(f"| Explore | 2 | 2 | 2 | 1 | 35 000 | 18 000 | {td._num(extra)} |", txt)

    def test_previous_call_outside_period(self):
        self.write()
        p = td.Period("range", T0 + timedelta(seconds=300), T0 + timedelta(hours=1), None, "")
        sel = td.select(td.load_sessions(self.root), p)
        g = td.pauses(sel)["types"]["Explore"]
        self.assertEqual((g["mid"], g["long"], g["rew"]), (2, 0, 15000))
        self.assertEqual(td.pauses(sel)["main"]["runs"], 0)

    def test_compaction_between_resets(self):
        rows = [call("a1", T0, 10, 10, 20000, 0),
                {"type": "system", "subtype": "compact_boundary",
                 "timestamp": iso(T0 + timedelta(seconds=500)),
                 "compactMetadata": {"trigger": "auto", "preTokens": 1}},
                call("a2", T0 + timedelta(seconds=600), 10, 10, 15000, 0)]
        write_jsonl(self.root / (SID + ".jsonl"), rows)
        m = td.pauses(self.sel())["main"]
        self.assertEqual(m, {"runs": 1, "long": 0, "rew": 0})


class TestFormulaVersion(CliBase):
    def setUp(self):
        super().setUp()
        self.recent_session()
        self.out.mkdir(parents=True, exist_ok=True)

    def put_state(self, entry):
        st = td._empty_state()
        st["mark"] = "2026-11-26T10:00:00+00:00"
        st["history"] = [entry]
        (self.out / "state.json").write_text(json.dumps(st), encoding="utf-8")

    def test_old_history_not_compared(self):
        self.put_state({"time": "2026-11-26T10:00:00+00:00", "period": "mark",
                        "metrics": {"main_share": 0.5}})
        self.assertEqual(self.run_main(["7d"])[0], 0)
        txt = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertIn("no comparison possible", txt)
        self.assertNotIn("Previous run |", txt)
        self.assertEqual(self.state()["mark"], "2026-11-26T10:00:00+00:00")

    def test_same_version_compared(self):
        self.put_state({"time": "2026-11-26T10:00:00+00:00", "period": "mark",
                        "metrics": {"main_share": 0.5}, "formula": td.FORMULA_VERSION})
        self.assertEqual(self.run_main(["7d"])[0], 0)
        txt = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertIn("| Metric | Now | Previous run | Difference |", txt)

    def test_pending_and_commit_carry_version(self):
        self.assertEqual(self.run_main([])[0], 0)
        st = self.state()
        self.assertEqual(st["pending"]["formula"], td.FORMULA_VERSION)
        self.fake_guard_log(st["last_build"]["time"])
        (self.out / st["last_build"]["report"]).write_text("r", encoding="utf-8")
        self.assertEqual(self.run_main(["--commit"])[0], 0)
        self.assertEqual(self.state()["history"][-1]["formula"], td.FORMULA_VERSION)

    def test_unit_and_unknown_models_in_header(self):
        write_jsonl(self.root / (SID + ".jsonl"), [
            call("u1", datetime.now(timezone.utc) - timedelta(hours=1), 1, 1, 0, 0,
                 model="claude-mystery-9"),
            call("u2", datetime.now(timezone.utc) - timedelta(minutes=50), 1, 1, 0, 0)])
        self.assertEqual(self.run_main(["7d"])[0], 0)
        txt = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertIn("Sonnet 5.5 input tokens", txt)
        self.assertIn("Unknown models: 1 calls (claude-mystery-9)", txt)


class TestNewSectionsKept(CliBase):
    def test_sections_survive_trimming(self):
        t = datetime.now(timezone.utc) - timedelta(hours=1)
        tools = [bash(f"b{i}", ("git log -n 5", "git status", "pip list")[i % 3] + " && git diff"
                      * (1 + i % 5)) for i in range(3000)]
        tools += [read(f"r{i}", f"C:\\proj\\d{i}\\f_{i}.py", i, 1) for i in range(1500)]
        tools += [read(f"q{i}", f"C:\\proj\\d{i}\\f_{i}.py", i + 1, 1) for i in range(1500)]
        write_jsonl(self.root / (SID + ".jsonl"), [asst("big", iso(t), tools=tools)])
        for n in range(25):
            add_agent(self.root, f"t{n}", f"type-{n}", [
                call(f"x{n}a", t, 1, 1, 9000, 0, tools=[(f"ed{n}", "Edit", {"file_path": "a"})]),
                edit_err(f"ed{n}", t + timedelta(seconds=1), "File has not been read yet."),
                call(f"x{n}b", t + timedelta(minutes=10), 1, 1, 9000, 0)])
        self.assertEqual(self.run_main(["all"])[0], 0)
        txt = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(txt.encode("utf-8")), td.DIGEST_LIMIT)
        self.assertIn("dropped", txt)
        a, b = txt.index("## 3a."), txt.index("## 4.")
        self.assertLess(len(txt[a:b].encode("utf-8")), 6000)
        self.assertIn("| **Total agents** | 25 |", txt)
        self.assertIn("| **All** | 25 | 25 |", txt)


# ---------------------------------------------------------------- all projects, exclude list (task 4a)

CLIENT = "ZEBRACLIENT"  # stands for a client/NDA name: must never reach the digest when excluded
SID3 = "33333333-2222-3333-4444-555555555555"
CSID = "77777777-2222-3333-4444-555555555555"  # the client project's session
TOKENISH = "Tk4mQ9xW2pL7vN3bR8cZ5hJ6"  # synthetic token-shaped string, not a real secret


class TestAllProjects(CliBase):
    """Default root = every project folder under <home>/.claude/projects; default output =
    <DATA_DIR>/usage/advice; sessions of excluded projects leave no trace in the digest."""

    def setUp(self):
        super().setUp()
        self.other = self.projects / OTHER_PROJ
        self.dout = self.dd / "usage" / "advice"

    def exclude(self, *roots):
        self.dd.mkdir(parents=True, exist_ok=True)
        (self.dd / "ai-log-exclude.txt").write_text("".join(r + "\n" for r in roots),
                                                    encoding="utf-8")

    def run_default(self, argv=()):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = td.main(list(argv))
        return rc, o.getvalue(), e.getvalue()

    def own_session(self, sid=SID, hours_ago=1.0):
        self.recent_session(sid=sid, hours_ago=hours_ago, mid="r" + sid[:2])
        stamp_cwd(self.root, CWD)

    def client_session(self, sid=CSID, hours_ago=0.5, cwd=OTHER_CWD):
        t = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
        write_jsonl(self.other / (sid + ".jsonl"), [
            user_text(iso(t), cwd=cwd),
            asst("c1", iso(t + timedelta(seconds=1)), inp=7, out=987_651, cw=7, cr=7,
                 tools=[read("ct1", f"C:\\{CLIENT}\\{CLIENT}_plan.py"),
                        bash("ct2", f"git log {CLIENT}")])])
        sub = self.other / sid / "subagents"
        write_jsonl(sub / "agent-z1.jsonl", [
            asst("cz", iso(t + timedelta(seconds=2)), out=123_457, side=True)])
        (sub / "agent-z1.meta.json").write_text(json.dumps(
            {"agentType": f"{CLIENT}-agent", "description": f"{CLIENT} audit [wl:{CLIENT.lower()}]"}),
            encoding="utf-8")

    def digest(self):
        return (self.dout / "digest.md").read_text(encoding="utf-8")

    def assert_clean(self, txt):
        for s in (CLIENT, CLIENT.lower(), CSID, CSID[:8], OTHER_PROJ):
            self.assertNotIn(s, txt)

    def test_default_root_covers_all_projects_and_out_is_data_dir(self):
        self.own_session()
        self.client_session()
        rc, out, _ = self.run_default(["all"])
        self.assertEqual(rc, 0)
        txt = self.digest()
        self.assertIn(SID[:8], txt)
        self.assertIn(CSID[:8], txt)  # not excluded: the other project is part of the digest
        self.assertTrue((self.dout / "state.json").is_file())
        self.assertFalse((td.SCRIPT_DIR / "advice").exists())

    def test_excluded_project_leaves_no_trace(self):
        self.own_session()
        self.assertEqual(self.run_default(["all"])[0], 0)
        baseline = self.digest()
        self.client_session()
        self.exclude(OTHER_CWD)
        self.assertEqual(self.run_default(["all"])[0], 0)
        txt = self.digest()
        self.assert_clean(txt)
        drop = lambda s: [ln for ln in s.splitlines() if "Report file" not in ln]  # noqa: E731
        self.assertEqual(drop(txt), drop(baseline))  # not a single number differs
        self.assert_clean(self.read_all(self.dout))

    def test_excluded_after_recorded(self):
        self.own_session()
        self.client_session()
        self.assertEqual(self.run_default(["all"])[0], 0)
        self.assertIn(CSID[:8], self.digest())
        self.exclude(OTHER_CWD)
        self.assertEqual(self.run_default(["all"])[0], 0)
        self.assert_clean(self.digest())

    def test_excluded_parent_folder(self):
        self.own_session()
        self.client_session(cwd=str(Path(OTHER_CWD) / "sub"))  # session run in a subfolder
        self.exclude(OTHER_CWD)
        self.assertEqual(self.run_default(["all"])[0], 0)
        self.assert_clean(self.digest())

    def test_last_skips_excluded_session(self):
        self.own_session(hours_ago=2)
        self.client_session(hours_ago=0.5)  # most recent, but excluded
        self.exclude(OTHER_CWD)
        rc, _, _ = self.run_default(["last", "--current-session", SID3])
        self.assertEqual(rc, 0)
        txt = self.digest()
        self.assertIn(SID[:8], txt)
        self.assert_clean(txt)

    def test_last_without_sid_skips_newest_across_projects(self):
        self.own_session(sid=SID, hours_ago=3)
        self.own_session(sid=SID3, hours_ago=2)
        self.client_session(hours_ago=1)
        newest = self.other / (CSID + ".jsonl")
        os.utime(newest, (time.time() + 60, time.time() + 60))  # the "current" session
        self.run_default(["last"])
        txt = self.digest()
        self.assertIn(SID3[:8], txt)
        self.assertNotIn(CSID[:8], txt)

    def test_no_cwd_fails_closed(self):
        self.recent_session()  # no working folder recorded: cannot be checked
        rc, out, _ = self.run_default(["all"])
        self.assertEqual(rc, 3)
        self.assertFalse((self.dout / "digest.md").exists())

    def test_unreadable_exclude_list_fails_closed(self):
        self.own_session()
        self.dd.mkdir(parents=True, exist_ok=True)
        (self.dd / "ai-log-exclude.txt").mkdir()
        self.assertEqual(self.run_default(["all"])[0], 3)

    def test_explicit_root_still_honours_exclude(self):
        self.own_session()
        self.exclude(CWD)
        rc, _, _ = self.run_default(["all", "--root", str(self.root), "--out", str(self.out)])
        self.assertEqual(rc, 3)
        self.assertFalse((self.out / "digest.md").exists())

    def test_explicit_root_and_out(self):
        self.own_session()
        self.client_session()
        rc, _, _ = self.run_default(["all", "--root", str(self.other), "--out", str(self.out)])
        self.assertEqual(rc, 0)
        txt = (self.out / "digest.md").read_text(encoding="utf-8")
        self.assertIn(CSID[:8], txt)
        self.assertNotIn(SID[:8], txt)
        self.assertFalse(self.dout.exists())

    def test_linked_project_folder_skipped(self):
        self.own_session()
        outside = self.tmp / "elsewhere"
        outside.mkdir()
        if not make_dir_link(self.projects / "linked", outside):
            self.skipTest("no symlink/junction support")
        write_jsonl(outside / (SID3 + ".jsonl"), [
            user_text(iso(datetime.now(timezone.utc)), cwd=CWD),
            asst("l1", iso(datetime.now(timezone.utc)))])
        self.run_default(["all"])
        self.assertNotIn(SID3[:8], self.digest())

    def test_no_common_refuses(self):
        self.own_session()
        with mock.patch.object(ur, "common", None):
            rc, out, _ = self.run_default(["all"])
            self.assertEqual(rc, 1)
            self.assertIn("no_common", out)
            rc, out, _ = self.run_default(["all", "--out", str(self.out)])
            self.assertEqual(rc, 1)
        self.assertFalse(self.dout.exists())
        self.assertFalse((self.out / "digest.md").exists())

    def test_logging_off_does_not_block_manual_run(self):
        # consistent with usage_report: the OFF switch silences the hooks; an explicit manual run
        # still works (the exclude list is what keeps a project out)
        self.own_session()
        os.environ["AGENT_STACK_LOG"] = "off"
        self.assertEqual(self.run_default(["all"])[0], 0)

    def test_sessions_are_streamed(self):
        self.own_session()
        it = td.iter_sessions(None)
        self.assertIsInstance(it, types.GeneratorType)
        self.assertEqual([p[0].sid for p in it], [SID])

    def test_no_default_worklog(self):
        self.own_session()
        self.assertIsNone(td._parse_args([])["worklog"])
        self.assertEqual(self.run_default(["all"])[0], 0)

    def test_machine_read_lines_match_command_and_agent(self):
        # /token-review and token-analyst match these printed lines word for word
        common = HERE.parent.parent
        cmd, agent = common / "commands" / "token-review.md", common / "agents" / "token-analyst.md"
        if not (cmd.is_file() and agent.is_file()):
            self.skipTest("command/agent files not in this copy")
        c, a = cmd.read_text(encoding="utf-8"), agent.read_text(encoding="utf-8")
        self.assertIn("`" + td.DIGEST_LINE + "<path>`", c)
        self.assertIn("`" + td.BARRIER_OK + "`", c)
        self.assertIn("`" + td.REPORT_LINE + "usage\\advice\\<name>`", a)
        self.assertEqual((td.DIGEST_LINE, td.REPORT_LINE, td.BARRIER_OK),
                         ("Digest: ", "Report file: ", "Barrier: ok"))

    def test_no_machine_paths_in_module(self):
        # no drive-letter absolute path, user-profile path or project-folder slug ("<drive>--x")
        src = SCRIPT.read_text(encoding="utf-8")
        pat = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\|/)+\w|[\\/](?:users|home)[\\/]|"
                         r"appdata|(?<![A-Za-z0-9])[A-Za-z]--\w", re.IGNORECASE)
        self.assertEqual(pat.findall(src), [])
        for bad in ("C:\\work\\demo", "/home/someone/x", PROJ, "AppData"):  # pattern self-check
            self.assertTrue(pat.search(bad), bad)

    # Task P4-6f: subagent folders, excluded/home file labels and masking in the digest; the
    # digest output gets the reparse-point check of the other outputs.

    def reads_session(self, *paths, cwd=CWD):
        t = datetime.now(timezone.utc) - timedelta(hours=1)
        rows = [user_text(iso(t), cwd=cwd)]
        for i, p in enumerate(paths):
            rows.append(asst(f"q{i}", iso(t + timedelta(seconds=i + 1)), text=False, cwd=cwd,
                             tools=[read(f"q{i}{k}", p) for k in range(3)]))
        write_jsonl(self.root / (SID + ".jsonl"), rows)

    def test_subagent_folder_excludes_session(self):
        self.own_session()
        self.client_session(cwd=CWD)  # main runs in a plain folder ...
        write_jsonl(self.other / CSID / "subagents" / "agent-z2.jsonl", [  # ... an agent does not
            user_text(iso(datetime.now(timezone.utc) - timedelta(minutes=20)), cwd=OTHER_CWD)])
        self.exclude(OTHER_CWD)
        self.assertEqual(self.run_default(["all"])[0], 0)
        self.assert_clean(self.read_all(self.dout))

    def test_excluded_and_profile_labels(self):
        self.reads_session(str(Path(OTHER_CWD) / f"{CLIENT}_plan.md"),
                           str(self.home / "notes.txt"),
                           str(self.home.parent / "someone" / "todo.txt"))
        self.exclude(OTHER_CWD)
        self.assertEqual(self.run_default(["all"])[0], 0)
        txt = self.digest()
        self.assert_clean(txt)
        self.assertIn(ur.EXCLUDED_LABEL, txt)
        self.assertIn(f"{ur.PROFILE_LABEL}/notes.txt", txt)
        self.assertIn(f"{ur.PROFILE_LABEL}/todo.txt", txt)
        self.assertNotIn(self.home.name + "/", txt)
        self.assertNotIn("someone", txt)

    def test_token_shaped_file_label_masked(self):
        self.reads_session(str(Path(CWD) / ("key-" + TOKENISH + ".txt")))
        self.assertEqual(self.run_default(["all"])[0], 0)
        txt = self.digest()
        self.assertNotIn(TOKENISH, txt)
        self.assertIn(td.MASK, txt)

    def test_out_through_link_refused(self):
        self.own_session()
        target = self.tmp / "elsewhere-advice"
        target.mkdir()
        (self.dd / "usage").mkdir(parents=True)
        if not make_dir_link(self.dout, target):
            self.skipTest("OS refused to create a directory symlink/junction")
        rc, out, _ = self.run_default(["all"])
        self.assertEqual((rc, out.strip()), (1, "Error: reparse_point"))
        rc, out, _ = self.run_default(["--commit"])
        self.assertEqual((rc, out.strip()), (1, "Error: reparse_point"))
        self.assertEqual(list(target.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
