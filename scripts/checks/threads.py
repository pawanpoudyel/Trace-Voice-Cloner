"""THREAD001: threads only via app/threads.py; Tk and ui imported only by app/ui."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, dotted, sources

THREADS_FILE = "app/threads.py"
THREAD_CTORS = {
    "threading.Thread",
    "threading.Timer",
    "Thread",
    "Timer",
    "ThreadPoolExecutor",
    "futures.ThreadPoolExecutor",
}
THREAD_BASES = {"threading.Thread", "Thread"}


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for src in sources(root):
        top = src.rel.split("/")[0]
        for node in ast.walk(src.tree):
            if src.rel != THREADS_FILE:
                if isinstance(node, ast.Call) and (dotted(node.func) or "") in THREAD_CTORS:
                    found.append(
                        Finding(
                            "THREAD001", src.display, node.lineno, "thread created outside app/threads.py"
                        )
                    )
                elif isinstance(node, ast.ClassDef) and any(
                    (dotted(b) or "") in THREAD_BASES for b in node.bases
                ):
                    found.append(
                        Finding(
                            "THREAD001", src.display, node.lineno, "Thread subclass outside app/threads.py"
                        )
                    )
            if isinstance(node, ast.Import | ast.ImportFrom) and top not in {"app", "ui"}:
                modules = (
                    [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                )
                if isinstance(node, ast.ImportFrom) and node.module == "trace_vc":
                    modules += [f"trace_vc.{a.name}" for a in node.names]
                for module in modules:
                    if (
                        module.split(".")[0] == "tkinter"
                        or module == "trace_vc.ui"
                        or module.startswith("trace_vc.ui.")
                    ):
                        found.append(
                            Finding(
                                "THREAD001",
                                src.display,
                                node.lineno,
                                f"{module} imported outside app/ and ui/",
                            )
                        )
    return found
