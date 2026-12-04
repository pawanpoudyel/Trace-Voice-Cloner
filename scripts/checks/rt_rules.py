"""RT002-RT006: AST rules for `@rt_callback` bodies, and the marker on every stream callback.

RT001 (forbidden imports in audio.rt) is an import-linter contract in `.importlinter`.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, Source, call_name, root_name, sources, walk_scoped

NUMPY_ROOTS = {"np", "numpy"}
NUMPY_ALLOCATORS = {
    "zeros", "ones", "empty", "full", "array", "asarray", "ascontiguousarray", "concatenate", "stack",
    "hstack", "vstack", "arange", "linspace", "tile", "repeat", "zeros_like", "ones_like", "empty_like",
    "full_like", "copy", "append", "pad",
}  # fmt: skip
ALLOC_METHODS = {"astype", "copy", "tolist", "tobytes", "flatten", "concatenate"}
ALLOC_BUILTINS = {"list", "dict", "set", "bytearray", "bytes", "sorted", "tuple"}
BLOCKING_METHODS = {"acquire", "wait", "join", "put", "put_nowait", "sleep"}
LOG_ROOTS = {"log", "logging", "logger", "_log", "_logger"}
LOG_METHODS = {"debug", "info", "warning", "error", "critical", "exception", "event"}


def _is_marked(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for deco in function.decorator_list:
        target = deco.func if isinstance(deco, ast.Call) else deco
        if (isinstance(target, ast.Name) and target.id == "rt_callback") or (
            isinstance(target, ast.Attribute) and target.attr == "rt_callback"
        ):
            return True
    return False


def _body_findings(src: Source, function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[Finding]:
    found: list[Finding] = []

    def add(rule: str, node: ast.AST, what: str) -> None:
        found.append(
            Finding(
                rule,
                src.display,
                getattr(node, "lineno", function.lineno),
                f"{what} in @rt_callback {function.name}",
            )
        )

    for node in ast.walk(function):
        if node is function:
            continue
        if isinstance(node, ast.With | ast.AsyncWith):
            add("RT002", node, "`with` (lock or file)")
        elif isinstance(node, ast.Import | ast.ImportFrom):
            add("RT005", node, "import")
        elif isinstance(node, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
            add("RT005", node, "comprehension (allocates)")
        elif isinstance(node, ast.JoinedStr):
            add("RT005", node, "f-string (allocates)")
        elif isinstance(node, ast.Lambda):
            add("RT005", node, "lambda (allocates)")
        elif isinstance(node, ast.Call):
            name = call_name(node)
            root = root_name(node.func)
            is_method = isinstance(node.func, ast.Attribute)
            if name in {"print", "open", "input"} and not is_method:
                add("RT003", node, f"{name}() (I/O)")
            elif root in LOG_ROOTS or (is_method and name in LOG_METHODS):
                add("RT003", node, f"logging call {name}()")
            elif name in BLOCKING_METHODS:
                add("RT002", node, f"blocking call {name}()")
            elif is_method and root in NUMPY_ROOTS and name in NUMPY_ALLOCATORS:
                add("RT004", node, f"numpy allocator {root}.{name}()")
            elif is_method and name in ALLOC_METHODS:
                add("RT004", node, f"allocating method .{name}()")
            elif not is_method and name in ALLOC_BUILTINS:
                add("RT004", node, f"allocating builtin {name}()")
    return found


def _resolve_callback(
    expr: ast.expr, scope: tuple[ast.FunctionDef | ast.AsyncFunctionDef, ...], marked: set[str]
) -> str | None:
    """None when `expr` is a marked callback, else why not."""
    if isinstance(expr, ast.Attribute):
        return None if expr.attr in marked else f"{ast.unparse(expr)} is not an @rt_callback"
    if isinstance(expr, ast.IfExp):
        return _resolve_callback(expr.body, scope, marked) or _resolve_callback(expr.orelse, scope, marked)
    if isinstance(expr, ast.Name) and scope:
        for node in ast.walk(scope[-1]):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == expr.id for t in node.targets
            ):
                return _resolve_callback(node.value, scope, marked)
    return f"cannot prove {ast.unparse(expr)} is an @rt_callback"


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    srcs = sources(root)
    marked: set[str] = set()
    for src in srcs:
        for node in ast.walk(src.tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _is_marked(node):
                marked.add(node.name)
                found.extend(_body_findings(src, node))
    for src in srcs:
        for node, scope in walk_scoped(src.tree):
            if isinstance(node, ast.Call) and call_name(node) == "open_stream":
                callback = node.args[2] if len(node.args) > 2 else None
                for kw in node.keywords:
                    if kw.arg == "callback":
                        callback = kw.value
                if callback is None:
                    continue
                problem = _resolve_callback(callback, scope, marked)
                if problem:
                    found.append(
                        Finding(
                            "RT006",
                            src.display,
                            node.lineno,
                            f"stream callback without the marker: {problem}",
                        )
                    )
    return found
