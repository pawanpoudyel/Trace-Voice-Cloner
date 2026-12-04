"""WRITE001: file writes only through storage/atomic.py (sanctioned exceptions listed in docs/RULES.md)."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, Source, call_name, dotted, is_const_str, sources, string_arg

ATOMIC = "storage/atomic.py"
# (file, call) pairs that cannot be atomic: documented in diag/log.py.
SANCTIONED = {("diag/log.py", "RotatingFileHandler"), ("diag/log.py", "os.open")}
WRITE_METHODS = {"write_text", "write_bytes"}
SHUTIL_WRITES = {"rmtree", "copy", "copy2", "copyfile", "copytree", "move"}
OS_WRITES = {"replace", "rename", "remove", "unlink", "rmdir", "removedirs"}
FILE_HANDLERS = {"RotatingFileHandler", "FileHandler", "TimedRotatingFileHandler", "WatchedFileHandler"}


def _writes_mode(call: ast.Call) -> bool:
    """True for write-ish (or unprovable) modes of open()/io.open()/Path.open()."""
    func = call.func
    full = dotted(func) or ""
    if full == "wave.open":
        return False  # audio writes are PRIV001's rule
    if isinstance(func, ast.Name) or full in {"io.open", "os.fdopen", "codecs.open"}:
        mode_node = string_arg(call, 1, "mode")
        if mode_node is None:
            return False  # default is "r"
        mode = is_const_str(mode_node)
        return mode is None or any(c in mode for c in "wax+")
    # Path.open(mode): only a literal or keyword mode counts (`gate.open(generation)` is not a file)
    mode_node = call.args[0] if call.args and is_const_str(call.args[0]) is not None else None
    for kw in call.keywords:
        if kw.arg == "mode":
            mode_node = kw.value
    if mode_node is None:
        return False
    mode = is_const_str(mode_node)
    return mode is None or any(c in mode for c in "wax+")


def _violations(src: Source) -> list[tuple[int, str, str]]:
    out: list[tuple[int, str, str]] = []
    for node in ast.walk(src.tree):
        if not isinstance(node, ast.Call):
            continue
        name = call_name(node)
        full = dotted(node.func) or ""
        if name == "open" and _writes_mode(node):
            out.append((node.lineno, "open(..., write mode)", full or "open"))
        elif name in WRITE_METHODS:
            out.append((node.lineno, f".{name}()", name))
        elif full == "json.dump":
            out.append((node.lineno, "json.dump()", full))
        elif (
            (full.startswith("shutil.") and name in SHUTIL_WRITES)
            or full == "os.open"
            or (full.startswith("os.") and name in OS_WRITES)
        ):
            out.append((node.lineno, f"{full}()", full))
        elif name in FILE_HANDLERS:
            out.append((node.lineno, f"{name}()", name))
        elif isinstance(node.func, ast.Attribute) and name in {"unlink", "rmdir"}:
            out.append((node.lineno, f".{name}()", name))
    return out


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for src in sources(root):
        if src.rel == ATOMIC:
            continue
        for line, what, key in _violations(src):
            if (src.rel, key) in SANCTIONED:
                continue
            found.append(Finding("WRITE001", src.display, line, f"{what} outside storage/atomic.py"))
    return found
