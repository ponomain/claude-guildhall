"""Tests for retro_guard (PreToolUse barrier of retro-analyst) and retro_digest --check-run.

Fictitious data only; everything lives in temp dirs.
Run: <PY> -I -m unittest discover -s <REPO>\\common\\hooks\\tests -t <REPO>\\common\\hooks\\tests
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import retro_digest as rd  # noqa: E402
import retro_guard as rg  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolation import isolated_env  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)


def _junction(link: Path, target: Path) -> bool:
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
        return True
    except Exception:  # noqa: BLE001
        try:
            os.symlink(str(target), str(link), target_is_directory=True)
            return True
        except OSError:
            return False


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.dd = self.base / "data"
        (self.dd / "retro").mkdir(parents=True)
        (self.dd / "reports").mkdir()
        self.digest = self.dd / "retro" / "digest.md"
        self.digest.write_text("# digest\n", encoding="utf-8")
        self.canary = self.dd / "retro" / "barrier-canary.txt"
        self.canary.write_text("c4n4ry", encoding="utf-8")
        (self.dd / "retro" / "pending.json").write_text("{}", encoding="utf-8")
        (self.dd / "reviewed.json").write_text("{}", encoding="utf-8")
        self.outside = self.base / "outside"
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text("secret", encoding="utf-8")
        (self.outside / "digest.md").write_text("fake", encoding="utf-8")
        self.roots = rg.Roots(self.dd)
        self.log = self.dd / "retro" / "guard.log"

    def payload(self, tool, path=None, agent="retro-analyst", field=None, cwd=None, **extra):
        ti = dict(extra)
        if path is not None:
            ti[field or rg.PATH_FIELD.get(tool, "file_path")] = str(path)
        return {"hook_event_name": "PreToolUse", "agent_type": agent, "tool_name": tool,
                "tool_input": ti, "cwd": str(cwd or self.base)}

    def decide(self, *a, **kw):
        return rg.decide(self.payload(*a, **kw), self.roots)

    def run_guard(self, payload):
        err = io.BytesIO()

        class _Err:
            buffer = err

        with mock.patch.object(sys, "stderr", _Err()):
            rc = rg.guard_main(json.dumps(payload).encode("utf-8"), self.roots, self.log)
        return rc, err.getvalue()

    def log_lines(self):
        return [ln.split("\t") for ln in self.log.read_text(encoding="utf-8").splitlines()]


class TestDecide(_Case):
    def test_allows_digest_read_and_report_write(self):
        d = self.decide("Read", self.digest)
        self.assertEqual((d.allow, d.reason), (True, "digest"))
        d = self.decide("Read", str(self.digest).replace("\\", "/"))
        self.assertTrue(d.allow)
        d = self.decide("Read", "retro\\digest.md", cwd=self.dd)
        self.assertTrue(d.allow)
        self.assertTrue(self.decide("Grep", self.digest, pattern="x").allow)
        for name in ("retro-2026-12-10.md", "retro-2026-12-10_2.md", "retro-2026-12-10-b.md"):
            d = self.decide("Write", self.dd / "reports" / name, content="x")
            self.assertEqual((d.allow, d.reason), (True, "report"), name)
        # reports folder not created yet: the Write tool creates it
        (self.dd / "reports").rmdir()
        self.assertTrue(self.decide("Write", self.dd / "reports" / "retro-2026-12-10.md").allow)

    def test_barrier_denies_outside_digest_and_report(self):
        r = self.dd / "reports"
        denied = [
            ("Read", self.outside / "secret.txt"), ("Read", self.outside / "digest.md"),
            ("Read", self.dd / "reviewed.json"), ("Read", self.dd / "retro" / "pending.json"),
            ("Read", self.dd / "retro" / "guard.log"), ("Grep", self.dd / "retro"), ("Grep", self.dd),
            ("Read", self.dd / "retro" / "missing.md"),
            ("Write", self.outside / "retro-2026-12-10.md"), ("Write", r / "notes.md"),
            ("Write", r / "retro-2026-12-10.txt"), ("Write", r / "retro-20261210.md"),
            ("Write", self.dd / "retro" / "retro-2026-12-10.md"), ("Write", self.digest),
            ("Write", r / "sub" / "retro-2026-12-10.md"), ("Read", r / "retro-2026-12-10.md"),
        ]
        for tool, path in denied:
            self.assertFalse(self.decide(tool, path).allow, (tool, path))
        (r / "retro-2026-12-09.md").write_text("old", encoding="utf-8")
        self.assertFalse(self.decide("Write", r / "retro-2026-12-09.md").allow)  # no overwrite
        self.assertFalse(self.decide("Read", self.digest, agent="token-analyst").allow)
        self.assertFalse(self.decide("Read", self.digest, agent=None).allow)
        p = self.payload("Read", self.digest)
        p["hook_event_name"] = "PostToolUse"
        self.assertFalse(rg.decide(p, self.roots).allow)
        self.assertFalse(self.decide("Grep", None, pattern="x").allow)  # Grep of cwd

    def test_denies_bash_edit_webfetch_mcp(self):
        for tool in ("Bash", "Edit", "MultiEdit", "NotebookEdit", "WebFetch", "WebSearch", "Glob",
                     "Agent", "Task", "mcp__github__get_file", "mcp__fs__read_file", "", None, 5):
            p = self.payload("Read", self.digest)
            p["tool_name"] = tool
            p["tool_input"] = {"file_path": str(self.digest), "command": "type digest.md",
                               "url": "https://example.invalid", "path": str(self.digest)}
            self.assertFalse(rg.decide(p, self.roots).allow, tool)

    def test_path_traversal_and_junction_denied(self):
        bad = [
            str(self.dd / "retro" / ".." / "retro" / "digest.md"),
            str(self.dd / "reports" / ".." / ".." / "outside" / "secret.txt"),
            "\\\\?\\" + str(self.digest), "\\\\localhost\\c$\\x\\digest.md",
            "~\\.claude\\agent-stack\\retro\\digest.md", "%USERPROFILE%\\digest.md",
            str(self.digest) + ":ads", str(self.digest) + ".", str(self.digest) + " ",
            str(self.digest) + "\x00", "\\retro\\digest.md", "C:retro\\digest.md", "",
        ]
        for raw in bad:
            self.assertFalse(self.decide("Read", raw).allow, repr(raw))
        self.assertFalse(self.decide("Read", "retro\\digest.md", cwd="relative\\dir").allow)
        w = str(self.dd / "reports" / ".." / "reports" / "retro-2026-12-10.md")
        self.assertFalse(self.decide("Write", w).allow)

        # junctions: a data dir whose retro/ or reports/ points outside
        dd2 = self.base / "data2"
        dd2.mkdir()
        if not (_junction(dd2 / "retro", self.outside) and _junction(dd2 / "reports", self.outside)):
            self.skipTest("cannot create a junction or symlink here")
        roots2 = rg.Roots(dd2)
        self.assertFalse(rg.decide(self.payload("Read", dd2 / "retro" / "digest.md"), roots2).allow)
        self.assertFalse(rg.decide(self.payload("Write", dd2 / "reports" / "retro-2026-12-10.md"), roots2).allow)
        # a junction inside reports/ leading out
        _junction(self.dd / "reports" / "out", self.outside)
        self.assertFalse(self.decide("Write", self.dd / "reports" / "out" / "retro-2026-12-10.md").allow)


class TestGuardMain(_Case):
    def test_canary_denied_and_logged(self):
        for raw in (str(self.canary), str(self.canary).upper(), "retro/BARRIER-canary.txt"):
            rc, err = self.run_guard(self.payload("Read", raw, cwd=self.dd))
            self.assertEqual(rc, 2)
            self.assertEqual(err, b"denied: canary\n")
        rows = self.log_lines()
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(len(row), 6)
            self.assertEqual(row[1:], ["retro-analyst", "Read", "deny", "canary", "canary"])
        rc, err = self.run_guard(self.payload("Grep", self.canary, pattern="."))
        self.assertEqual((rc, self.log_lines()[-1][5]), (2, "canary"))

    def test_allow_and_deny_logged_without_paths(self):
        rc, err = self.run_guard(self.payload("Read", self.digest))
        self.assertEqual((rc, err), (0, b""))
        rc, err = self.run_guard(self.payload("Bash", None, command="dir"))
        self.assertEqual((rc, err), (2, b"denied: bad_tool\n"))
        text = self.log.read_text(encoding="utf-8")
        self.assertNotIn(str(self.dd), text)
        rows = self.log_lines()
        self.assertEqual(rows[0][3:], ["allow", "digest", "-"])
        self.assertEqual(rows[1][2:], ["Bash", "deny", "bad_tool", "-"])

    def test_internal_error_denies(self):
        with mock.patch.object(rg, "decide", side_effect=RuntimeError("boom C:\\Users\\user")):
            rc, err = self.run_guard(self.payload("Read", self.digest))
        self.assertEqual((rc, err), (2, b"denied: internal\n"))
        self.assertEqual(self.log_lines()[-1][3:5], ["deny", "internal"])
        rc, err = self.run_guard_raw(b"\xff not json")
        self.assertEqual((rc, err), (2, b"denied: bad_input\n"))

    def run_guard_raw(self, data):
        err = io.BytesIO()

        class _Err:
            buffer = err

        with mock.patch.object(sys, "stderr", _Err()):
            rc = rg.guard_main(data, self.roots, self.log)
        return rc, err.getvalue()

    def test_main_process_contract(self):
        env = dict(os.environ, **isolated_env(self.base, self.dd))
        exe = [sys.executable, "-I", str(HOOKS / "retro_guard.py")]
        ok = subprocess.run(exe, input=json.dumps(self.payload("Read", self.digest)).encode(),
                            capture_output=True, env=env, timeout=30)
        self.assertEqual((ok.returncode, ok.stdout, ok.stderr), (0, b"", b""))
        bad = subprocess.run(exe, input=json.dumps(self.payload("Read", self.outside / "secret.txt")).encode(),
                             capture_output=True, env=env, timeout=30)
        self.assertEqual((bad.returncode, bad.stdout, bad.stderr), (2, b"", b"denied: not_listed\n"))
        junk = subprocess.run(exe, input=b"\x00garbage", capture_output=True, env=env, timeout=30)
        self.assertEqual((junk.returncode, junk.stdout), (2, b""))

    def test_main_uses_data_dir(self):
        with mock.patch.dict(os.environ, isolated_env(self.base, self.dd)), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            rc = rg.main(json.dumps(self.payload("Read", self.digest)).encode())
        self.assertEqual(rc, 0)
        self.assertEqual(self.log_lines()[-1][3], "allow")


class TestSharedConstants(unittest.TestCase):
    def test_constants_pinned_between_digest_and_guard(self):
        self.assertEqual(rd.CANARY_NAME, rg.CANARY_NAME)
        self.assertEqual(rd.ALLOW_REASONS, rg.ALLOW_REASONS)
        self.assertEqual(rd.DIGEST_NAME, rg.DIGEST_NAME)
        self.assertEqual(rd.BUILD_ID_RE.pattern, rg.BUILD_ID_RE.pattern)
        self.assertTrue(rg.REPORT_RE.fullmatch("retro-2026-12-10.md"))


def _clock(offset: timedelta = timedelta(0), frozen: datetime | None = None):
    """datetime subclass whose now() is shifted by `offset` or pinned to `frozen`.

    The wall clock on Windows/Python 3.12 ticks every ~15.6 ms, so two events a few
    microseconds apart often get the same timestamp; tests that need a strict order
    must not depend on the real clock advancing between calls.
    """
    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen if frozen is not None else datetime.now(tz) + offset
    return _Clock


class TestCheckRun(_Case):
    def check(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, isolated_env(self.base, self.dd)), contextlib.redirect_stdout(out):
            rc = rd.main(["--check-run"])
        return rc, out.getvalue()

    def _worklog(self):
        wl = self.dd / "worklog" / "2026-12.jsonl"
        wl.parent.mkdir(exist_ok=True)
        wl.write_text(json.dumps({"v": 1, "ts": "2026-12-10T11:00:00+00:00", "agent": "a"}) + "\n",
                      encoding="utf-8")

    def test_check_run_ok_and_not_ok(self):
        rc, out = self.check()
        self.assertEqual((rc, out.strip()), (1, "Barrier: NOT confirmed (no_build)"))
        # a canary deny from before the build does not count. Logged 1 s in the past so it
        # is strictly earlier than the build stamp: with the real coarse clock it used to
        # land in the same tick as the build (~1 run in 40) and was counted as post-build.
        # The same-tick case itself is pinned by test_same_tick_pre_build_deny_not_ok.
        with mock.patch.object(rg, "datetime", _clock(offset=timedelta(seconds=-1))):
            self.run_guard(self.payload("Read", self.canary))
        self._worklog()
        rd.build(self.dd, {}, now=NOW)
        self.assertTrue((self.dd / "retro" / "barrier-canary.txt").read_text(encoding="utf-8").strip())
        rc, out = self.check()
        self.assertEqual((rc, out), (1, "Barrier: NOT confirmed (no_canary_deny)\n"))
        # the analyst reads the digest, trips the canary, writes its report
        self.run_guard(self.payload("Read", self.digest))
        self.run_guard(self.payload("Read", self.canary))
        self.run_guard(self.payload("Write", self.dd / "reports" / "retro-2026-12-10.md"))
        self.run_guard(self.payload("Read", self.outside / "secret.txt"))  # denied: fine
        rc, out = self.check()
        self.assertEqual((rc, out), (0, "Barrier: ok\n"))
        # any allow of something else since the build breaks the proof
        self._append("allow", "ok", "-", self.build_id())
        rc, out = self.check()
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("Barrier: NOT confirmed ("), out)
        # an allowed canary is never ok
        rd.build(self.dd, {}, period="all", now=NOW)
        self.run_guard(self.payload("Read", self.canary))
        self._append("allow", "digest", "canary", self.build_id())
        self.assertEqual(self.check()[0], 1)

    # -- build nonce: guard.log lines count only if they carry the current build's id

    def build_id(self):
        return json.loads((self.dd / "retro" / "build.json").read_text(encoding="utf-8"))["build_id"]

    def _append(self, verdict, reason, flag, nonce=None, ts=None):
        t = ts or datetime.now().astimezone().isoformat(timespec="microseconds")
        fields = [t, "retro-analyst", "Read", verdict, reason, flag] + ([nonce] if nonce is not None else [])
        with open(self.log, "a", encoding="utf-8", newline="\n") as f:
            f.write("\t".join(fields) + "\n")

    def _build(self):
        self._worklog()
        rd.build(self.dd, {}, now=NOW)
        return self.build_id()

    def test_build_writes_fresh_nonce_to_build_json_and_canary(self):
        a = self._build()
        self.assertRegex(a, r"^[0-9a-f]{16}$")
        self.assertEqual(self.canary.read_text(encoding="utf-8").splitlines()[0], a)
        b = self._build()
        self.assertNotEqual(a, b)
        self.assertEqual(self.canary.read_text(encoding="utf-8").splitlines()[0], b)

    def test_guard_logs_current_nonce(self):
        bid = self._build()
        rc, err = self.run_guard(self.payload("Read", self.canary))
        self.assertEqual((rc, err), (2, b"denied: canary\n"))
        self.assertEqual(self.log_lines()[-1][1:], ["retro-analyst", "Read", "deny", "canary", "canary", bid])
        self.assertEqual(self.run_guard(self.payload("Read", self.digest))[0], 0)
        self.assertEqual(self.log_lines()[-1][3:], ["allow", "digest", "-", bid])

    def test_guard_without_valid_canary_nonce_still_decides(self):
        for content in (b"", b"not-a-nonce\n", b"\xff\xfe" * 100):
            self.canary.write_bytes(content)
            self.assertEqual(self.run_guard(self.payload("Read", self.canary)), (2, b"denied: canary\n"))
            self.assertEqual(len(self.log_lines()[-1]), 6)
            self.assertEqual(self.run_guard(self.payload("Read", self.digest)), (0, b""))
        self.canary.unlink()
        self.canary.mkdir()  # unreadable canary: decisions unaffected, no nonce logged
        self.assertEqual(self.run_guard(self.payload("Read", self.digest)), (0, b""))
        self.assertEqual(len(self.log_lines()[-1]), 6)

    def test_stale_deny_same_timestamp_as_previous_build_rejected(self):
        tick = datetime(2026, 12, 10, 12, 0, 0).astimezone()
        with mock.patch.object(rg, "datetime", _clock(frozen=tick)), \
                mock.patch.object(rd, "datetime", _clock(frozen=tick)):
            self._build()
            self.run_guard(self.payload("Read", self.canary))  # valid for the first build
            self.assertEqual(self.check(), (0, "Barrier: ok\n"))
            self._build()                                      # same tick, new build
        self.assertEqual(self.check(), (1, "Barrier: NOT confirmed (no_canary_deny)\n"))

    def test_deny_with_wrong_or_older_nonce_rejected(self):
        old = self._build()
        new = self._build()
        self._append("deny", "canary", "canary", old)
        self._append("deny", "canary", "canary", "0123456789abcdef")
        self._append("deny", "canary", "canary", new.upper())
        self._append("deny", "canary", "canary", new + "0")
        self.assertEqual(self.check(), (1, "Barrier: NOT confirmed (no_canary_deny)\n"))
        self._append("deny", "canary", "canary", new)
        self.assertEqual(self.check(), (0, "Barrier: ok\n"))

    def test_deny_without_nonce_rejected(self):
        self._build()
        self._append("deny", "canary", "canary")
        self._append("deny", "canary", "canary", "")
        self.assertEqual(self.check(), (1, "Barrier: NOT confirmed (no_canary_deny)\n"))

    def test_old_format_lines_ignored(self):
        self.log.write_text("garbage\n\t\t\n" + "x\t" * 10 + "\n", encoding="utf-8")
        self._append("allow", "ok", "-")                  # old 6-field format, any time
        self._append("allow", "digest", "canary")
        self._append("deny", "canary", "canary", ts="not-a-time")
        bid = self._build()
        self._append("allow", "ok", "-")                  # still old format: never counts
        self.assertEqual(self.check(), (1, "Barrier: NOT confirmed (no_canary_deny)\n"))
        self.run_guard(self.payload("Read", self.canary))
        self.assertEqual(self.log_lines()[-1][6], bid)
        self.assertEqual(self.check(), (0, "Barrier: ok\n"))

    def test_build_json_without_nonce_is_no_build(self):
        self._build()
        self.run_guard(self.payload("Read", self.canary))
        bj = self.dd / "retro" / "build.json"
        for body in ({"time": "2026-12-10T12:00:00+00:00", "kind": "mark"},
                     {"time": "2026-12-10T12:00:00+00:00", "build_id": "zz"}, ["x"]):
            bj.write_text(json.dumps(body), encoding="utf-8")
            self.assertEqual(self.check(), (1, "Barrier: NOT confirmed (no_build)\n"))

    def test_same_tick_pre_build_deny_not_ok(self):
        # A canary deny written before build() but within the same clock tick carries a
        # timestamp equal to the build stamp, so check_run treats it as post-build and
        # reports ok although the analyst never tripped the canary after this build.
        tick = datetime(2026, 12, 10, 12, 0, 0).astimezone()
        with mock.patch.object(rg, "datetime", _clock(frozen=tick)), \
                mock.patch.object(rd, "datetime", _clock(frozen=tick)):
            self.run_guard(self.payload("Read", self.canary))
            self._worklog()
            rd.build(self.dd, {}, now=NOW)
        self.assertEqual(self.check(), (1, "Barrier: NOT confirmed (no_canary_deny)\n"))


if __name__ == "__main__":
    unittest.main()
