"""LEAK001-LEAK003: one writer to the virtual mic, the gate opens from one place, close() comes first."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.common import Finding, Source, call_name, dotted, sources, walk_scoped

STREAM_FILES = {"audio/backend.py", "audio/engine.py"}
CABLE_STRING_FILES = STREAM_FILES | {"core/roles.py"}
STREAM_CTORS = {"InputStream", "OutputStream", "Stream", "RawInputStream", "RawOutputStream", "RawStream"}
OPEN_GATE_SITES = {("app/controller.py", "_open_gate"), ("audio/engine.py", "open_gate")}


def _leak001(src: Source) -> list[Finding]:
    found: list[Finding] = []
    for node, scope in walk_scoped(src.tree):
        if isinstance(node, ast.Call):
            name = call_name(node)
            opens = name == "open_stream" or (name in STREAM_CTORS)
            if opens and src.rel not in STREAM_FILES:
                found.append(
                    Finding(
                        "LEAK001",
                        src.display,
                        node.lineno,
                        f"stream opened outside audio/backend.py or engine.py ({name})",
                    )
                )
            if (
                name == "open_stream"
                and src.rel == "audio/engine.py"
                and not any(f.name == "_open_virtual_mic" for f in scope)
                and any(
                    isinstance(sub, ast.Attribute) and sub.attr == "VIRTUAL_MIC"
                    for arg in node.args
                    for sub in ast.walk(arg)
                )
            ):
                found.append(
                    Finding(
                        "LEAK001",
                        src.display,
                        node.lineno,
                        "virtual-mic stream opened outside _open_virtual_mic",
                    )
                )
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "CABLE " in node.value
            and src.rel not in CABLE_STRING_FILES
        ):
            found.append(
                Finding("LEAK001", src.display, node.lineno, 'a "CABLE " device name outside core/roles.py')
            )
    if src.rel == "audio/engine.py":
        found.extend(_virtual_mic_binding(src))
    return found


def _virtual_mic_binding(src: Source) -> list[Finding]:
    """`_open_virtual_mic` must take a VirtualMicGate and bind exactly `<that parameter>.render`."""
    for node in ast.walk(src.tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_open_virtual_mic":
            gates = [
                a.arg
                for a in node.args.args
                if a.annotation is not None and "VirtualMicGate" in ast.unparse(a.annotation)
            ]
            if not gates:
                return [
                    Finding(
                        "LEAK001", src.display, node.lineno, "_open_virtual_mic must take a VirtualMicGate"
                    )
                ]
            bad: list[Finding] = []
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and call_name(call) == "open_stream":
                    callback = call.args[2] if len(call.args) > 2 else None
                    if callback is None or dotted(callback) != f"{gates[0]}.render":
                        bad.append(
                            Finding(
                                "LEAK001",
                                src.display,
                                call.lineno,
                                f"virtual-mic callback must be {gates[0]}.render",
                            )
                        )
            return bad
    return [Finding("LEAK001", src.display, 1, "audio/engine.py must define _open_virtual_mic")]


def _leak002(src: Source) -> list[Finding]:
    found: list[Finding] = []
    for node, scope in walk_scoped(src.tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        attr = node.func.attr
        receiver = dotted(node.func.value) or ""
        is_open = attr == "open_gate" or (attr == "open" and receiver.lower().endswith("gate"))
        if not is_open:
            continue
        if not any((src.rel, f.name) in OPEN_GATE_SITES for f in scope):
            found.append(
                Finding(
                    "LEAK002",
                    src.display,
                    node.lineno,
                    "the gate may be opened only by the controller's OpenGate handler",
                )
            )
    return found


def _leak003(src: Source) -> list[Finding]:
    """In the edge handler's DOWN branch, `gate.close()` must come before any post to the events queue."""
    handler: ast.FunctionDef | None = None
    for node in ast.walk(src.tree):
        if isinstance(node, ast.FunctionDef) and node.name == "handle_key":
            handler = node
    if handler is None:
        return [Finding("LEAK003", src.display, 1, "edge handler handle_key not found in hotkey/rawinput.py")]
    for node in ast.walk(handler):
        if isinstance(node, ast.If) and "DOWN" in ast.unparse(node.test):
            closes: list[tuple[int, int]] = []
            posts: list[tuple[int, int]] = []
            for sub in ast.walk(ast.Module(body=node.body, type_ignores=[])):
                if not isinstance(sub, ast.Call):
                    continue
                name = call_name(sub)
                position = (sub.lineno, sub.col_offset)
                if name == "close" and "gate" in (dotted(sub.func) or "").lower():
                    closes.append(position)
                elif name in {"put", "put_nowait", "events_put", "_events_put"}:
                    posts.append(position)
            if not closes:
                return [Finding("LEAK003", src.display, node.lineno, "DOWN branch never calls gate.close()")]
            if posts and min(posts) < min(closes):
                return [
                    Finding("LEAK003", src.display, min(posts)[0], "events post happens before gate.close()")
                ]
            return []
    return [Finding("LEAK003", src.display, handler.lineno, "DOWN branch of the edge handler not found")]


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for src in sources(root):
        found.extend(_leak001(src))
        found.extend(_leak002(src))
        if src.rel == "hotkey/rawinput.py":
            found.extend(_leak003(src))
    return found
