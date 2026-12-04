"""``--doctor``: a plain-text health report. Checks that need other adapters are injected by the app."""

from __future__ import annotations

import platform
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum

from trace_vc.diag import offline


class Status(Enum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str


Check = Callable[[], tuple[Status, str]]
NamedCheck = tuple[str, Check]


@dataclass(frozen=True)
class Report:
    results: tuple[CheckResult, ...]
    strict: bool

    @property
    def ok(self) -> bool:
        bad = {Status.FAIL, Status.WARN} if self.strict else {Status.FAIL}
        return not any(r.status in bad for r in self.results)

    def render(self) -> str:
        lines = [f"Trace Voice Cloner diagnostics ({'strict' if self.strict else 'normal'})"]
        lines += [f"[{r.status.value.upper():4}] {r.name}: {r.detail}" for r in self.results]
        lines.append("RESULT: " + ("OK" if self.ok else "PROBLEMS FOUND"))
        return "\n".join(lines)


def python_runtime_check() -> tuple[Status, str]:
    ok = sys.version_info[:2] == (3, 12)
    return (Status.OK if ok else Status.FAIL), f"{platform.python_version()} at {sys.base_prefix}"


def offline_guard_check() -> tuple[Status, str]:
    if offline.is_active():
        return Status.OK, "socket guard installed"
    return Status.FAIL, "socket guard NOT installed"


def env001_check(python_ok: Callable[[], bool]) -> tuple[Status, str]:
    if python_ok():
        return Status.OK, "Python is repo-local or installed"
    return Status.FAIL, "ENV001: Python lives outside the repo; source scripts/env.* and uv sync --frozen"


def audio_devices_check(names: Callable[[], Sequence[str]]) -> tuple[Status, str]:
    found = names()
    if not found:
        return Status.FAIL, "no real mic candidates found"
    return Status.OK, f"{len(found)} real mic candidate(s): " + "; ".join(found[:5])


def vb_cable_check(present: Callable[[], bool]) -> tuple[Status, str]:
    if present():
        return Status.OK, "VB-Cable present"
    return Status.WARN, "VB-Cable not installed — slice 1 step"


def run(strict: bool, checks: Sequence[NamedCheck] = ()) -> Report:
    """Built-in checks first, then the injected ones (paths writable, settings, GPU, audio, cable, ENV001)."""
    named: list[NamedCheck] = [("python", python_runtime_check), ("offline guard", offline_guard_check)]
    named += list(checks)
    results: list[CheckResult] = []
    for name, check in named:
        try:
            status, detail = check()
        except Exception as exc:  # a failing check is a finding, not a crash
            status, detail = Status.FAIL, f"{type(exc).__name__}: {str(exc)[:150]}"
        results.append(CheckResult(name, status, detail))
    return Report(tuple(results), strict)
