"""D39: no test outside tests/hw builds a real audio backend or launches the app without --fake-audio."""

from __future__ import annotations

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
SELF = Path(__file__).name


def _offenders() -> list[str]:
    bad: list[str] = []
    for path in TESTS.rglob("*.py"):
        rel = path.relative_to(TESTS)
        if rel.parts[0] == "hw" or path.name == SELF:
            continue
        text = path.read_text(encoding="utf-8")
        if "SoundDeviceBackend(" in text or re.search(
            r"^\s*import sounddevice|^\s*from sounddevice", text, re.M
        ):
            bad.append(f"{rel}: real audio backend")
        if "--headless-smoke" in text and "--fake-audio" not in text:
            bad.append(f"{rel}: --headless-smoke without --fake-audio")
    return bad


def test_only_hw_tests_touch_real_devices() -> None:
    assert _offenders() == []
