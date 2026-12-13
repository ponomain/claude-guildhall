"""Tests for guildhall_setup.render.

Run: <PY> -I -B -m unittest discover -s <REPO>\\guildhall_setup\\tests -t <REPO>
"""
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from guildhall_setup.render import RenderError, UnsafePathError, check_path, render  # noqa: E402

TOKENS = {
    "<PY>": "C:/Python312/python.exe",
    "<HOOKS_DIR>": "C:/Users/demo/.claude/agent-stack/hooks",
    "<DELEGATION>": "C:/Users/demo/.claude/agent-stack/DELEGATION.md",
}

TEMPLATE = """\
# Help
Always here.
<!-- part:jvm -->
- `/jvm` resumes JVM work.
<!-- /part -->
<!-- part:logging -->
- `/privacy` via '<PY>' -I '<HOOKS_DIR>/agent_stack_cli.py'
<!-- /part -->
<!-- part:tokens -->
- `/token-review`
<!-- /part -->
Rules: <DELEGATION>. Data: <DATA_DIR>.
"""


class RenderTests(unittest.TestCase):
    def test_tokens_replaced(self):
        out = render("'<PY>' -I '<HOOKS_DIR>/x.py' <DELEGATION>", TOKENS, set())
        self.assertEqual("'C:/Python312/python.exe' -I 'C:/Users/demo/.claude/agent-stack/hooks/x.py' "
                         "C:/Users/demo/.claude/agent-stack/DELEGATION.md", out)

    def test_render_strips_unselected_parts(self):
        out = render(TEMPLATE, TOKENS, {"jvm", "logging"})
        self.assertIn("- `/jvm` resumes JVM work.\n", out)
        self.assertIn("agent_stack_cli.py", out)
        self.assertNotIn("/token-review", out)
        self.assertNotIn("<!--", out)
        self.assertIn("<DATA_DIR>", out, "only the three installer tokens are replaced")
        self.assertEqual("# Help\nAlways here.\n- `/jvm` resumes JVM work.\n", out[: out.index("- `/privacy`")])

    def test_render_no_parts_keeps_rest(self):
        out = render(TEMPLATE, TOKENS, set())
        self.assertEqual("# Help\nAlways here.\nRules: C:/Users/demo/.claude/agent-stack/DELEGATION.md. Data: <DATA_DIR>.\n", out)

    def test_unbalanced_or_unknown_block_raises(self):
        for bad in ("<!-- part:jvm -->\nx\n", "x\n<!-- /part -->\n", "<!-- part:nope -->\nx\n<!-- /part -->\n",
                    "<!-- part:jvm -->\n<!-- part:guard -->\nx\n<!-- /part -->\n<!-- /part -->\n"):
            with self.subTest(bad=bad), self.assertRaises(RenderError):
                render(bad, TOKENS, {"jvm", "guard"})

    def test_crlf_template(self):
        out = render(TEMPLATE.replace("\n", "\r\n"), TOKENS, {"jvm"})
        self.assertIn("- `/jvm` resumes JVM work.\r\n", out)
        self.assertNotIn("<!--", out)
        self.assertNotIn("/privacy", out)

    def test_unsafe_token_value_raises(self):
        with self.assertRaises(UnsafePathError):
            render("<PY>", {"<PY>": "C:/it's/python.exe"}, set())


class CheckPathTests(unittest.TestCase):
    def test_check_path_rejects_quotes(self):
        for bad in ("C:/a'b", 'C:/a"b', "C:/a`b", "C:/a$b", "C:/a%USERNAME%", "C:/a\nb", "C:/a\x00b"):
            with self.subTest(bad=bad), self.assertRaises(UnsafePathError):
                check_path(bad)

    def test_check_path_accepts_space_and_cyrillic(self):
        check_path("C:/Users/Тест User/.claude/agent-stack/hooks")
        check_path("C:/Program Files (x86)/Python312/python.exe")


if __name__ == "__main__":
    unittest.main()
