"""NAME001/NAME002: no ambiguous audio identifiers (use real_mic, virtual_mic, headphones, take, ...)."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, sources

BARE = {"mic", "mics", "output", "outputs", "device", "devices", "input", "inputs"}
AMBIGUOUS_SUFFIXES = ("_device",)
ALLOWED_MIC_SUFFIXES = ("real_mic", "virtual_mic")


def _identifiers(tree: ast.Module) -> list[tuple[str, int]]:
    """Names the code binds or reads; call keyword names (external APIs) and attribute loads are exempt."""
    names: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.append((node.id, node.lineno))
        elif isinstance(node, ast.arg):
            names.append((node.arg, node.lineno))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.append((node.name, node.lineno))
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            names.append((node.attr, node.lineno))
        elif isinstance(node, ast.alias):
            names.append(
                (node.asname or node.name.split(".")[-1], node.lineno if hasattr(node, "lineno") else 1)
            )
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.append((node.name, node.lineno))
    return names


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for src in sources(root):
        for name, line in _identifiers(src.tree):
            lowered = name.lower()
            if lowered in BARE:
                found.append(
                    Finding(
                        "NAME001",
                        src.display,
                        line,
                        f"bare `{name}`: use real_mic, virtual_mic, headphones, take, ...",
                    )
                )
            elif lowered.endswith(AMBIGUOUS_SUFFIXES) or (
                lowered.endswith("_mic") and not lowered.endswith(ALLOWED_MIC_SUFFIXES)
            ):
                found.append(
                    Finding(
                        "NAME002",
                        src.display,
                        line,
                        f"ambiguous `{name}`: name the role (real_mic, virtual_mic, headphones)",
                    )
                )
    return found
