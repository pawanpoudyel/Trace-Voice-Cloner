"""PATH001: APPDATA, Program Files, expanduser only in storage/paths.py; tempfile nowhere."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, sources

PATHS_FILE = "storage/paths.py"
TOKENS = ("APPDATA", "LOCALAPPDATA", "Program Files", "ProgramFiles", "expanduser")


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for src in sources(root):
        for node in ast.walk(src.tree):
            if isinstance(node, ast.Import | ast.ImportFrom):
                modules = (
                    [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                )
                if any(m.split(".")[0] == "tempfile" for m in modules):
                    found.append(
                        Finding("PATH001", src.display, node.lineno, "tempfile is banned everywhere")
                    )
            elif src.rel != PATHS_FILE:
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    hit = next((t for t in TOKENS if t in node.value), None)
                    if hit:
                        found.append(
                            Finding("PATH001", src.display, node.lineno, f"`{hit}` outside storage/paths.py")
                        )
                elif isinstance(node, ast.Attribute) and node.attr in {"expanduser", "gettempdir", "home"}:
                    found.append(
                        Finding("PATH001", src.display, node.lineno, f".{node.attr} outside storage/paths.py")
                    )
    return found
