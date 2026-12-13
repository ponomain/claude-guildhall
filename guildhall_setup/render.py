"""Token substitution and part blocks for installed text files.

- Only `<PY>`, `<HOOKS_DIR>` and `<DELEGATION>` are replaced. Other placeholders such as `<DATA_DIR>`
  are runtime words in the agent texts and stay as they are.
- A block `<!-- part:X -->` ... `<!-- /part -->` (each marker on its own line) is kept, without its
  marker lines, when part X is selected, and removed whole otherwise. Nesting, unknown part names and
  unbalanced markers raise RenderError, so a broken template never installs half-rendered.
- Token values end up inside single-quoted shell words of the commands and the agents' YAML, so a
  value with a quote, backtick, `$`, `%`, or a control character is refused (UnsafePathError).
  settings.json hooks do not go through here: they are exec form (settings.hooks_from_example).
"""
from __future__ import annotations

import re

TOKENS = ("<PY>", "<HOOKS_DIR>", "<DELEGATION>")
KNOWN_PARTS = ("jvm", "local-ai", "llm-app", "logging", "guard", "tokens")

# `%` is refused too: cmd.exe expands %NAME% inside double quotes.
_UNSAFE = set("'\"`$%")

_BLOCK = re.compile(
    r"^[ \t]*<!-- part:(?P<name>[A-Za-z0-9_-]+) -->[ \t]*\r?\n"
    r"(?P<body>.*?)"
    r"^[ \t]*<!-- /part -->[ \t]*(?:\r?\n|\Z)",
    re.MULTILINE | re.DOTALL,
)
_MARKER = re.compile(r"<!--\s*/?part\b")


class RenderError(ValueError):
    """The template has an unknown, nested or unbalanced part block."""


class UnsafePathError(ValueError):
    """A path contains a character that would break a hook command or a quoted command line."""


def check_path(value: str) -> None:
    bad = sorted({ch for ch in value if ch in _UNSAFE or ord(ch) < 32 or ord(ch) == 127})
    if bad:
        shown = ", ".join(repr(ch) for ch in bad)
        raise UnsafePathError(f"the path contains characters the hook commands cannot carry: {shown}")


def _strip_parts(text: str, parts: set[str]) -> str:
    def keep_or_drop(match: re.Match) -> str:
        name, body = match.group("name"), match.group("body")
        if name not in KNOWN_PARTS:
            raise RenderError(f"unknown part block: {name}")
        if _MARKER.search(body):
            raise RenderError(f"nested part block inside: {name}")
        return body if name in parts else ""

    out = _BLOCK.sub(keep_or_drop, text)
    if _MARKER.search(out):
        raise RenderError("unbalanced part marker (each marker must sit on its own line)")
    return out


def render(text: str, tokens: dict[str, str], parts: set[str]) -> str:
    for value in tokens.values():
        check_path(value)
    out = _strip_parts(text, set(parts))
    for token in TOKENS:
        if token in tokens:
            out = out.replace(token, tokens[token])
    return out
