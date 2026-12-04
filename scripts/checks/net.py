"""NET001 (AST part: no hub downloads, no network-capable from_pretrained) and PICKLE001 (no unsafe loading).

The import bans for requests/urllib.request/httpx/socket are import-linter contracts in `.importlinter`.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, Source, call_name, dotted, sources, third_party_sources

HUB_CALLS = {"hf_hub_download", "snapshot_download"}
PICKLE_CALLS = {"pickle.load", "pickle.loads", "pickle.Unpickler", "cPickle.load", "cPickle.loads"}


def _net001(src: Source) -> list[Finding]:
    found: list[Finding] = []
    for node in ast.walk(src.tree):
        if not isinstance(node, ast.Call):
            continue
        name = call_name(node)
        if name in HUB_CALLS:
            found.append(Finding("NET001", src.display, node.lineno, f"{name}() downloads from the network"))
        elif name == "from_pretrained":
            offline = any(
                kw.arg == "local_files_only" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                for kw in node.keywords
            )
            if not offline:
                found.append(
                    Finding(
                        "NET001", src.display, node.lineno, "from_pretrained() without local_files_only=True"
                    )
                )
    return found


def _pickle001(src: Source) -> list[Finding]:
    found: list[Finding] = []
    for node in ast.walk(src.tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(m.split(".")[0] == "dill" for m in modules):
                found.append(Finding("PICKLE001", src.display, node.lineno, "dill is banned"))
            if isinstance(node, ast.ImportFrom) and node.module in {"pickle", "torch"}:
                for alias in node.names:
                    if alias.name in {"load", "loads", "Unpickler"}:
                        found.append(
                            Finding(
                                "PICKLE001",
                                src.display,
                                node.lineno,
                                f"from {node.module} import {alias.name}",
                            )
                        )
        elif isinstance(node, ast.Call):
            full = dotted(node.func) or ""
            if (
                full in PICKLE_CALLS
                or (full.endswith(".load") and full.split(".")[0] == "torch")
                or full.startswith("dill.")
            ):
                found.append(
                    Finding(
                        "PICKLE001", src.display, node.lineno, f"{full}() loads unsafe data; use safetensors"
                    )
                )
    return found


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for src in [*sources(root), *third_party_sources(root)]:
        found.extend(_net001(src))
        found.extend(_pickle001(src))
    return found
