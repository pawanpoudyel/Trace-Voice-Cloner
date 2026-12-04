"""Subprocess tests: clean exit (acceptance 11), has_cable, single instance."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from trace_vc.app import single_instance

ROOT = Path(__file__).resolve().parents[2]


def _run(*args: str, timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout, check=False
    )


def test_headless_smoke_exits_cleanly_without_forced_exit(tmp_path: Path) -> None:
    started = time.monotonic()
    result = _run(
        "trace_vc",
        "--headless-smoke",
        "2",
        "--fake-audio",
        "--engine",
        "identity",
        "--data-root",
        str(tmp_path),
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert time.monotonic() - started < 10 + 5  # process start-up included
    log = (tmp_path / ".devdata" / "logs" / "app.log").read_text(encoding="utf-8")
    assert "forced_exit" not in log
    assert '"event": "shutdown", "not_joined": []' in log
    assert "status: Ready" in result.stdout


def test_has_cable_exit_code_is_zero_or_one() -> None:
    """Read-only device listing (opens no stream); tests never build a real backend themselves."""
    assert _run("trace_vc.tools.has_cable", timeout=30).returncode in (0, 1)


def test_second_instance_is_refused() -> None:
    name = r"Local\TraceVoiceCloner.Instance.Test"
    first = single_instance.acquire(name)
    assert first is not None
    assert single_instance.acquire(name) is None
    first.release()
    again = single_instance.acquire(name)
    assert again is not None
    again.release()
