"""MODEL001: engines are constructed only through `infer.engines.base.create`."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, call_name, sources

ENGINES_DIR = "infer/engines/"


def run(root: Path) -> list[Finding]:
    srcs = sources(root)
    classes: set[str] = set()
    for src in srcs:
        if src.rel.startswith(ENGINES_DIR) and src.rel != f"{ENGINES_DIR}base.py":
            classes.update(
                n.name
                for n in ast.walk(src.tree)
                if isinstance(n, ast.ClassDef) and n.name.endswith("Engine")
            )
    classes.update({"FakeEngine", "IdentityEngine"})
    found: list[Finding] = []
    for src in srcs:
        if src.rel.startswith(ENGINES_DIR):
            continue
        for node in ast.walk(src.tree):
            if isinstance(node, ast.Call) and call_name(node) in classes:
                found.append(
                    Finding(
                        "MODEL001",
                        src.display,
                        node.lineno,
                        f"{call_name(node)}() constructed directly; use base.create",
                    )
                )
    return found
