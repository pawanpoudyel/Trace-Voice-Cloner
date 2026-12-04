"""PRIV001 (audio never written) and PRIV002 (keystrokes never logged)."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import (
    Finding,
    Source,
    call_name,
    dotted,
    is_const_str,
    root_name,
    sources,
    string_arg,
)

AUDIO_WRITER = "storage/voices.py"
NUMPY_SAVES = {"save", "savez", "savez_compressed", "savetxt"}
LOG_ROOTS = {"log", "logging", "logger", "_log", "_logger"}
LOG_METHODS = {"debug", "info", "warning", "error", "critical", "exception", "event", "log"}


def _priv001(src: Source) -> list[Finding]:
    found: list[Finding] = []
    for node in ast.walk(src.tree):
        if not isinstance(node, ast.Call):
            continue
        full = dotted(node.func) or ""
        name = call_name(node)
        bad: str | None = None
        if name == "open" and full.endswith("wave.open"):
            mode = is_const_str(string_arg(node, 1, "mode"))
            if mode is None or "w" in mode:
                bad = "wave.open(..., 'wb')"
        elif root_name(node.func) in {"np", "numpy"} and name in NUMPY_SAVES:
            bad = f"numpy {name}()"
        elif full in {"torch.save", "pickle.dump", "dill.dump"}:
            bad = f"{full}()"
        elif name == "tofile":
            bad = ".tofile()"
        if bad and src.rel != AUDIO_WRITER:
            found.append(Finding("PRIV001", src.display, node.lineno, f"{bad} outside storage/voices.py"))
    return found


def _priv002(src: Source) -> list[Finding]:
    found: list[Finding] = []
    for node in ast.walk(src.tree):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "logging" for a in node.names):
            found.append(Finding("PRIV002", src.display, node.lineno, "hotkey/ must not import logging"))
        elif isinstance(node, ast.Call):
            name = call_name(node)
            is_method = isinstance(node.func, ast.Attribute)
            if name == "print" and not is_method:
                found.append(Finding("PRIV002", src.display, node.lineno, "print() in hotkey/"))
            elif root_name(node.func) in LOG_ROOTS or (is_method and name in LOG_METHODS):
                allowed = (
                    name == "event"
                    and is_const_str(node.args[0] if node.args else None) == "hotkey_set"
                    and {k.arg for k in node.keywords} <= {"name"}
                    and len(node.args) == 1
                )
                if not allowed:
                    found.append(
                        Finding(
                            "PRIV002",
                            src.display,
                            node.lineno,
                            "logging call in hotkey/ (only log.event('hotkey_set', name=...))",
                        )
                    )
    return found


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for src in sources(root):
        found.extend(_priv001(src))
        if src.rel.startswith("hotkey/"):
            found.extend(_priv002(src))
    return found
