"""Shared test helper: a temporary private folder with neutral placeholder patterns.

Not a test module (no `test` prefix). The names below are invented placeholders.
"""

import json
import os
from pathlib import Path

PRIVATE_ENV = "AGENT_STACK_PRIVATE"

# Placeholder project/customer names and a placeholder folder name.
NAME_A = "Acmeproj"
NAME_B = "Globexco"
FOLDER = "Sample Folder"
GPU = "GPU-9999"

PATTERNS = {
    "version": 1,
    "patterns": [
        {"label": "project folder", "regex": FOLDER, "ignore_case": True, "scopes": ["personal"]},
        {"label": "project/customer name", "regex": f"{NAME_A}|{NAME_B}", "ignore_case": True,
         "scopes": ["personal", "tests"]},
        {"label": "source project name", "regex": NAME_A, "ignore_case": True, "scopes": ["local-ai"]},
        {"label": "GPU model", "regex": GPU, "ignore_case": False, "scopes": ["local-ai"]},
    ],
}


def make_private(parent: Path, patterns: dict | None = None) -> Path:
    """Create <parent>/private with personal-patterns.json and empty baseline folders."""
    root = Path(parent) / "private"
    (root / "_baseline" / "agents").mkdir(parents=True)
    (root / "_baseline" / "local-ai" / "agents").mkdir(parents=True)
    (root / "personal-patterns.json").write_text(json.dumps(PATTERNS if patterns is None else patterns),
                                                 encoding="utf-8")
    return root


def clean_env(**extra: str) -> dict:
    """The current environment without the private-folder variable, plus `extra`."""
    env = {k: v for k, v in os.environ.items() if k != PRIVATE_ENV}
    env.update(extra)
    return env
