"""The repo gate: `check` (default), `--fast` (no pytest), `--verify` (check + gpu, then hw tests).

Run as `uv run --frozen python scripts/check.py [--fast | --verify]` after `source scripts/env.sh`.
Exit code 0 only when every step passes. In --verify, failed hw tests are rerun ONCE (only those
tests); passing on that retry keeps the step green but prints a FLAKY note. The gpu step has no retry.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.checks import CHECKS  # noqa: E402
from scripts.checks.common import Finding, child_env  # noqa: E402

JUNIT = ROOT / ".cache" / "verify-junit.xml"  # hw run
GPU_JUNIT = ROOT / ".cache" / "verify-gpu-junit.xml"
HW_RETRY_JUNIT = ROOT / ".cache" / "verify-hw-retry-junit.xml"
HW_CACHE = ROOT / ".cache" / "verify-hw-cache"  # pytest cache so the retry knows what failed
HW_SKIP_HINT = "VB-Cable not installed"


@dataclass
class Step:
    name: str
    ok: bool
    seconds: float
    detail: str = ""


def _say(text: str = "") -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8", errors="replace"))
    sys.stdout.flush()


def _module(name: str, *args: str) -> list[str]:
    return [sys.executable, "-m", name, *args]


def _run(command: Sequence[str]) -> tuple[bool, str]:
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=child_env(ROOT),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = (done.stdout + done.stderr).strip()
    return done.returncode == 0, output


def _command_step(name: str, command: Sequence[str]) -> Step:
    start = time.monotonic()
    ok, output = _run(command)
    return Step(name, ok, time.monotonic() - start, "" if ok else output)


def _structural_step(name: str, run: Callable[[Path], list[Finding]]) -> Step:
    start = time.monotonic()
    try:
        findings = run(ROOT)
    except Exception as exc:
        return Step(name, False, time.monotonic() - start, f"check crashed: {type(exc).__name__}: {exc}")
    return Step(name, not findings, time.monotonic() - start, "\n".join(str(f) for f in findings))


def _pytest_step(name: str, args: Sequence[str]) -> Step:
    start = time.monotonic()
    done = subprocess.run(
        _module("pytest", *args),
        cwd=ROOT,
        env=child_env(ROOT),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-40:])
    return Step(name, done.returncode == 0, time.monotonic() - start, "" if done.returncode == 0 else tail)


def hw_skips(junit: Path) -> list[str]:
    """Skip messages of tests marked hw (their files live under tests/hw)."""
    skipped: list[str] = []
    for case in ET.parse(junit).getroot().iter("testcase"):
        skip = case.find("skipped")
        if skip is not None and skip.get("type") != "pytest.xfail":  # an xfail ran and recorded a value
            skipped.append(
                f"{case.get('classname')}::{case.get('name')}: {skip.get('message') or '(no reason)'}"
            )
    return [s for s in skipped if "tests.hw" in s or ".hw." in s or "hw" in s.split("::")[0].split(".")]


def failed_tests(junit: Path) -> list[str]:
    """Node-style ids of failed or errored testcases in a junit file (empty if unreadable)."""
    try:
        cases = ET.parse(junit).getroot().iter("testcase")
        return [
            f"{c.get('classname')}::{c.get('name')}"
            for c in cases
            if c.find("failure") is not None or c.find("error") is not None
        ]
    except (OSError, ET.ParseError):
        return []


def hw_verdict(first_rc: int, retry_rc: int | None) -> tuple[bool, bool]:
    """(ok, flaky) for the hw step; retry_rc is None when no retry ran. Only rc 0 passes a retry."""
    if first_rc in {0, 5}:
        return True, False
    return retry_rc == 0, retry_rc == 0


def _pytest_run(marker: str, junit: Path, *extra: str) -> tuple[int, str]:
    done = subprocess.run(
        _module("pytest", "-m", marker, "-rs", f"--junitxml={junit}", "-q", *extra),
        cwd=ROOT,
        env=child_env(ROOT),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return done.returncode, done.stdout[-2000:]


def _pytest_marker_step(name: str, marker: str, junit: Path, retry_junit: Path | None = None) -> Step:
    """One pytest process for one marker; rc 0 or 5 (nothing collected) is acceptable.

    With retry_junit, a failed first pass is followed by ONE loud rerun of only the failed tests.
    """
    junit.unlink(missing_ok=True)  # a stale file must never be read as this run's result
    start = time.monotonic()
    cache = ("-o", f"cache_dir={HW_CACHE}") if retry_junit else ()
    first_rc, first_tail = _pytest_run(marker, junit, *cache)
    retry_rc: int | None = None
    retry_tail = ""
    if retry_junit and first_rc not in {0, 5}:
        retry_junit.unlink(missing_ok=True)
        retry_rc, retry_tail = _pytest_run(
            marker, retry_junit, *cache, "--last-failed", "--last-failed-no-failures", "none"
        )
    ok, flaky = hw_verdict(first_rc, retry_rc)
    seconds = time.monotonic() - start
    if flaky:
        failed = ", ".join(failed_tests(junit)) or "(unknown)"
        return Step(
            name, True, seconds, f"FLAKY: passed on retry: {failed}\nfirst run failure tail:\n{first_tail}"
        )
    if retry_rc is not None:
        failed = ", ".join(failed_tests(junit)) or "(unknown)"
        detail = f"first run failed: {failed}\nretry also failed (rc {retry_rc}); retry tail:\n{retry_tail}"
        return Step(name, False, seconds, detail)
    return Step(name, ok, seconds, "" if ok else first_tail)


def _verify_steps() -> list[Step]:
    # Separate processes: timing-sensitive hw audio tests flake after torch/CUDA gpu tests in-process.
    JUNIT.parent.mkdir(parents=True, exist_ok=True)
    steps = [
        _pytest_marker_step("gpu tests", "gpu", GPU_JUNIT),
        _pytest_marker_step("hw tests", "hw", JUNIT, HW_RETRY_JUNIT),
    ]
    if not JUNIT.is_file():
        steps.append(Step("hw tests not skipped", False, 0.0, "no hw junit file was written; cannot verify"))
    elif skipped := hw_skips(JUNIT):
        listing = "\n".join(f"  skipped: {s}" for s in skipped)
        hint = (
            "\nverify requires VB-Cable on this PC: install it in slice 1 (owner present, UAC), then rerun."
            if any(HW_SKIP_HINT in s for s in skipped)
            else ""
        )
        steps.append(
            Step("hw tests not skipped", False, 0.0, f"{len(skipped)} hw test(s) skipped:\n{listing}{hint}")
        )
    else:
        steps.append(Step("hw tests not skipped", True, 0.0))
    steps.append(Step("stage smoke", True, 0.0, "skipped: stage smoke arrives in slice 5"))
    return steps


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fast", action="store_true", help="skip pytest")
    mode.add_argument(
        "--verify",
        action="store_true",
        help="check, then gpu tests, then hw tests (separate processes; hw must not skip; "
        "failed hw tests are retried once, a pass on retry is reported as FLAKY)",
    )
    args = parser.parse_args(argv)

    steps: list[Step] = [
        _command_step("ruff format", _module("ruff", "format", "--check")),
        _command_step("ruff check", _module("ruff", "check")),
        _command_step("mypy", _module("mypy")),
        _command_step("import contracts", _lint_imports()),
    ]
    for name, check in CHECKS.items():
        steps.append(_structural_step(f"check {name}", check))
    if not args.fast:
        steps.append(_pytest_step("pytest", ["-m", "not gpu and not hw and not installer", "-q"]))
    if args.verify:
        if all(s.ok for s in steps):
            steps.extend(_verify_steps())
        else:
            steps.append(Step("gpu tests", False, 0.0, "not run: check failed first"))
            steps.append(Step("hw tests", False, 0.0, "not run: check failed first"))

    width = max(len(s.name) for s in steps)
    _say()
    for step in steps:
        _say(f"{step.name.ljust(width)}  {'PASS' if step.ok else 'FAIL'}  {step.seconds:6.1f}s")
    _say()
    failed = [s for s in steps if not s.ok]
    for step in steps:
        if step.detail and (not step.ok or step.name == "stage smoke" or step.detail.startswith("FLAKY")):
            _say(f"--- {step.name}")
            _say(step.detail)
    _say(("FAILED: " + ", ".join(s.name for s in failed)) if failed else "ALL GREEN")
    return 1 if failed else 0


def _lint_imports() -> list[str]:
    code = (
        "from importlinter.cli import lint_imports_command as m; "
        "m(args=['--no-cache'], prog_name='lint-imports')"
    )
    return [sys.executable, "-c", code]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
