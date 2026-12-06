"""Decision logic of the single hw retry in scripts/check.py --verify."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.check import failed_tests, hw_verdict


@pytest.mark.parametrize(
    ("first_rc", "retry_rc", "expected"),
    [
        (0, None, (True, False)),
        (5, None, (True, False)),
        (1, 0, (True, True)),
        (1, 1, (False, False)),
        (1, 5, (False, False)),  # nothing re-collected: failures unaccounted for, never green
        (1, None, (False, False)),
    ],
)
def test_hw_verdict(first_rc: int, retry_rc: int | None, expected: tuple[bool, bool]) -> None:
    assert hw_verdict(first_rc, retry_rc) == expected


def test_failed_tests_lists_failures_and_errors(tmp_path: Path) -> None:
    junit = tmp_path / "j.xml"
    junit.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.hw.a" name="ok"/>'
        '<testcase classname="tests.hw.a" name="bad"><failure message="x"/></testcase>'
        '<testcase classname="tests.hw.b" name="err"><error message="y"/></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    assert failed_tests(junit) == ["tests.hw.a::bad", "tests.hw.b::err"]


def test_failed_tests_missing_file(tmp_path: Path) -> None:
    assert failed_tests(tmp_path / "none.xml") == []
