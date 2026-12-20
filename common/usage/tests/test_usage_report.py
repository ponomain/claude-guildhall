"""Tests for usage_report.py. Only synthetic transcripts in temp folders.

The home folder and AGENT_STACK_DATA point at a temp folder, so nothing under the real ~/.claude
is read or written.
"""
import contextlib
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "usage_report.py"
COMMON = HERE.parent.parent / "hooks" / "agent_stack_common.py"
sys.path.insert(0, str(HERE.parent))
import usage_report as ur  # noqa: E402

sys.path.insert(0, str(HERE.parent.parent / "hooks" / "tests"))
from _isolation import isolated_env  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
SID2 = "99999999-2222-3333-4444-555555555555"
MARK = "SECRETMARKER"  # must never appear in any output
CWD = "C:\\work\\demo" if os.name == "nt" else "/work/demo"  # synthetic session cwd
PROJ = "C--work-demo"  # synthetic project folder name
OTHER_CWD = "C:\\work\\other" if os.name == "nt" else "/work/other"
OTHER_PROJ = "C--work-other"


def asst(mid, ts, model="claude-opus-5-5", inp=10, out=100, cw=1000, cr=5000,
         tools=(), side=False, text=True, cwd=None):
    content = []
    if text:
        content.append({"type": "text", "text": MARK + "-assistant-text"})
    for tid, name, inpt in tools:
        content.append({"type": "tool_use", "id": tid, "name": name, "input": inpt})
    row = {"type": "assistant", "timestamp": ts, "isSidechain": side,
           "uuid": "u-" + mid + ts, "requestId": "r-" + mid,
           "message": {"id": mid, "model": model, "content": content,
                       "usage": {"input_tokens": inp, "output_tokens": out,
                                 "cache_creation_input_tokens": cw,
                                 "cache_read_input_tokens": cr}}}
    if cwd is not None:
        row["cwd"] = cwd
    return row


def tool_result(tid, ts, size, as_list=False):
    body = MARK + "-result-" + "x" * max(0, size - len(MARK) - 8)
    c = [{"type": "text", "text": body}] if as_list else body
    return {"type": "user", "timestamp": ts,
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": c}]}}


def user_text(ts, cwd=None):
    row = {"type": "user", "timestamp": ts,
           "message": {"role": "user", "content": MARK + "-user-prompt"}}
    if cwd is not None:
        row["cwd"] = cwd
    return row


def write_jsonl(path, rows, extra_lines=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
        for line in extra_lines:
            f.write(line + "\n")


def build_session(root, sid=SID, cwd=None):
    """Main: 2 real calls (one over 2 rows), 1 synthetic, 1 bad line; agent a1 opus, [wl:alpha],
    1 tool; a2 sonnet, untagged. A given `cwd` goes on the first user row."""
    main = [
        user_text("2026-11-20T10:00:00Z", cwd=cwd),
        asst("m1", "2026-11-20T10:00:05Z", out=50,
             tools=[("t1", "Read", {"file_path": "C:\\proj\\src\\" + MARK + "a.py"})]),
        # same message id streamed again with larger output: counted once
        asst("m1", "2026-11-20T10:00:06Z", out=120, text=False),
        tool_result("t1", "2026-11-20T10:00:07Z", 4000),
        asst("m2", "2026-11-20T10:01:00Z", inp=20, out=200, cw=2000, cr=150000,
             tools=[("t2", "Read", {"file_path": "C:\\proj\\src\\" + MARK + "a.py"}),
                    ("t3", "Bash", {"command": MARK + "-command"}),
                    ("t4", "Agent", {"description": "d", "prompt": MARK + "-prompt"})]),
        tool_result("t2", "2026-11-20T10:01:01Z", 4000, as_list=True),
        tool_result("t3", "2026-11-20T10:01:02Z", 30000),
        tool_result("t4", "2026-11-20T10:05:00Z", 900),
        asst("syn", "2026-11-20T10:05:01Z", model="<synthetic>", inp=0, out=0, cw=0, cr=0),
        {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-11-20T10:06:00Z",
         "content": MARK + "-compact", "compactMetadata": {"trigger": "auto", "preTokens": 170000,
                                                          "postTokens": 20000}},
        asst("m3", "2026-11-20T10:10:00Z", inp=5, out=10, cw=100, cr=1000),
    ]
    base = root / sid
    write_jsonl(root / (sid + ".jsonl"), main, extra_lines=["{not json " + MARK])
    sub = base / "subagents"
    write_jsonl(sub / "agent-a1.jsonl", [
        user_text("2026-11-20T10:01:05Z"),
        asst("s1", "2026-11-20T10:01:10Z", inp=3, out=300, cw=3000, cr=10000, side=True,
             tools=[("x1", "Grep", {"pattern": MARK})]),
        tool_result("x1", "2026-11-20T10:01:11Z", 500),
        asst("s2", "2026-11-20T10:02:10Z", inp=3, out=30, cw=300, cr=12000, side=True),
    ])
    (sub / "agent-a1.meta.json").write_text(json.dumps({
        "agentType": "local-ai-app-tech-lead", "description": "Build thing [wl:alpha]",
        "model": "opus", "finished": True}), encoding="utf-8")
    write_jsonl(sub / "agent-a2.jsonl", [
        asst("s3", "2026-11-20T10:03:00Z", model="claude-sonnet-4-5", inp=1, out=10,
             cw=10, cr=100, side=True),
    ])
    (sub / "agent-a2.meta.json").write_text(json.dumps({
        "agentType": "Explore", "description": "Look around", "model": "sonnet"}),
        encoding="utf-8")
    return root / (sid + ".jsonl")


def make_dir_link(link: Path, target: Path) -> bool:
    """Directory symlink, else (Windows) a junction; False if the OS refuses both."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError, AttributeError):
        pass
    if os.name == "nt":
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
            return True
        except (OSError, ImportError, AttributeError):
            pass
    return False


def read_index(out):
    raw = (Path(out) / "index.csv").read_bytes().decode("utf-8-sig")
    r = csv.DictReader(io.StringIO(raw))
    return r.fieldnames, list(r)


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
        # hard guard: never touch the real profile
        self.assertEqual(Path.home(), self.home)
        self.assertEqual(ur.projects_dir(), self.projects)
        self.root = self.projects / PROJ
        self.out = self.tmp / "usage"
        self.root.mkdir(parents=True)
        self.out.mkdir()
        self.path = build_session(self.root, cwd=CWD)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def exclude(self, *roots):
        self.dd.mkdir(parents=True, exist_ok=True)
        (self.dd / "ai-log-exclude.txt").write_text("".join(r + "\n" for r in roots), encoding="utf-8")

    def all_output_text(self):
        parts = []
        for p in self.out.rglob("*"):
            if p.is_file():
                parts.append(p.read_text(encoding="utf-8-sig", errors="replace"))
        return "\n".join(parts)


class TestParsing(Base):
    def test_dedup_and_synthetic(self):
        s = ur.analyze_session(self.path)
        m = s.main
        self.assertEqual(m.calls, 3)
        self.assertEqual(m.tokens, [10 + 20 + 5, 120 + 200 + 10, 1000 + 2000 + 100,
                                    5000 + 150000 + 1000])
        self.assertEqual(m.bad_lines, 1)

    def test_eff_formula(self):
        # unit: Sonnet 5.5 input tokens ($2/M); default model is the unit model, agent -> 5m
        self.assertAlmostEqual(ur.eff([10, 20, 100, 1000]),
                               10 * 1 + 20 * 5 + 100 * 1.25 + 1000 * 0.05)
        self.assertAlmostEqual(ur.eff([1_000_000, 0, 0, 0], "claude-opus-5-5"), 2_000_000)
        cases = {  # model: (input, output, write 5m, write 1h, read) in USD per 1M
            "claude-opus-5-5": (4, 20, 5, 8, 0.20), "claude-sonnet-5-5": (2, 10, 2.5, 4, 0.10),
            "claude-sonnet-5": (2, 10, 2.5, 4, 0.20),
            "claude-haiku-4-5-20251001": (1, 5, 1.25, 2, 0.10),
            "claude-fable-5-2": (8, 40, 10, 16, 0.20),
            "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.20, 0.01)}
        for model, p in cases.items():
            t = (1000, 200, 3000, 50000)
            want = (1000 * p[0] + 200 * p[1] + 1000 * p[2] + 2000 * p[3] + 50000 * p[4]) / 2
            self.assertAlmostEqual(ur.eff(t, model, split=(1000, 2000)), want, msg=model)
        self.assertEqual(ur.base_model("claude-sonnet-5-5"), "claude-sonnet-5-5")
        self.assertEqual(ur.base_model("claude-sonnet-5"), "claude-sonnet-5")
        self.assertIsNone(ur.base_model("claude-sonnet-5-9"))
        self.assertIsNone(ur.base_model("claude-opus-4-1"))

    def test_haiku_5_5_tier(self):
        lo = ur.eff((100_000, 0, 0, 0), "claude-haiku-5-5")
        hi = ur.eff((100_001, 0, 0, 0), "claude-haiku-5-5")
        self.assertAlmostEqual(lo, 100_000 * 0.10 / 2)
        self.assertAlmostEqual(hi, 100_001 * 0.50 / 2)
        # prompt = input + cache write + cache read
        self.assertAlmostEqual(ur.eff((10, 0, 0, 100_000), "claude-haiku-5-5"),
                               (10 * 0.50 + 100_000 * 0.05) / 2)

    def test_cache_write_split_defaults(self):
        t = (0, 0, 1000, 0)
        self.assertAlmostEqual(ur.eff(t, main=False), 1000 * 2.5 / 2)       # agent -> 5m
        self.assertAlmostEqual(ur.eff(t, main=True), 1000 * 4 / 2)          # main -> 1h
        # explicit split; the unexplained remainder follows the default
        self.assertAlmostEqual(ur.eff(t, main=False, split=(0, 600)),
                               (600 * 4 + 400 * 2.5) / 2)
        self.assertAlmostEqual(ur.eff(t, main=True, split=(600, 0)),
                               (600 * 2.5 + 400 * 4) / 2)

    def test_split_clamped_to_cache_write(self):
        # a malformed split larger than cache_creation_input_tokens neither inflates
        # the number nor overflows float (crash of the digest / report)
        self.assertEqual(ur.split_write(100, (10**400, 0), False), (100, 0))
        self.assertEqual(ur.split_write(100, (60, 10**6), True), (60, 40))
        self.assertAlmostEqual(ur.eff((0, 0, 100, 0), split=(0, 10**6)), 100 * 4 / 2)
        self.assertAlmostEqual(ur.eff((0, 0, 100, 0), split=(10**400, 10**400)), 100 * 2.5 / 2)
        self.assertEqual(ur.split_write(0, (5, 5), False), (0, 0))

    def test_split_read_from_record_and_unknown_model(self):
        rows = [asst("q1", "2026-11-20T10:00:00Z", model="claude-sonnet-5-5", inp=0, out=0,
                     cw=1000, cr=0),
                asst("q2", "2026-11-20T10:01:00Z", model="claude-mystery-9", inp=1000, out=0,
                     cw=0, cr=0),
                asst("q3", "2026-11-20T10:02:00Z", model="<synthetic>", inp=0, out=0, cw=0, cr=0),
                asst("q4", "2026-11-20T10:03:00Z", model="<synthetic>", inp=100, out=0,
                     cw=0, cr=0)]
        rows[0]["message"]["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": 1000,
                                                         "ephemeral_1h_input_tokens": 0}
        sid = "99999999-2222-3333-4444-555555555555"
        p = self.root / (sid + ".jsonl")
        write_jsonl(p, rows)
        s = ur.analyze_session(p)
        self.assertEqual(s.main.calls, 3)                    # zero-usage synthetic skipped
        self.assertAlmostEqual(s.main.eff, 1000 * 2.5 / 2 + 1000 * 1 + 100 * 1)
        self.assertEqual(dict(s.unknown), {"claude-mystery-9": 1, "<synthetic>": 1})
        rp = ur.write_session_report(p, self.out)
        txt = rp.read_text(encoding="utf-8")
        self.assertIn("Unknown models: 2 calls", txt)
        self.assertIn("claude-mystery-9", txt)
        self.assertIn("formula version 2", txt)

    def test_summary_skips_other_formula_versions(self):
        ur.write_session_report(self.path, self.out)
        rows = ur._read_index(self.out)
        old = dict(rows[0], session_id="00000000-old", eff_tokens="999999999")
        old.pop("eff_formula")
        ur.update_index(self.out, old)
        shutil.copy(self.path, self.root / "00000000-old.jsonl")  # its transcript still exists
        txt = ur.build_summary(self.out)
        cur = float(rows[0]["eff_tokens"])
        self.assertIn(f"total eff. tokens: {ur._n(cur)};", txt)
        self.assertIn("Not counted: 1 session(s) computed by another formula version", txt)
        # shown in its own block, never in the current-formula tables
        head, block = txt.split(ur.OLD_BLOCK_TITLE, 1)
        self.assertNotIn("00000000", head)
        self.assertIn("00000000", block)

    def test_context(self):
        m = ur.analyze_session(self.path).main
        self.assertEqual(m.max_ctx, 20 + 2000 + 150000)

    def test_subagents_and_tags(self):
        s = ur.analyze_session(self.path)
        self.assertEqual(len(s.agents), 2)
        a1 = next(a for a in s.agents if a.agent_type == "local-ai-app-tech-lead")
        self.assertEqual(a1.tag, "alpha")
        self.assertEqual(a1.calls, 2)
        self.assertEqual(a1.tool_calls, 1)
        a2 = next(a for a in s.agents if a.agent_type == "Explore")
        self.assertIsNone(a2.tag)
        groups = ur.group_by_tag(s)
        self.assertIn("alpha", groups)
        self.assertIn(None, groups)

    def test_tool_sizes_and_repeats(self):
        s = ur.analyze_session(self.path)
        sizes = ur.tool_sizes(s)
        self.assertEqual(sizes["Bash"], 30000)
        self.assertEqual(sizes["Read"], 8000)
        reps = ur.repeated_reads(s)
        self.assertEqual(len(reps), 1)
        name, n = reps[0]
        self.assertEqual(n, 2)
        self.assertEqual(name, "src/" + MARK + "a.py")

    def test_compaction_from_transcript(self):
        s = ur.analyze_session(self.path)
        self.assertEqual(s.compactions, [("2026-11-20T10:06:00Z", "auto", 170000)])

    def test_tag_regex(self):
        self.assertEqual(ur.find_tag("x [wl:abc-1.2_z] y"), "abc-1.2_z")
        self.assertIsNone(ur.find_tag("x [wl:] y"))
        self.assertIsNone(ur.find_tag(None))


class TestReport(Base):
    def run_report(self):
        return ur.write_session_report(self.path, self.out)

    def test_report_written_and_no_leak(self):
        rp = self.run_report()
        self.assertTrue(rp.exists())
        self.assertTrue(rp.name.endswith("_11111111.md"))
        txt = rp.read_text(encoding="utf-8")
        self.assertIn("Totals", txt)
        self.assertIn("Build thing [wl:alpha]", txt)  # descriptions are allowed
        self.assertIn(MARK + "a.py", txt)  # file names (repeated read) allowed
        # nothing else from content may leak
        for bad in ("-assistant-text", "-result-", "-user-prompt", "-command",
                    "-prompt", "-compact", "{not json", "C:\\proj", "proj\\src"):
            self.assertNotIn(bad, self.all_output_text(), bad)

    def test_observations(self):
        txt = self.run_report().read_text(encoding="utf-8")
        self.assertIn("Main dialog share", txt)   # main share > 30%
        self.assertIn("repeatedly", txt.lower())
        self.assertIn("opus", txt)

    def test_index_replaced_on_rerun(self):
        self.run_report()
        self.run_report()
        raw = (self.out / "index.csv").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["session_id"], SID)
        self.assertIn("local-ai-app-tech-lead=", rows[0]["by_agent_type"])
        self.assertIn("alpha=", rows[0]["by_tag"])
        self.assertEqual(len(list((self.out / "reports").glob("*.md"))), 1)

    def test_summary(self):
        self.run_report()
        txt = ur.build_summary(self.out)
        self.assertIn("local-ai-app-tech-lead", txt)
        self.assertIn("alpha", txt)
        self.assertNotIn(MARK + "-", txt)

    def test_all(self):
        build_session(self.root, SID2, cwd=CWD)
        n = ur.run_all(self.root, self.out)
        self.assertEqual(n, 2)
        self.assertEqual(len(list((self.out / "reports").glob("*.md"))), 2)

    def test_index_project_column(self):
        self.run_report()
        fields, rows = read_index(self.out)
        self.assertIn("project", fields)
        self.assertEqual(rows[0]["project"], PROJ)
        self.assertNotIn(str(self.tmp), (self.out / "index.csv").read_text(encoding="utf-8-sig"))
        self.assertNotIn(CWD, self.all_output_text())


FORK = "22222222-2222-3333-4444-555555555555"


def build_fork(root, parent=SID, sid=FORK, cwd=None):
    """Fork of `parent`: copies parent's main rows m1/m2 and agent a1 (without meta),
    adds its own call m9 and an own agent without meta."""
    rows = [
        {"type": "derived-from", "v": 1, "sessionId": sid, "sessions": [
            {"type": "claude_code_session", "id": parent, "via": "resume"},
            {"type": "claude_code_session", "id": "33333333-0000-0000-0000-000000000000",
             "via": "launch"},
            {"type": "claude_code_session", "id": parent, "via": "fork"}]},
        user_text("2026-11-20T10:00:00Z", cwd=cwd),
        asst("m1", "2026-11-20T10:00:05Z", out=50,
             tools=[("t1", "Read", {"file_path": "C:\\proj\\src\\a.py"})]),
        asst("m1", "2026-11-20T10:00:06Z", out=120, text=False),
        tool_result("t1", "2026-11-20T10:00:07Z", 4000),
        asst("m2", "2026-11-20T10:01:00Z", inp=20, out=200, cw=2000, cr=150000,
             tools=[("t2", "Read", {"file_path": "C:\\proj\\src\\a.py"})]),
        tool_result("t2", "2026-11-20T10:01:01Z", 4000),
        {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-11-20T10:06:00Z",
         "compactMetadata": {"trigger": "auto", "preTokens": 170000}},
        {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-11-21T09:30:00Z",
         "compactMetadata": {"trigger": "manual", "preTokens": 9000}},
        asst("m9", "2026-11-21T09:00:00Z", inp=7, out=70, cw=700, cr=7000,
             tools=[("t9", "Bash", {"command": MARK})]),
        tool_result("t9", "2026-11-21T09:00:01Z", 600),
    ]
    write_jsonl(root / (sid + ".jsonl"), rows)
    sub = root / sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    shutil.copy(root / parent / "subagents" / "agent-a1.jsonl", sub / "agent-a1.jsonl")
    write_jsonl(sub / "agent-zz.jsonl", [
        asst("z1", "2026-11-21T09:01:00Z", inp=1, out=5, cw=5, cr=50, side=True)])
    return root / (sid + ".jsonl")


class TestFork(Base):
    def setUp(self):
        super().setUp()
        self.fork = build_fork(self.root, cwd=CWD)

    def test_fork_calls_attributed_to_parent(self):
        s = ur.analyze_session(self.fork)
        self.assertEqual(s.parent_sessions, [SID])
        self.assertEqual(s.main.calls, 1)
        self.assertEqual(s.main.tokens, [7, 70, 700, 7000])
        self.assertEqual(s.main.parent_calls, 2)
        self.assertEqual(s.parent_calls, 2 + 2)  # main m1, m2 + agent a1 s1, s2
        self.assertEqual(ur.tool_sizes(s), {"Bash": 600})
        self.assertEqual(ur.repeated_reads(s), [])
        # the copied compaction belongs to the parent, the own one stays
        self.assertEqual(s.compactions, [("2026-11-21T09:30:00Z", "manual", 9000)])

    def test_parent_unchanged(self):
        s = ur.analyze_session(self.path)
        self.assertEqual(s.main.calls, 3)
        self.assertEqual(s.parent_calls, 0)

    def test_agent_labels(self):
        s = ur.analyze_session(self.fork)
        copy = next(a for a in s.agents if a.copied_from)
        self.assertEqual(copy.copied_from, SID)
        self.assertEqual(copy.agent_type, "local-ai-app-tech-lead")
        self.assertEqual(copy.calls, 0)
        own = next(a for a in s.agents if not a.copied_from)
        self.assertEqual(own.agent_type, ur.NO_META)
        self.assertEqual(own.calls, 1)

    def test_report_and_index(self):
        rp = ur.write_session_report(self.fork, self.out)
        txt = rp.read_text(encoding="utf-8")
        self.assertIn("parent session", txt)
        self.assertIn(SID[:8], txt)
        self.assertIn("copy", txt)
        self.assertNotIn(MARK, self.all_output_text())
        rows = list(csv.DictReader(io.StringIO(
            (self.out / "index.csv").read_bytes().decode("utf-8-sig"))))
        self.assertEqual(rows[0]["parent_session"], SID)
        self.assertEqual(rows[0]["parent_calls"], "4")
        self.assertNotIn("?=", rows[0]["by_agent_type"])

    def test_hook_on_fork(self):
        ur.hook_main(json.dumps({"hook_event_name": "SessionEnd", "reason": "clear",
                                 "session_id": FORK, "transcript_path": str(self.fork)}).encode(),
                     out_dir=self.out)
        self.assertIn("parent session", next((self.out / "reports").glob("*_22222222.md"))
                      .read_text(encoding="utf-8"))


class TestHook(Base):
    def hook(self, payload, raw=None):
        data = raw if raw is not None else json.dumps(payload).encode("utf-8")
        return ur.hook_main(data, out_dir=self.out)

    def test_precompact_marks_kept_across_reruns(self):
        self.hook({"hook_event_name": "PreCompact", "trigger": "manual", "session_id": SID,
                   "transcript_path": str(self.path)})
        self.hook({"hook_event_name": "PreCompact", "trigger": "auto", "session_id": SID,
                   "transcript_path": str(self.path)})
        ur.write_session_report(self.path, self.out)  # plain rerun keeps marks
        state = json.loads((self.out / "state" / (SID + ".json")).read_text(encoding="utf-8"))
        self.assertEqual([c["trigger"] for c in state["compactions"]], ["manual", "auto"])
        self.assertEqual(state["compactions"][0]["context"], 5 + 100 + 1000)
        txt = next((self.out / "reports").glob("*.md")).read_text(encoding="utf-8")
        self.assertIn("PreCompact hook marks: 2", txt)
        log = (self.out / "hook-events.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(log), 2)
        self.assertIn("PreCompact\tmanual\t" + SID + "\tyes", log[0])

    def test_sessionend(self):
        self.hook({"hook_event_name": "SessionEnd", "reason": "clear", "session_id": SID,
                   "transcript_path": str(self.path)})
        self.assertEqual(len(list((self.out / "reports").glob("*.md"))), 1)

    def test_foreign_path_rejected(self):
        other = self.tmp / "elsewhere" / (SID + ".jsonl")
        build_session(other.parent)
        self.hook({"hook_event_name": "SessionEnd", "reason": "other", "session_id": SID,
                   "transcript_path": str(other)})
        self.assertFalse((self.out / "reports").exists())
        err = (self.out / "errors.log").read_text(encoding="utf-8")
        self.assertEqual(len(err.splitlines()), 1)
        self.assertNotIn("elsewhere", err)

    def test_traversal_rejected(self):
        evil = str(self.root / ".." / ".." / "elsewhere" / (SID + ".jsonl"))
        self.hook({"hook_event_name": "SessionEnd", "session_id": SID, "transcript_path": evil})
        self.assertFalse((self.out / "reports").exists())

    def test_dotdot_inside_projects_rejected(self):
        # `..` is refused even when the resolved path would land in a valid project folder
        sneaky = str(self.projects / OTHER_PROJ / ".." / PROJ / (SID + ".jsonl"))
        self.hook({"hook_event_name": "SessionEnd", "session_id": SID, "transcript_path": sneaky})
        self.assertFalse((self.out / "reports").exists())
        self.assertIn("outside_root", (self.out / "errors.log").read_text(encoding="utf-8"))

    def test_other_project_accepted(self):
        p = build_session(self.projects / OTHER_PROJ, cwd=OTHER_CWD)
        self.hook({"hook_event_name": "SessionEnd", "reason": "other", "session_id": SID,
                   "transcript_path": str(p), "cwd": OTHER_CWD})
        _, rows = read_index(self.out)
        self.assertEqual([r["project"] for r in rows], [OTHER_PROJ])
        self.assertFalse((self.out / "errors.log").exists())

    def test_default_out_is_data_dir(self):
        ur.hook_main(json.dumps({"hook_event_name": "SessionEnd", "session_id": SID,
                                 "transcript_path": str(self.path)}).encode())
        self.assertEqual(ur.default_out(), self.dd / "usage")
        self.assertEqual(len(list((self.dd / "usage" / "reports").glob("*.md"))), 1)
        self.assertTrue((self.dd / "usage" / "index.csv").is_file())

    def test_garbage_stdin(self):
        self.hook(None, raw=b"\xff\xfe not json " + MARK.encode())
        self.hook(None, raw=b"")
        err = (self.out / "errors.log").read_text(encoding="utf-8")
        self.assertNotIn(MARK, err)
        log = (self.out / "hook-events.log").read_text(encoding="utf-8")
        self.assertNotIn(MARK, log)

    def test_missing_transcript_logged(self):
        self.hook({"hook_event_name": "SessionEnd", "reason": "logout", "session_id": SID,
                   "transcript_path": str(self.root / "nope.jsonl")})
        log = (self.out / "hook-events.log").read_text(encoding="utf-8")
        self.assertIn("\tno", log)

    def _copy_layout(self, with_common=True) -> Path:
        """<d>/usage/usage_report.py (+ <d>/hooks/agent_stack_common.py), as in the repo."""
        d = self.tmp / ("copy" if with_common else "copy-nocommon")
        (d / "usage").mkdir(parents=True)
        shutil.copy(SCRIPT, d / "usage" / "usage_report.py")
        if with_common:
            (d / "hooks").mkdir()
            shutil.copy(COMMON, d / "hooks" / "agent_stack_common.py")
        return d

    def _run_cli_hook(self, script: Path, data: bytes, extra=()):
        t0 = time.monotonic()
        # env: inherits the patched USERPROFILE/HOME/AGENT_STACK_DATA (temp folders only)
        p = subprocess.run([sys.executable, "-I", "-B", str(script), "--hook", *extra],
                           input=data, capture_output=True, timeout=60, cwd=str(self.home))
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"")
        self.assertEqual(p.stderr, b"")
        self.assertLess(time.monotonic() - t0, 10)

    def test_cli_hook_silent_exit0(self):
        d = self._copy_layout()
        cases = [b"not json", json.dumps({"hook_event_name": "PreCompact", "trigger": "auto",
                                          "session_id": SID,
                                          "transcript_path": str(self.path)}).encode(),
                 b""]
        for data in cases:
            # --root/--out are ignored on the hook path
            self._run_cli_hook(d / "usage" / "usage_report.py", data,
                               ("--root", str(self.tmp), "--out", str(d)))
        usage = self.dd / "usage"
        self.assertEqual(len(list((usage / "reports").glob("*.md"))), 1)
        self.assertTrue((usage / "hook-events.log").exists())
        _, rows = read_index(usage)
        self.assertEqual(rows[0]["project"], PROJ)
        self.assertFalse((d / "reports").exists())
        self.assertFalse((d / "usage" / "reports").exists())

    def test_cli_hook_without_common_writes_nothing(self):
        d = self._copy_layout(with_common=False)
        self._run_cli_hook(d / "usage" / "usage_report.py", json.dumps(
            {"hook_event_name": "SessionEnd", "session_id": SID,
             "transcript_path": str(self.path)}).encode())
        self.assertFalse(self.dd.exists())
        self.assertEqual([p.name for p in (d / "usage").iterdir()], ["usage_report.py"])


class TestResolveRoot(Base):
    def rejected(self, tp):
        with self.assertRaises(ur.Rejected) as cm:
            ur.resolve_root(tp)
        return cm.exception.code

    def test_own_and_other_project_accepted(self):
        self.assertEqual(ur.resolve_root(str(self.path)), self.root.resolve())
        p = build_session(self.projects / OTHER_PROJ, cwd=OTHER_CWD)
        self.assertEqual(ur.resolve_root(str(p)), (self.projects / OTHER_PROJ).resolve())

    def test_relative_rejected(self):
        self.assertEqual(self.rejected(str(Path(PROJ) / (SID + ".jsonl"))), "relative_path")

    def test_outside_projects_rejected(self):
        p = build_session(self.tmp / "elsewhere", cwd=CWD)
        self.assertEqual(self.rejected(str(p)), "outside_root")

    def test_directly_in_projects_rejected(self):
        p = build_session(self.projects, sid=SID2, cwd=CWD)
        self.assertEqual(self.rejected(str(p)), "outside_root")

    def test_nested_rejected(self):
        p = build_session(self.root / "deeper", cwd=CWD)
        self.assertEqual(self.rejected(str(p)), "outside_root")

    def test_dotdot_rejected(self):
        build_session(self.tmp / "elsewhere", cwd=CWD)
        self.assertEqual(self.rejected(str(self.root / ".." / ".." / ".." / ".." / "elsewhere"
                                           / (SID + ".jsonl"))), "outside_root")
        self.assertEqual(self.rejected(str(self.projects / OTHER_PROJ / ".." / PROJ
                                           / (SID + ".jsonl"))), "outside_root")

    def test_linked_project_folder_rejected(self):
        target = self.tmp / "elsewhere" / "proj"
        build_session(target, cwd=CWD)
        link = self.projects / "C--linked"
        if not make_dir_link(link, target):
            self.skipTest("OS refused to create a directory symlink/junction")
        self.assertEqual(self.rejected(str(link / (SID + ".jsonl"))), "outside_root")
        # --all skips it as well
        self.assertEqual(ur.run_all(None, self.out), 1)

    def test_linked_transcript_rejected(self):
        target = build_session(self.tmp / "elsewhere", cwd=CWD)
        link = self.projects / OTHER_PROJ / (SID + ".jsonl")
        link.parent.mkdir(parents=True)
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("OS refused to create a file symlink")
        self.assertEqual(self.rejected(str(link)), "outside_root")

    def test_name_and_existence_checks_kept(self):
        self.assertEqual(self.rejected(""), "no_path")
        self.assertEqual(self.rejected(None), "no_path")
        self.assertEqual(self.rejected(str(self.root / "nope.jsonl")), "bad_name")
        self.assertEqual(self.rejected(str(self.root / (SID + ".txt"))), "bad_name")
        self.assertEqual(self.rejected(str(self.root / (SID2 + ".jsonl"))), "not_found")


class TestPrivacySwitches(Base):
    def hook(self, **extra):
        payload = {"hook_event_name": "SessionEnd", "reason": "other", "session_id": SID,
                   "transcript_path": str(self.path)}
        payload.update(extra)
        ur.hook_main(json.dumps(payload).encode("utf-8"), out_dir=self.out)

    def assert_nothing_written(self):
        self.assertEqual(list(self.out.iterdir()), [])

    def test_excluded_project_not_written(self):
        self.exclude(CWD)
        self.hook()
        self.hook(cwd=CWD)
        self.assert_nothing_written()

    def test_excluded_subfolder_cwd(self):
        self.exclude(str(Path(CWD).parent))  # a parent root excludes everything under it
        self.hook()
        self.assert_nothing_written()

    def test_excluded_by_payload_cwd(self):
        self.exclude(OTHER_CWD)
        self.hook(cwd=str(Path(OTHER_CWD) / "sub"))
        self.assert_nothing_written()

    def test_not_excluded_written(self):
        self.exclude(OTHER_CWD)
        self.hook(cwd=CWD)
        _, rows = read_index(self.out)
        self.assertEqual(len(rows), 1)

    def test_unreadable_exclude_list_fails_closed(self):
        (self.dd / "ai-log-exclude.txt").mkdir(parents=True)  # exists but cannot be read
        self.hook(cwd=CWD)
        self.assert_nothing_written()
        self.assertEqual(ur.run_all(None, self.out), 0)
        self.assert_nothing_written()

    def test_unknown_cwd_fails_closed(self):
        p = build_session(self.projects / OTHER_PROJ)  # no cwd anywhere
        self.hook(transcript_path=str(p))
        self.assert_nothing_written()

    def test_off_file(self):
        self.dd.mkdir(parents=True)
        (self.dd / "OFF").touch()
        self.hook(cwd=CWD)
        self.hook(transcript_path="relative.jsonl")  # not even errors are logged
        self.assert_nothing_written()

    def test_off_env(self):
        os.environ["AGENT_STACK_LOG"] = "off"
        self.hook(cwd=CWD)
        self.assert_nothing_written()

    def test_common_missing_fails_closed(self):
        with mock.patch.object(ur, "common", None):
            self.hook(cwd=CWD)
            self.assertEqual(ur.run_all(None, self.out), 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ur.main([SID, "--out", str(self.out)]), 1)
        self.assert_nothing_written()

    def test_all_skips_excluded_only(self):
        build_session(self.projects / OTHER_PROJ, sid=SID2, cwd=OTHER_CWD)
        self.exclude(CWD)
        self.assertEqual(ur.run_all(None, self.out), 1)
        _, rows = read_index(self.out)
        self.assertEqual([r["project"] for r in rows], [OTHER_PROJ])
        names = [p.name for p in (self.out / "reports").iterdir()]
        self.assertEqual(len(names), 1)
        self.assertIn(SID2[:8], names[0])

    def test_out_through_link_refused(self):
        target = self.tmp / "elsewhere-out"
        target.mkdir()
        link = self.tmp / "linked-out"
        if not make_dir_link(link, target):
            self.skipTest("OS refused to create a directory symlink/junction")
        ur.hook_main(json.dumps({"hook_event_name": "SessionEnd", "session_id": SID,
                                 "transcript_path": str(self.path), "cwd": CWD}).encode(),
                     out_dir=link)
        self.assertEqual(list(target.iterdir()), [])


OLD_FIELDS = [f for f in ur.CSV_FIELDS if f != "project"]


class TestIndexUpgrade(Base):
    def write_old_index(self):
        row = {f: "" for f in OLD_FIELDS}
        row.update({"session_id": "aaaaaaaa-0000-0000-0000-000000000000", "start": "2026-11-01T10:00:00+00:00",
                    "eff_tokens": "1234", "eff_formula": "2", "calls": "7", "custom_note": "keep-me"})
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=OLD_FIELDS + ["custom_note"], lineterminator="\r\n")
        w.writeheader()
        w.writerow(row)
        (self.out / "index.csv").write_bytes(buf.getvalue().encode("utf-8-sig"))

    def test_old_index_upgraded(self):
        self.write_old_index()
        ur.write_session_report(self.path, self.out)
        fields, rows = read_index(self.out)
        self.assertIn("project", fields)
        self.assertIn("custom_note", fields)
        self.assertEqual(len(rows), 2)
        old = next(r for r in rows if r["session_id"].startswith("aaaaaaaa"))
        self.assertEqual((old["eff_tokens"], old["calls"], old["custom_note"], old["project"]),
                         ("1234", "7", "keep-me", ""))
        new = next(r for r in rows if r["session_id"] == SID)
        self.assertEqual(new["project"], PROJ)

    def test_old_index_summary_loads(self):
        self.write_old_index()
        # a row without the project column is checked via its transcript in any project folder
        shutil.copy(self.path, self.root / "aaaaaaaa-0000-0000-0000-000000000000.jsonl")
        txt = ur.build_summary(self.out)
        self.assertIn("Sessions: 1", txt)
        self.assertIn(ur.NO_PROJECT, txt)


class TestAllProjects(Base):
    def setUp(self):
        super().setUp()
        build_session(self.projects / OTHER_PROJ, sid=SID2, cwd=OTHER_CWD)

    def cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ur.main(list(args))
        return rc, buf.getvalue()

    def test_all_default_every_project(self):
        rc, _ = self.cli("--all", "--out", str(self.out))
        self.assertEqual(rc, 0)
        _, rows = read_index(self.out)
        self.assertEqual(sorted(r["project"] for r in rows), sorted([PROJ, OTHER_PROJ]))

    def test_all_explicit_root(self):
        self.cli("--all", "--root", str(self.root), "--out", str(self.out))
        _, rows = read_index(self.out)
        self.assertEqual([r["project"] for r in rows], [PROJ])

    def test_default_out(self):
        self.cli("--all")
        self.assertEqual(len(read_index(self.dd / "usage")[1]), 2)
        self.assertFalse((HERE.parent / "index.csv").exists())

    def test_single_session_found_in_any_project(self):
        rc, _ = self.cli(SID2, "--out", str(self.out))
        self.assertEqual(rc, 0)
        _, rows = read_index(self.out)
        self.assertEqual([r["project"] for r in rows], [OTHER_PROJ])

    def test_single_session_excluded(self):
        self.exclude(OTHER_CWD)
        rc, txt = self.cli(SID2, "--out", str(self.out))
        self.assertEqual(rc, 1)
        self.assertFalse((self.out / "index.csv").exists())

    def test_summary_groups_by_project(self):
        self.cli("--all", "--out", str(self.out))
        rc, txt = self.cli("--summary", "--out", str(self.out))
        self.assertEqual(rc, 0)
        self.assertIn("## By project", txt)
        section = txt.split("## By project", 1)[1].split("\n## ", 1)[0]
        self.assertIn(PROJ, section)
        self.assertIn(OTHER_PROJ, section)
        self.assertNotIn(str(self.tmp), txt)

    def test_summary_root_filters_project(self):
        self.cli("--all", "--out", str(self.out))
        _, txt = self.cli("--summary", "--root", str(self.projects / OTHER_PROJ), "--out", str(self.out))
        self.assertIn("Sessions: 1", txt)
        self.assertIn(OTHER_PROJ, txt)
        self.assertNotIn(PROJ, txt)

    # --summary re-checks the exclude list on every run: a project excluded
    # AFTER its rows were recorded is neither shown nor counted, failing closed like the hook.
    def test_summary_hides_project_excluded_after_recording(self):
        self.cli("--all", "--out", str(self.out))
        own = next(r for r in ur._read_index(self.out) if r["session_id"] == SID)
        self.exclude(OTHER_CWD)
        rc, txt = self.cli("--summary", "--out", str(self.out))
        self.assertEqual(rc, 0)
        self.assertNotIn(OTHER_PROJ, txt)
        self.assertNotIn(SID2[:8], txt)
        self.assertIn("Sessions: 1;", txt)
        self.assertIn(f"total eff. tokens: {ur._n(float(own['eff_tokens']))};", txt)
        self.assertNotIn(OTHER_PROJ, (self.out / "summary.md").read_text(encoding="utf-8"))
        _, txt = self.cli("--summary", "--root", str(self.projects / OTHER_PROJ),
                          "--out", str(self.out))
        self.assertNotIn(SID2[:8], txt)
        self.assertNotIn("Sessions: 1", txt)
        self.assertEqual(len(ur._read_index(self.out)), 2)  # the index itself is not rewritten

    def test_summary_hides_excluded_old_formula_rows(self):
        self.cli("--all", "--out", str(self.out))
        row = next(r for r in ur._read_index(self.out) if r["session_id"] == SID2)
        ur.update_index(self.out, dict(row, eff_formula="1"))
        self.exclude(OTHER_CWD)
        txt = ur.build_summary(self.out)
        self.assertNotIn(SID2[:8], txt)
        self.assertNotIn(ur.OLD_BLOCK_TITLE, txt)
        self.assertNotIn("Not counted", txt)

    def test_summary_fails_closed(self):
        self.cli("--all", "--out", str(self.out))
        (self.dd / "ai-log-exclude.txt").mkdir(parents=True)  # exists but cannot be read
        txt = ur.build_summary(self.out)
        for s in (PROJ, OTHER_PROJ, SID[:8], SID2[:8]):
            self.assertNotIn(s, txt)

    # Claude Code deletes old transcripts: the summary then decides from the folder hashes kept
    # in the session's state file, and still fails closed without them.
    def delete_other(self):
        self.cli("--all", "--out", str(self.out))
        (self.projects / OTHER_PROJ / (SID2 + ".jsonl")).unlink()

    def test_summary_keeps_row_whose_transcript_is_gone(self):
        self.delete_other()
        txt = ur.build_summary(self.out)
        self.assertIn(SID2[:8], txt)
        self.assertIn(SID[:8], txt)
        self.assertNotIn("Hidden:", txt)

    def test_state_stores_hashes_never_paths(self):
        self.delete_other()
        raw = (self.out / "state" / (SID2 + ".json")).read_text(encoding="utf-8")
        st = json.loads(raw)
        self.assertEqual(st["compactions"], [])
        self.assertTrue(st["folders"]["hashes"])
        low = raw.casefold()
        for part in ("work", "other", str(self.tmp).casefold(), OTHER_PROJ.casefold()):
            self.assertNotIn(part, low)

    def test_gone_transcript_hidden_when_excluded_later(self):
        self.delete_other()
        for root in (OTHER_CWD, str(Path(OTHER_CWD).parent), OTHER_CWD.upper() + os.sep):
            self.exclude(root)  # the folder itself, a parent (holds CWD too), another spelling
            self.assertNotIn(SID2[:8], ur.build_summary(self.out), root)
        self.exclude(OTHER_CWD)
        self.assertIn(SID[:8], ur.build_summary(self.out))
        self.exclude(OTHER_CWD + "x", str(Path(OTHER_CWD) / "sub"))  # neighbour / child: no match
        self.assertIn(SID2[:8], ur.build_summary(self.out))

    def test_gone_transcript_fails_closed(self):
        self.delete_other()
        (self.dd / "ai-log-exclude.txt").mkdir(parents=True)  # exists but cannot be read
        self.assertNotIn(SID2[:8], ur.build_summary(self.out))
        os.rmdir(self.dd / "ai-log-exclude.txt")
        with mock.patch.object(ur.common, "excluded_roots", None):  # an older common module
            self.assertNotIn(SID2[:8], ur.build_summary(self.out))
        st = self.out / "state" / (SID2 + ".json")
        for bad in ({"compactions": [], "folders": {"salt": "x", "hashes": ["y"]}},
                    {"compactions": [], "folders": {"salt": "0" * 32, "hashes": []}}):
            st.write_text(json.dumps(bad), encoding="utf-8")
            txt = ur.build_summary(self.out)
            self.assertNotIn(SID2[:8], txt)
            self.assertIn("Hidden: 1 session(s)", txt)

    def test_gone_transcript_without_hashes_hidden_and_counted(self):
        self.delete_other()
        st = self.out / "state" / (SID2 + ".json")
        st.write_text(json.dumps({"compactions": [{"time": "t", "trigger": "auto"}]}),
                      encoding="utf-8")  # a state file of an older version
        self.assertEqual(len(ur.load_state(self.out, SID2)["compactions"]), 1)
        txt = ur.build_summary(self.out)
        self.assertNotIn(SID2[:8], txt)
        self.assertIn(SID[:8], txt)
        self.assertIn("Hidden: 1 session(s)", txt)
        st.unlink()
        txt = ur.build_summary(self.out, OTHER_PROJ)
        self.assertIn("No sessions to show", txt)
        self.assertIn("Hidden: 1 session(s)", txt)

    def test_old_state_file_upgraded_on_rewrite(self):
        st = self.out / "state" / (SID2 + ".json")
        st.parent.mkdir(parents=True)
        st.write_text(json.dumps({"compactions": [{"time": "t", "trigger": "manual"}]}),
                      encoding="utf-8")
        self.cli("--all", "--out", str(self.out))
        d = json.loads(st.read_text(encoding="utf-8"))
        self.assertEqual(d["compactions"], [{"time": "t", "trigger": "manual"}])
        salt = d["folders"]["salt"]
        self.cli("--all", "--out", str(self.out))  # unchanged session: same salt, same hashes
        self.assertEqual(json.loads(st.read_text(encoding="utf-8"))["folders"]["salt"], salt)

    def test_folder_keys_match_is_excluded(self):
        c = ur.common
        cwd = str(Path(OTHER_CWD) / "sub" / "deep")
        dd = self.dd
        for root in (OTHER_CWD, str(Path(OTHER_CWD).parent), cwd, OTHER_CWD + "x",
                     str(Path(cwd) / "more"), OTHER_CWD.lower()):
            self.exclude(root)
            self.assertEqual(c.is_excluded(dd, cwd), bool(c.folder_keys(cwd) & set(
                c.excluded_roots(dd))), root)

    def test_summary_hides_row_with_unsafe_project_name(self):
        self.cli("--all", "--out", str(self.out))
        row = next(r for r in ur._read_index(self.out) if r["session_id"] == SID2)
        ur.update_index(self.out, dict(row, project="..\\" + OTHER_PROJ))
        self.assertNotIn(SID2[:8], ur.build_summary(self.out))

    def test_summary_common_missing_refused(self):
        self.cli("--all", "--out", str(self.out))
        with mock.patch.object(ur, "common", None):
            rc, txt = self.cli("--summary", "--out", str(self.out))
        self.assertEqual(rc, 1)
        self.assertEqual(txt.strip().splitlines()[0].split(" (")[0], "Error: no_common")
        self.assertNotIn(SID[:8], txt)
        self.assertFalse((self.out / "summary.md").exists())

    def test_summary_reads_old_russian_agent_label(self):
        # rows written before the English output carry the Russian "no meta" label
        self.cli("--all", "--out", str(self.out))
        row = next(r for r in ur._read_index(self.out) if r["session_id"] == SID)
        ur.update_index(self.out, dict(row, by_agent_type="нет .meta.json=500;Explore=7"))
        txt = ur.build_summary(self.out)
        self.assertIn(f"| {ur._md(ur.NO_META)} |", txt)
        self.assertNotIn("нет", txt)


# child for the multi-process tests: waits for a common start time, then writes
CHILD = r'''
import sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import usage_report as ur
mode, out, start = sys.argv[2], Path(sys.argv[3]), float(sys.argv[4])
while time.time() < start:
    time.sleep(0.001)
if mode == "index":
    for i in range(int(sys.argv[6])):
        ur.update_index(out, {"session_id": sys.argv[5], "start": "2026-11-20T10:00:00+00:00",
                              "calls": i})
else:
    ur.hook_main(sys.argv[5].encode("utf-8"), out_dir=out)
'''


def run_children(test, argv_list):
    """Start one process per argv tail at once; all must exit 0 within 60 s."""
    start = time.time() + 3
    procs = [subprocess.Popen([sys.executable, "-I", "-B", "-c", CHILD, str(SCRIPT.parent),
                               *(str(a) for a in args[:2]), str(start), *(str(a) for a in args[2:])],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(test.home))
             for args in argv_list]
    for p in procs:
        _, err = p.communicate(timeout=60)
        test.assertEqual(p.returncode, 0, err.decode("utf-8", "replace")[-2000:])


def leftovers(out):
    return sorted(p.name for p in Path(out).rglob("*") if ".tmp" in p.name or p.suffix == ".lock")


class TestIndexConcurrency(Base):
    def test_parallel_processes_keep_every_row(self):
        sids = [f"{i:08d}-aaaa-bbbb-cccc-dddddddddddd" for i in range(8)]
        run_children(self, [("index", self.out, sid, 25) for sid in sids])
        _, rows = read_index(self.out)
        self.assertEqual(sorted(r["session_id"] for r in rows), sids)
        self.assertEqual({r["calls"] for r in rows}, {"24"})  # last write of each process kept
        self.assertEqual(leftovers(self.out), [])

    def test_parallel_hooks_same_session(self):
        payload = json.dumps({"hook_event_name": "PreCompact", "trigger": "auto",
                              "session_id": SID, "transcript_path": str(self.path), "cwd": CWD})
        run_children(self, [("hook", self.out, payload)] * 8)
        self.assertFalse((self.out / "errors.log").exists())
        _, rows = read_index(self.out)
        self.assertEqual([r["session_id"] for r in rows], [SID])
        st = json.loads((self.out / "state" / (SID + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(len(st["compactions"]), 8)  # no mark lost between concurrent hooks
        reports = list((self.out / "reports").glob("*.md"))
        self.assertEqual(len(reports), 1)
        self.assertTrue(reports[0].read_text(encoding="utf-8").rstrip().endswith(
            ur.observations(ur.analyze_session(self.path))[-1]))
        self.assertEqual(leftovers(self.out), [])

    def test_rows_idempotent_per_session(self):
        ur.update_index(self.out, {"session_id": SID, "calls": 1})
        ur.update_index(self.out, {"session_id": SID2, "calls": 2})
        ur.update_index(self.out, {"session_id": SID, "calls": 3})
        _, rows = read_index(self.out)
        self.assertEqual(sorted((r["session_id"], r["calls"]) for r in rows),
                         [(SID, "3"), (SID2, "2")])

    def test_lock_defaults_fit_hook_deadline(self):
        self.assertEqual(ur.LOCK_TIMEOUT_S, 10)
        self.assertEqual(ur.LOCK_STALE_S, 60)
        self.assertLess(ur.LOCK_TIMEOUT_S, ur.HOOK_DEADLINE_S)
        self.assertGreater(ur.LOCK_STALE_S, ur.HOOK_DEADLINE_S)  # a live hook never looks stale

    def plant_lock(self, age_s=0.0):
        lock = self.out / "index.lock"
        lock.write_text("someone-else", encoding="utf-8")
        if age_s:
            t = time.time() - age_s
            os.utime(lock, (t, t))
        return lock

    def test_stale_lock_taken_over(self):
        lock = self.plant_lock(age_s=ur.LOCK_STALE_S + 30)  # left by a killed process
        t0 = time.monotonic()
        ur.update_index(self.out, {"session_id": SID, "calls": 1})
        self.assertLess(time.monotonic() - t0, 2)
        _, rows = read_index(self.out)
        self.assertEqual([r["session_id"] for r in rows], [SID])
        self.assertFalse(lock.exists())
        self.assertEqual(leftovers(self.out), [])

    def test_fresh_lock_times_out_without_writing(self):
        ur.update_index(self.out, {"session_id": SID, "calls": 1})
        before = (self.out / "index.csv").read_bytes()
        lock = self.plant_lock()
        with mock.patch.object(ur, "LOCK_TIMEOUT_S", 0.5):
            t0 = time.monotonic()
            with self.assertRaises(ur.Rejected) as cm:
                ur.update_index(self.out, {"session_id": SID2, "calls": 2})
            self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(cm.exception.code, "index_locked")
        self.assertEqual((self.out / "index.csv").read_bytes(), before)  # untouched
        self.assertEqual(lock.read_text(encoding="utf-8"), "someone-else")  # not stolen

    def test_hook_with_held_lock_logs_and_returns(self):
        self.plant_lock()
        with mock.patch.object(ur, "LOCK_TIMEOUT_S", 0.5):
            t0 = time.monotonic()
            rc = ur.hook_main(json.dumps({"hook_event_name": "SessionEnd", "session_id": SID,
                                          "transcript_path": str(self.path),
                                          "cwd": CWD}).encode(), out_dir=self.out)
            self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(rc, 0)
        err = (self.out / "errors.log").read_text(encoding="utf-8")
        self.assertIn("index_locked", err)
        self.assertIn(SID, err)
        self.assertFalse((self.out / "index.csv").exists())
        # a later run (lock released) restores the row
        (self.out / "index.lock").unlink()
        ur.hook_main(json.dumps({"hook_event_name": "SessionEnd", "session_id": SID,
                                 "transcript_path": str(self.path), "cwd": CWD}).encode(),
                     out_dir=self.out)
        _, rows = read_index(self.out)
        self.assertEqual([r["session_id"] for r in rows], [SID])

    def test_excluded_project_leaves_no_lock(self):
        self.exclude(CWD)
        ur.hook_main(json.dumps({"hook_event_name": "SessionEnd", "session_id": SID,
                                 "transcript_path": str(self.path), "cwd": CWD}).encode(),
                     out_dir=self.out)
        self.assertEqual(list(self.out.iterdir()), [])


COMPACT_SID = "33333333-2222-3333-4444-555555555555"


class TestCompactionCount(Base):
    def session(self, boundaries: int, marks: int):
        rows = [user_text("2026-11-20T10:00:00Z", cwd=CWD), asst("c0", "2026-11-20T10:00:05Z")]
        for i in range(boundaries):
            rows.append({"type": "system", "subtype": "compact_boundary",
                         "timestamp": f"2026-11-20T10:0{i + 1}:00Z",
                         "compactMetadata": {"trigger": "auto", "preTokens": 100000 + i}})
        rows.append(asst("c9", "2026-11-20T10:09:00Z"))
        p = self.root / (COMPACT_SID + ".jsonl")
        write_jsonl(p, rows)
        st = {"compactions": [{"time": f"2026-11-20T10:0{i + 1}:00+00:00", "trigger": "manual",
                               "context": 1} for i in range(marks)]}
        (self.out / "state").mkdir(exist_ok=True)
        (self.out / "state" / (COMPACT_SID + ".json")).write_text(json.dumps(st), encoding="utf-8")
        rp = ur.write_session_report(p, self.out)
        _, idx = read_index(self.out)
        sec = rp.read_text(encoding="utf-8").split("## 5.", 1)[1].split("\n## ", 1)[0]
        table_rows = [ln for ln in sec.splitlines()
                      if ln.startswith("| record |") or ln.startswith("| PreCompact hook |")]
        return idx[0]["compactions"], len(table_rows)

    def test_transcript_boundaries_win_over_hook_marks(self):
        self.assertEqual(self.session(3, 4), ("3", 3))

    def test_hook_marks_are_the_fallback(self):
        self.assertEqual(self.session(0, 2), ("2", 2))

    def test_none(self):
        self.assertEqual(self.session(0, 0), ("0", 0))

    def test_summary_shows_same_figure(self):
        self.session(3, 4)
        txt = ur.build_summary(self.out)
        row = [ln for ln in txt.splitlines() if COMPACT_SID[:8] in ln][0]
        self.assertTrue(row.rstrip().endswith("| 3 |"), row)


COST_SID = "44444444-2222-3333-4444-555555555555"
T0_MS = 1795168800000  # 2026-11-20T10:00:00Z
SONNET_CS = [30, 300, 3000, 13000, 0, 3000]  # main: 2 calls, no split -> 1h
OPUS_CS = [3, 300, 3000, 10000, 3000, 0]  # agent: 1 call, no split -> 5m


def cs_entry(v):
    return {"inputTokens": v[0], "outputTokens": v[1], "thinkingTokens": 0,
            "cacheReadInputTokens": v[3], "cacheCreationInputTokens": v[2],
            "cacheCreationEphemeral5mInputTokens": v[4], "cacheCreationEphemeral1hInputTokens": v[5],
            "webSearchRequests": 0, "costUSD": 0.5}


def cost_state(sid=COST_SID, start_ms=T0_MS, usage=None, **extra):
    usage = usage if usage is not None else {"claude-sonnet-5-5": SONNET_CS,
                                             "claude-opus-5-5": OPUS_CS}
    rec = {"type": "cost-state", "sessionId": sid, "totalCostUSD": 1.25, "totalDuration": 5,
           "startTime": start_ms, "hasUnknownModelCost": False,
           "modelUsage": {m: (cs_entry(v) if isinstance(v, list) else v) for m, v in usage.items()}}
    rec.update(extra)
    return rec


def build_cost_session(root, records=(), sid=COST_SID):
    main = [user_text("2026-11-20T10:00:00Z", cwd=CWD),
            asst("c1", "2026-11-20T10:00:05Z", model="claude-sonnet-5-5", inp=10, out=100, cw=1000,
                 cr=5000),
            asst("c2", "2026-11-20T10:02:00Z", model="claude-sonnet-5-5", inp=20, out=200, cw=2000,
                 cr=8000)]
    write_jsonl(root / (sid + ".jsonl"), main + list(records))
    write_jsonl(root / sid / "subagents" / "agent-k1.jsonl", [
        asst("k1", "2026-11-20T10:01:00Z", inp=3, out=300, cw=3000, cr=10000, side=True)])
    return root / (sid + ".jsonl")


class TestCostState(Base):
    def check(self, records=(), path=None):
        p = path or build_cost_session(self.root, records)
        s = ur.analyze_session(p)
        rp = ur.write_session_report(p, self.out, s)
        _, rows = read_index(self.out)
        row = next(r for r in rows if r["session_id"] == s.sid)
        return s, row, rp.read_text(encoding="utf-8")

    def test_columns_exist(self):
        self.assertIn("cost_state_eff", ur.CSV_FIELDS)
        self.assertIn("diff_pct", ur.CSV_FIELDS)

    def test_without_cost_state(self):
        s, row, txt = self.check()
        self.assertEqual((row["cost_state_eff"], row["diff_pct"]), ("", ""))
        self.assertEqual(ur.cost_state_check(s)[:2], (None, None))
        self.assertIn("cost-state cross-check", txt)
        self.assertNotIn(ur.COST_FLAG, txt)

    def test_matching(self):
        s, row, txt = self.check([cost_state()])
        cs_eff, diff, _ = ur.cost_state_check(s)
        self.assertAlmostEqual(cs_eff, s.eff)
        self.assertAlmostEqual(diff, 0.0)
        self.assertEqual(row["cost_state_eff"], str(round(s.eff)))
        self.assertEqual(row["diff_pct"], "0.0")
        self.assertNotIn(ur.COST_FLAG, txt)
        self.assertIn(ur.DIFF_SIGN_TEXT, txt)

    def test_last_record_wins(self):
        # an earlier record that covers the transcript is only checked, never priced
        big = [999999] * 4 + [0, 999999]
        bad = cost_state(usage={"claude-sonnet-5-5": big, "claude-opus-5-5": big})
        s, row, _ = self.check([bad, cost_state()])
        self.assertEqual(row["diff_pct"], "0.0")

    def test_five_percent_flagged(self):
        s0 = ur.analyze_session(build_cost_session(self.root))
        extra = round(0.05 * s0.eff)  # sonnet input: 1 eff token per token
        up = list(SONNET_CS)
        up[0] += extra
        s, row, txt = self.check([cost_state(usage={"claude-sonnet-5-5": up,
                                                    "claude-opus-5-5": OPUS_CS})])
        self.assertAlmostEqual(float(row["diff_pct"]), 5.0, delta=0.05)  # + = app counted more
        self.assertIn(ur.COST_FLAG, txt)
        self.assertIn("+5.0%", txt)
        down = list(SONNET_CS)
        down[3] = 0  # fewer cache reads than the transcripts: cost-state lost usage
        s, row, txt = self.check([cost_state(usage={"claude-sonnet-5-5": down,
                                                    "claude-opus-5-5": OPUS_CS})])
        self.assertEqual((row["cost_state_eff"], row["diff_pct"]), ("", ""))
        self.assertIn(ur.CS_LOST_PART, txt)

    def test_two_percent_not_flagged(self):
        s0 = ur.analyze_session(build_cost_session(self.root))
        up = list(SONNET_CS)
        up[0] += round(0.019 * s0.eff)
        _, _, txt = self.check([cost_state(usage={"claude-sonnet-5-5": up,
                                                  "claude-opus-5-5": OPUS_CS})])
        self.assertNotIn(ur.COST_FLAG, txt)

    def assert_empty(self, records, reason_part=None):
        s, row, txt = self.check(records)
        self.assertEqual((row["cost_state_eff"], row["diff_pct"]), ("", ""))
        if reason_part:
            self.assertIn(reason_part, txt)
        self.assertNotIn(MARK, self.all_output_text())
        return s, txt

    def test_malformed_records(self):
        cases = [
            [cost_state(usage={"claude-sonnet-5-5": dict(cs_entry(SONNET_CS), inputTokens="30")})],
            [cost_state(usage={"claude-sonnet-5-5": dict(cs_entry(SONNET_CS), outputTokens=-1)})],
            [cost_state(usage={"claude-sonnet-5-5": dict(cs_entry(SONNET_CS), inputTokens=True)})],
            [cost_state(usage={"claude-sonnet-5-5": {"inputTokens": 30}})],  # fields missing
            [dict(cost_state(), modelUsage=[1, 2])],
            [dict(cost_state(), modelUsage=MARK)],
            [dict(cost_state(), startTime="soon")],
            [{k: v for k, v in cost_state().items() if k != "startTime"}],
            [cost_state(usage={"claude-sonnet-5-5": "x" + MARK})],
        ]
        for recs in cases:
            with self.subTest(recs=json.dumps(recs)[:80]):
                shutil.rmtree(self.out)
                self.out.mkdir()
                self.assert_empty(recs, "format")

    def test_unknown_model_never_guessed(self):
        recs = [cost_state(usage={"claude-sonnet-5-5": SONNET_CS, "claude-opus-5-5": OPUS_CS,
                                  "claude-" + MARK: [1, 1, 0, 0, 0, 0]})]
        self.assert_empty(recs, "unknown model")

    def test_zero_unknown_entry_ignored(self):
        recs = [cost_state(usage={"claude-sonnet-5-5": SONNET_CS, "claude-opus-5-5": OPUS_CS,
                                  "<synthetic>": [0, 0, 0, 0, 0, 0]})]
        _, row, _ = self.check(recs)
        self.assertEqual(row["diff_pct"], "0.0")

    def test_unexplained_cache_write_not_guessed(self):
        bad = list(SONNET_CS)
        bad[5] = 0  # 3000 cache-write tokens with no 5m/1h split
        self.assert_empty([cost_state(usage={"claude-sonnet-5-5": bad,
                                             "claude-opus-5-5": OPUS_CS})], "format")

    def test_bad_json_and_non_dict_lines_tolerated(self):
        p = build_cost_session(self.root, [cost_state()])
        with open(p, "a", encoding="utf-8") as f:
            f.write('{"type": "cost-state", ' + MARK + "\n")
            f.write('["cost-state"]\n')
        _, row, _ = self.check(path=p)
        self.assertEqual(row["diff_pct"], "0.0")

    def test_foreign_session_record_ignored(self):
        self.assert_empty([cost_state(sid=SID)], "another session")

    def test_window_after_restart(self):
        # cost-state restarted at 10:01:30: only c2 (10:02:00) is inside its window
        start = T0_MS + 90_000
        recs = [cost_state(start_ms=start, usage={"claude-sonnet-5-5": [20, 200, 2000, 8000, 0, 2000]})]
        s, row, txt = self.check(recs)
        self.assertEqual(row["diff_pct"], "0.0")
        self.assertLess(float(row["cost_state_eff"]), s.eff)
        self.assertIn("window", txt)

    def test_window_ends_at_record(self):
        # live session: the last record was written after c1 (10:00:05); c2 and the agent
        # call k1 (10:01:00) came later and are not in it
        p = build_cost_session(self.root)
        rows = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines()]
        rows.insert(2, cost_state(usage={"claude-sonnet-5-5": [10, 100, 1000, 5000, 0, 1000]}))
        write_jsonl(p, rows)
        s, row, txt = self.check(path=p)
        self.assertEqual(row["diff_pct"], "0.0")
        self.assertIn("later calls", txt)

    def test_window_before_session_left_empty(self):
        # started an hour before this transcript's first call: covers usage not in it (/clear)
        self.assert_empty([cost_state(start_ms=T0_MS - 3_600_000)], "started before")

    def test_haiku_above_tier_left_empty(self):
        p = self.root / (COST_SID + ".jsonl")
        write_jsonl(p, [asst("h1", "2026-11-20T10:00:05Z", model="claude-haiku-5-5", inp=10, out=10,
                             cw=0, cr=200000),
                        cost_state(usage={"claude-haiku-5-5": [10, 10, 0, 200000, 0, 0]})])
        _, row, txt = self.check(path=p)
        self.assertEqual(row["diff_pct"], "")
        self.assertIn("tiered pricing", txt)

    def test_fork_left_empty(self):
        fork = build_fork(self.root, cwd=CWD)
        with open(fork, "a", encoding="utf-8") as f:
            f.write(json.dumps(cost_state(sid=FORK, start_ms=T0_MS)) + "\n")
        s, row, txt = self.check(path=fork)
        self.assertGreater(s.parent_calls, 0)
        self.assertEqual((row["cost_state_eff"], row["diff_pct"]), ("", ""))
        self.assertIn("copy of its parent's history", txt)
        self.assertEqual(ur.cost_state_check(s)[:2], (None, None))

    def test_summary_shows_diff(self):
        s0 = ur.analyze_session(build_cost_session(self.root))
        up = list(SONNET_CS)
        up[0] += round(0.05 * s0.eff)
        self.check([cost_state(usage={"claude-sonnet-5-5": up, "claude-opus-5-5": OPUS_CS})])
        txt = ur.build_summary(self.out)
        row = [ln for ln in txt.splitlines() if COST_SID[:8] in ln][0]
        self.assertIn("+5.0%", row)
        self.assertIn(ur.COST_FLAG, row)

    # Every record must cover the transcripts up to where it was written.
    def layout(self, main_rows, agent_rows=()):
        p = self.root / (COST_SID + ".jsonl")
        write_jsonl(p, [user_text("2026-11-20T10:00:00Z", cwd=CWD)] + list(main_rows))
        sub = self.root / COST_SID / "subagents"
        if sub.exists():
            shutil.rmtree(sub)
        if agent_rows:
            write_jsonl(sub / "agent-k1.jsonl", list(agent_rows))
        return p

    def assert_lost(self, p, *parts):
        s, row, txt = self.check(path=p)
        self.assertEqual((row["cost_state_eff"], row["diff_pct"]), ("", ""))
        self.assertEqual(ur.cost_state_check(s)[:2], (None, None))
        self.assertIn(ur.CS_LOST_PART, txt)
        for x in parts:
            self.assertIn(x, txt)
        self.assertNotIn(MARK, self.all_output_text())
        return txt

    def test_dropped_interval_left_empty(self):
        # record 1 covers c1; the run with k1 and c2 never reaches record 2 (equal to record 1),
        # while hidden main-model usage makes the final eff look plausible
        hidden = [C1[0] + 200000] + C1[1:]
        p = build_cost_session(self.root, [cost_state(usage={"claude-sonnet-5-5": hidden})])
        rows = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines()]
        rows.insert(2, cost_state(usage={"claude-sonnet-5-5": C1}))
        write_jsonl(p, rows)
        self.assert_lost(p)

    def test_identical_records_dropped_run(self):
        # like a lost process: the later record repeats the earlier one exactly
        p = build_cost_session(self.root)
        rows = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines()]
        rec = cost_state(usage={"claude-sonnet-5-5": C1})
        rows.insert(2, rec)
        rows.append(rec)
        write_jsonl(p, rows)
        self.assert_lost(p)

    def test_all_intervals_covered(self):
        p = build_cost_session(self.root, [cost_state()])
        rows = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines()]
        rows.insert(2, cost_state(usage={"claude-sonnet-5-5": C1}))
        write_jsonl(p, rows)
        s, row, _ = self.check(path=p)
        self.assertEqual(row["diff_pct"], "0.0")
        self.assertEqual(row["cost_state_eff"], str(round(s.eff)))

    def test_covered_with_hidden_extra_keeps_value(self):
        up = list(SONNET_CS)
        up[0] += 5000  # hidden main-model calls: cost-state above the transcripts
        p = build_cost_session(self.root, [cost_state(usage={"claude-sonnet-5-5": up,
                                                              "claude-opus-5-5": OPUS_CS})])
        rows = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines()]
        rows.insert(2, cost_state(usage={"claude-sonnet-5-5": [C1[0] + 50] + C1[1:]}))
        write_jsonl(p, rows)
        _, row, _ = self.check(path=p)
        self.assertGreater(float(row["diff_pct"]), 0)

    def test_one_model_one_field_short(self):
        names = ("input", "output", "cache write", "cache read")
        for model, base in (("claude-sonnet-5-5", SONNET_CS), ("claude-opus-5-5", OPUS_CS)):
            for i in range(4):
                with self.subTest(model=model, field=i):
                    shutil.rmtree(self.out)
                    self.out.mkdir()
                    usage = {"claude-sonnet-5-5": [x * 10 for x in SONNET_CS],
                             "claude-opus-5-5": [x * 10 for x in OPUS_CS]}
                    v = list(base)
                    v[i] -= 1  # one token short in one field, the rest far above
                    if i == 2:
                        v[4 if v[4] else 5] -= 1  # keep the 5m/1h split consistent
                    usage[model] = v
                    p = build_cost_session(self.root, [cost_state(usage=usage)])
                    self.assert_lost(p, model, names[i])

    def test_subagent_only_shortfall(self):
        # main model far above (hidden calls), the subagent's opus run is missing entirely
        up = [x * 100 for x in SONNET_CS]
        p = build_cost_session(self.root, [cost_state(usage={"claude-sonnet-5-5": up})])
        self.assert_lost(p, "claude-opus-5-5")

    def test_main_row_written_after_record_not_required(self):
        # c1b answered before the record was written, but its usage row came after it:
        # the record need not contain it (main calls count by file position)
        c1b = asst("c1b", "2026-11-20T10:00:06Z", model="claude-sonnet-5-5", inp=7, out=7,
                   cw=0, cr=7)
        rec1 = cost_state(usage={"claude-sonnet-5-5": C1})
        total = [a + b for a, b in zip(SONNET_CS, [7, 7, 0, 7, 0, 0])]
        p = self.layout([asst("c1", "2026-11-20T10:00:05Z", model="claude-sonnet-5-5", inp=10,
                              out=100, cw=1000, cr=5000),
                         rec1, c1b,
                         asst("c2", "2026-11-20T10:02:00Z", model="claude-sonnet-5-5", inp=20,
                              out=200, cw=2000, cr=8000),
                         cost_state(usage={"claude-sonnet-5-5": total})])
        _, row, _ = self.check(path=p)
        self.assertEqual(row["diff_pct"], "0.0")

    def test_streamed_message_split_by_record(self):
        # one message id streamed over two rows around the record: counted once, at its
        # final row (after the record), so the record need not contain it
        rec1 = cost_state(usage={"claude-sonnet-5-5": C1})
        p = self.layout([asst("c1", "2026-11-20T10:00:05Z", model="claude-sonnet-5-5", inp=10,
                              out=100, cw=1000, cr=5000),
                         asst("c2", "2026-11-20T10:00:06Z", model="claude-sonnet-5-5", inp=20,
                              out=1, cw=2000, cr=8000),
                         rec1,
                         asst("c2", "2026-11-20T10:00:08Z", model="claude-sonnet-5-5", inp=20,
                              out=200, cw=2000, cr=8000, text=False),
                         cost_state(usage={"claude-sonnet-5-5": SONNET_CS})])
        _, row, _ = self.check(path=p)
        self.assertEqual(row["diff_pct"], "0.0")

    def test_streamed_duplicates_not_double_counted(self):
        rows = [asst("c1", "2026-11-20T10:00:05Z", model="claude-sonnet-5-5", inp=10,
                     out=100, cw=1000, cr=5000)] * 3
        p = self.layout(rows + [cost_state(usage={"claude-sonnet-5-5": C1})])
        _, row, _ = self.check(path=p)
        self.assertEqual(row["diff_pct"], "0.0")

    def _agent_boundary(self, agent_ts):
        main = [asst("c1", "2026-11-20T10:00:05Z", model="claude-sonnet-5-5", inp=10, out=100,
                     cw=1000, cr=5000),
                asst("c2", "2026-11-20T10:02:00Z", model="claude-sonnet-5-5", inp=20, out=200,
                     cw=2000, cr=8000),
                cost_state(usage={"claude-sonnet-5-5": SONNET_CS}),  # snapshot at 10:02:00
                asst("c3", "2026-11-20T10:05:00Z", model="claude-sonnet-5-5", inp=1, out=1,
                     cw=0, cr=1),
                cost_state(usage={"claude-sonnet-5-5": [a + b for a, b in
                                                        zip(SONNET_CS, [1, 1, 0, 1, 0, 0])],
                                  "claude-opus-5-5": OPUS_CS})]
        return self.layout(main, [asst("k1", agent_ts, inp=3, out=300, cw=3000, cr=10000,
                                       side=True)])

    def test_agent_call_just_after_record_not_required(self):
        _, row, _ = self.check(path=self._agent_boundary("2026-11-20T10:02:02Z"))
        self.assertEqual(row["diff_pct"], "0.0")

    def test_agent_call_at_record_time_required(self):
        self.assert_lost(self._agent_boundary("2026-11-20T10:02:00Z"), "claude-opus-5-5")
        self.assert_lost(self._agent_boundary("2026-11-20T10:01:58Z"), "claude-opus-5-5")

    def test_record_before_any_call_is_trivially_covered(self):
        # an all-zero record written right after /clear, before any message
        p = self.root / (COST_SID + ".jsonl")
        rows = [json.loads(ln) for ln in build_cost_session(
            self.root, [cost_state()]).read_text(encoding="utf-8").splitlines()]
        write_jsonl(p, [cost_state(usage={})] + rows)
        _, row, _ = self.check(path=p)
        self.assertEqual(row["diff_pct"], "0.0")

    def test_many_records_bounded(self):
        # thousands of records: the check stays fast
        main = []
        for i in range(3000):
            ts = f"2026-11-20T10:{i // 60 % 60:02d}:{i % 60:02d}Z"
            main.append(asst(f"c{i}", ts, model="claude-sonnet-5-5", inp=1, out=1, cw=0, cr=1))
            n = i + 1
            main.append(cost_state(usage={"claude-sonnet-5-5": [n, n, 0, n, 0, 0]}))
        p = self.layout(main)
        t = time.monotonic()
        _, row, _ = self.check(path=p)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(row["diff_pct"], "0.0")


C1 = [10, 100, 1000, 5000, 0, 1000]  # main call c1 of build_cost_session


NEW_FIELDS = ("cost_state_eff", "diff_pct")


class TestIndexUpgradeCostColumns(Base):
    def test_old_index_without_cost_columns(self):
        old_fields = [f for f in ur.CSV_FIELDS if f not in NEW_FIELDS]
        row = {f: "" for f in old_fields}
        row.update({"session_id": "bbbbbbbb-0000-0000-0000-000000000000", "eff_tokens": "4321",
                    "eff_formula": "2", "calls": "9", "project": PROJ,
                    "start": "2026-11-01T10:00:00+00:00", "generated": "2026-11-01T11:00:00+00:00"})
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=old_fields, lineterminator="\r\n")
        w.writeheader()
        w.writerow(row)
        (self.out / "index.csv").write_bytes(buf.getvalue().encode("utf-8-sig"))
        shutil.copy(self.path, self.root / "bbbbbbbb-0000-0000-0000-000000000000.jsonl")
        self.assertIn("Sessions: 1", ur.build_summary(self.out))
        ur.write_session_report(self.path, self.out)
        fields, rows = read_index(self.out)
        for f in NEW_FIELDS:
            self.assertIn(f, fields)
        old = next(r for r in rows if r["session_id"].startswith("bbbbbbbb"))
        for k, v in row.items():
            self.assertEqual(old[k], v, k)
        self.assertEqual((old["cost_state_eff"], old["diff_pct"]), ("", ""))


SID3 = "33333333-2222-3333-4444-555555555555"


class TestSkills(Base):
    def skill_session(self):
        skill_md = {"file_path": str(self.home / ".claude" / "skills" / "humanize-writing" / "SKILL.md")}
        tools = [("k1", "Skill", {"skill": "humanize-writing:humanize-writing"}),
                 ("k2", "Read", skill_md), ("k3", "Read", {"file_path": CWD + "/src/a.py"})]
        write_jsonl(self.root / (SID3 + ".jsonl"), [
            user_text("2026-11-21T10:00:00Z", cwd=CWD),
            asst("m1", "2026-11-21T10:00:05Z", tools=tools),
            asst("m1", "2026-11-21T10:00:06Z", tools=tools[:2]),  # same tool_use ids: counted once
            asst("m2", "2026-11-21T10:01:00Z", tools=[("k4", "Read", skill_md)]),
            asst("m3", "2026-11-21T10:02:00Z", tools=[("k5", "Skill", {"skill": "bad name|x"})])])
        return self.root / (SID3 + ".jsonl")

    def test_skill_use_in_index(self):
        ur.write_session_report(self.skill_session(), self.out)
        ur.write_session_report(self.path, self.out)
        rows = {r["session_id"]: r["skills"] for r in read_index(self.out)[1]}
        self.assertEqual(rows[SID3], "humanize-writing=0/2;humanize-writing:humanize-writing=1/0")
        self.assertEqual(rows[SID], ur.NO_SKILLS)

    def test_skills_mode_skips_rows_without_column(self):
        old_sid = "bbbbbbbb-0000-0000-0000-000000000000"
        fields = [f for f in ur.CSV_FIELDS if f != "skills"]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=fields, restval="", lineterminator="\r\n")
        w.writeheader()
        w.writerow({"session_id": old_sid, "project": PROJ, "eff_formula": "2"})
        (self.out / "index.csv").write_bytes(buf.getvalue().encode("utf-8-sig"))
        shutil.copy(self.path, self.root / (old_sid + ".jsonl"))
        ur.write_session_report(self.skill_session(), self.out)
        before = (self.out / "index.csv").read_bytes()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ur.main(["--skills", "--out", str(self.out)])
        txt = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("Sessions with data: 1; without data: 1", txt)
        self.assertIn("| humanize-writing | 0 | 2 | 1 |", txt)
        self.assertNotIn(str(self.tmp), txt)
        self.assertEqual((self.out / "index.csv").read_bytes(), before)
        self.assertFalse((self.out / "summary.md").exists())


class TestSummaryBlocks(Base):
    def setUp(self):
        super().setUp()
        ur.write_session_report(self.path, self.out)
        self.cur = ur._read_index(self.out)[0]

    def add_old(self, sid, formula, transcript=True):
        row = dict(self.cur, session_id=sid, eff_tokens="999999999", start="2026-11-01T09:00:00+00:00")
        if formula is None:
            row.pop("eff_formula")
        else:
            row["eff_formula"] = formula
        ur.update_index(self.out, row)
        if transcript:  # a row is shown only while its transcript can be checked
            shutil.copy(self.path, self.root / f"{sid}.jsonl")
            gen = ur._ts(row["generated"]).timestamp()
            os.utime(self.root / f"{sid}.jsonl", (gen, gen))
        return row

    def test_old_formula_rows_in_own_block(self):
        self.add_old("aaaaaaaa-0000-0000-0000-000000000001", None)
        self.add_old("cccccccc-0000-0000-0000-000000000001", "1")
        txt = ur.build_summary(self.out)
        head, block = txt.split(ur.OLD_BLOCK_TITLE, 1)
        self.assertIn(f"total eff. tokens: {ur._n(float(self.cur['eff_tokens']))};", head)
        self.assertIn("Sessions: 1;", head)
        for sid in ("aaaaaaaa", "cccccccc"):
            self.assertNotIn(sid, head)
            self.assertIn(sid, block)
        self.assertIn(ur._n(999999999), block)
        self.assertNotIn(ur._n(2 * 999999999), txt)

    def test_stale_row_marked(self):
        txt = ur.build_summary(self.out)
        row = [ln for ln in txt.splitlines() if SID[:8] in ln][0]
        self.assertNotIn("stale", row)
        gen = ur._ts(self.cur["generated"]).timestamp()
        os.utime(self.path, (gen + 3600, gen + 3600))
        txt = ur.build_summary(self.out)
        row = [ln for ln in txt.splitlines() if SID[:8] in ln][0]
        self.assertIn("stale", row)
        self.assertIn("stale", txt.split("## ", 1)[0])  # explained in the header
        # summary only: the index row is not rewritten
        self.assertEqual(ur._read_index(self.out)[0], self.cur)

    def test_stale_old_formula_row(self):
        old = self.add_old("aaaaaaaa-0000-0000-0000-000000000001", None, transcript=False)
        gen = ur._ts(self.cur["generated"]).timestamp()
        os.utime(self.path, (gen + 3600, gen + 3600))
        self.assertIsNone(ur._row_stale(old))  # its transcript does not exist: status unknown
        # and such a row cannot be re-checked against the exclude list: not shown
        self.assertNotIn("aaaaaaaa", ur.build_summary(self.out))
        # an old-formula row whose transcript is older than the row is shown, not stale
        self.add_old("cccccccc-0000-0000-0000-000000000001", "1")
        block = ur.build_summary(self.out).split(ur.OLD_BLOCK_TITLE, 1)[1]
        row = [ln for ln in block.splitlines() if "cccccccc" in ln][0]
        self.assertNotIn("stale", row)

    def test_bad_project_name_not_followed(self):
        # would reach the real transcript if the name were joined as a path
        row = dict(self.cur, project=f"{PROJ}/../{PROJ}", generated="2000-01-01T00:00:00+00:00")
        ur.update_index(self.out, row)
        self.assertIsNone(ur._row_stale(row))
        self.assertIsNone(ur._row_transcript(row))
        # not followed for the exclude check either, so the row is not shown at all
        self.assertNotIn(SID[:8], ur.build_summary(self.out))


SUB_CWD = "C:\\work\\client" if os.name == "nt" else "/work/client"  # a subagent's folder
TOKENISH = "Tk4mQ9xW2pL7vN3bR8cZ5hJ6"  # synthetic token-shaped string, not a real secret


class TestAuditFixes(Base):
    """Subagent folders in the exclude check, file-label privacy, masking,
    no touch of an unvalidated transcript path."""

    def hook(self, **extra):
        payload = {"hook_event_name": "SessionEnd", "reason": "other", "session_id": SID,
                   "transcript_path": str(self.path), "cwd": CWD}
        payload.update(extra)
        ur.hook_main(json.dumps(payload).encode("utf-8"), out_dir=self.out)

    def add_sub(self, cwd=SUB_CWD, path=None, desc="Look around"):
        sub = self.root / SID / "subagents"
        tools = [("y1", "Read", {"file_path": path})] if path else ()
        write_jsonl(sub / "agent-a9.jsonl", [
            user_text("2026-11-20T10:04:00Z", cwd=cwd),
            asst("s9", "2026-11-20T10:04:05Z", side=True, tools=tools, cwd=cwd)])
        (sub / "agent-a9.meta.json").write_text(json.dumps(
            {"agentType": "Explore", "description": desc}), encoding="utf-8")

    def add_reads(self, *paths, cwd=CWD):
        rows = [user_text("2026-11-20T09:00:00Z", cwd=cwd)]
        for i, p in enumerate(paths):
            rows.append(asst(f"q{i}", f"2026-11-20T09:00:{i + 1:02d}Z", text=False, cwd=cwd,
                             tools=[(f"q{i}{k}", "Read", {"file_path": p}) for k in range(3)]))
        write_jsonl(self.path, rows)

    # any participant's working folder excludes the whole session
    def test_subagent_folder_excludes_session(self):
        self.add_sub()
        self.exclude(SUB_CWD)
        self.assertTrue(ur.project_excluded(self.path))
        self.hook()
        self.assertEqual(ur.run_all(None, self.out), 0)
        self.assertEqual(list(self.out.iterdir()), [])
        with contextlib.redirect_stdout(io.StringIO()) as o:
            self.assertEqual(ur.main([SID, "--out", str(self.out)]), 1)
        self.assertIn("excluded", o.getvalue())

    def test_unreadable_subagent_file_fails_closed(self):
        (self.root / SID / "subagents" / "agent-a8.jsonl").mkdir(parents=True)
        self.assertTrue(ur.project_excluded(self.path))
        self.assertIsNone(ur.session_folder_keys(self.path))

    def test_stored_hashes_cover_subagent_folders(self):
        self.add_sub()
        self.assertEqual(ur.run_all(None, self.out), 1)
        self.assertTrue(ur.common.folder_keys(SUB_CWD) <= ur.session_folder_keys(self.path))
        shutil.rmtree(self.root)  # transcript deleted: only the stored hashes remain
        self.assertIn(SID[:8], ur.build_summary(self.out))
        self.exclude(SUB_CWD)  # excluded after the row was written
        self.assertNotIn(SID[:8], ur.build_summary(self.out))

    # labels of paths under an excluded root
    def test_label_under_excluded_root_hidden(self):
        secret_dir = str(Path(OTHER_CWD) / "deal-folder")
        self.add_reads(str(Path(secret_dir) / "contract-draft.md"),
                       "..\\other\\deal-folder\\memo.md" if os.name == "nt"
                       else "../other/deal-folder/memo.md")
        self.add_sub(cwd=CWD, path=str(Path(secret_dir) / "plan-notes.md"))
        self.exclude(str(Path(OTHER_CWD) / "deal-folder"))
        self.assertFalse(ur.project_excluded(self.path))
        rp = ur.write_session_report(self.path, self.out)
        txt = self.all_output_text()
        for s in ("deal-folder", "contract-draft", "memo.md", "plan-notes"):
            self.assertNotIn(s, txt)
        self.assertIn(f"| {ur.EXCLUDED_LABEL} | 7 |", rp.read_text(encoding="utf-8"))

    def test_label_rules(self):
        self.exclude(OTHER_CWD)
        roots = ur.label_roots()
        inside = str(Path(OTHER_CWD) / "a.md")
        self.assertEqual(ur._file_label(inside, roots), ur.EXCLUDED_LABEL)
        self.assertEqual(ur._file_label(inside, None), ur.EXCLUDED_LABEL)  # list unknown
        self.assertEqual(ur._file_label(str(Path(CWD) / "src" / "a.py"), roots), "src/a.py")
        self.assertEqual(ur._file_label("src/a.py", roots, CWD), "src/a.py")
        self.assertEqual(ur._file_label("a.md", roots, OTHER_CWD), ur.EXCLUDED_LABEL)
        self.assertEqual(ur._file_label("src/a.py", roots), ur.EXCLUDED_LABEL)  # no base
        self.assertEqual(ur._file_label("src/a.py", []), "src/a.py")
        if os.name == "nt":
            self.assertEqual(ur._file_label("\\\\?\\" + inside, roots), ur.EXCLUDED_LABEL)

    # the profile folder name never reaches a label
    def test_profile_name_never_in_label(self):
        name = self.home.name
        cases = [str(self.home / "notes.txt"), str(self.home).upper() + "\\notes.txt",
                 str(self.home.parent / "someone" / "notes.txt"),
                 str(self.home.parent / "someone"), "~/notes.txt"]
        if os.name == "nt":
            cases.append(os.environ.get("SystemDrive", "C:") + "\\Users\\someone\\notes.txt")
        for p in cases:
            lab = ur._file_label(p, [])
            self.assertIn(ur.PROFILE_LABEL, lab, p)
            self.assertNotIn(name, lab.lower())
            self.assertNotIn("someone", lab)
        self.assertEqual(ur._file_label(str(self.home / "proj" / "a.py"), []), "proj/a.py")

    # subagent descriptions and file labels are masked in the report
    def test_report_masked(self):
        self.add_reads(str(Path(CWD) / ("key-" + TOKENISH + ".txt")))
        self.add_sub(cwd=CWD, desc=f"[wl:alpha] check token {TOKENISH}")
        ur.write_session_report(self.path, self.out)
        txt = self.all_output_text()
        self.assertNotIn(TOKENISH, txt)
        self.assertIn(ur.MASK, txt)
        self.assertIn("[wl:alpha]", txt)

    # an unvalidated transcript path is never touched
    def test_hook_does_not_touch_unvalidated_path(self):
        unc = "\\\\unc-host\\share\\proj\\" + SID + ".jsonl"
        seen = []
        for meth in ("resolve", "is_file", "exists", "stat"):
            orig = getattr(Path, meth)

            def spy(self_, *a, _o=orig, **k):
                seen.append(str(self_))
                return _o(self_, *a, **k)
            p = mock.patch.object(Path, meth, spy)
            p.start()
            self.addCleanup(p.stop)
        self.hook(transcript_path=unc)
        self.assertFalse([s for s in seen if "unc-host" in s], seen)
        log = (self.out / "hook-events.log").read_text(encoding="utf-8")
        self.assertTrue(log.rstrip().endswith("\tno"))
        self.assertIn("outside_root", (self.out / "errors.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
