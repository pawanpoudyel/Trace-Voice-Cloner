"""Shared helpers for the structural checks: Finding, source discovery, small AST utilities."""

from __future__ import annotations

import ast
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

PACKAGE = "src/trace_vc"


@dataclass(frozen=True)
class Finding:
    """One violation. Printed as `ID file:line message → docs/RULES.md#ID`."""

    id: str
    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.id} {self.path}:{self.line} {self.message} \u2192 docs/RULES.md#{self.id}"


class Source(NamedTuple):
    rel: str  # posix path inside src/trace_vc (e.g. "audio/engine.py")
    display: str  # posix path relative to the repo root
    tree: ast.Module
    text: str


def _parse(path: Path, rel: str, display: str) -> Source | None:
    text = path.read_text(encoding="utf-8")
    try:
        return Source(rel, display, ast.parse(text, filename=display), text)
    except SyntaxError:
        return None


def sources(root: Path, base: str = PACKAGE) -> list[Source]:
    """Every parseable .py file under `root/base`, sorted by path."""
    top = root / base
    found: list[Source] = []
    if not top.is_dir():
        return found
    for path in sorted(top.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        parsed = _parse(path, path.relative_to(top).as_posix(), path.relative_to(root).as_posix())
        if parsed is not None:
            found.append(parsed)
    return found


def third_party_sources(root: Path) -> list[Source]:
    """Vendored code: every .py under `root/third_party`."""
    return sources(root, "third_party")


def dotted(node: ast.AST) -> str | None:
    """`a.b.c` for a Name/Attribute chain, else None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def root_name(node: ast.AST) -> str | None:
    """Leftmost identifier of an attribute/call chain (`self.a.b()` -> `self`)."""
    while True:
        if isinstance(node, ast.Attribute):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            break
    return node.id if isinstance(node, ast.Name) else None


def call_name(call: ast.Call) -> str | None:
    """Last name of the callee: `a.b.c()` -> `c`, `f()` -> `f`."""
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def walk_scoped(
    node: ast.AST, scope: tuple[ast.FunctionDef | ast.AsyncFunctionDef, ...] = ()
) -> Iterator[tuple[ast.AST, tuple[ast.FunctionDef | ast.AsyncFunctionDef, ...]]]:
    """Yield (node, enclosing functions outermost-first) for every node below `node` (inclusive)."""
    yield node, scope
    inner = scope
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        inner = (*scope, node)
    for child in ast.iter_child_nodes(node):
        yield from walk_scoped(child, inner)


def string_arg(call: ast.Call, position: int, keyword: str) -> ast.expr | None:
    """The positional or keyword argument of `call`, if present."""
    if len(call.args) > position:
        return call.args[position]
    for kw in call.keywords:
        if kw.arg == keyword:
            return kw.value
    return None


def is_const_str(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def child_env(root: Path) -> dict[str, str]:
    """Environment for child processes: every dev install stays inside the repo (owner rule 1)."""
    env = dict(os.environ)
    env.setdefault("UV_PYTHON_INSTALL_DIR", str(root / ".cache" / "python"))
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("UV_CACHE_DIR", str(root / ".cache" / "uv"))
    return env
