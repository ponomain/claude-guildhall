"""agent_stack_cli must not crash when a path has characters outside the console code page.

Reproduces a Windows console set to cp1251 with stdout redirected to a pipe: PYTHONIOENCODING=cp1251
forces that stream encoding on any OS (so the run is not under -I, which would ignore it). The home
folder and the exclude entry carry Greek and CJK letters that cp1251 cannot encode. Fictitious data.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "agent_stack_cli.py"
ODD = "Ωmega-日本"


class NonCodePagePathTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cli-encoding-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / f"home {ODD}"
        (self.home / ".claude").mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("AGENT_STACK_DATA", "AGENT_STACK_LOG", "CLAUDE_CONFIG_DIR", "PYTHONUTF8")}
        self.env.update(USERPROFILE=str(self.home), HOME=str(self.home), PYTHONIOENCODING="cp1251",
                        PYTHONDONTWRITEBYTECODE="1")

    def run_cli(self, *argv):
        res = subprocess.run([sys.executable, "-B", str(SCRIPT), *argv], capture_output=True, env=self.env,
                             cwd=str(self.home), timeout=60)
        self.assertEqual(0, res.returncode, res.stderr.decode("utf-8", "replace"))
        return res.stdout.decode("utf-8")

    def test_status_with_non_cp1251_home(self):
        self.assertIn(ODD, self.run_cli("status"))

    def test_exclude_list_with_non_cp1251_entry(self):
        dd = self.home / ".claude" / "agent-stack"
        dd.mkdir()
        (dd / "ai-log-exclude.txt").write_text(f"D:/work/{ODD}\n", encoding="utf-8")
        self.assertIn(f"D:/work/{ODD}", self.run_cli("exclude", "list"))


if __name__ == "__main__":
    unittest.main()
