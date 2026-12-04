from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from trace_vc.diag import log


@pytest.fixture
def configured(tmp_path: Path) -> Iterator[Path]:
    log.configure(tmp_path, strict=True)
    yield tmp_path
    log.shutdown()


def test_event_written_as_json_line(configured: Path) -> None:
    log.event("take_done", seconds=1.5, ok=True, tags=["a", "b"], scalar=np.float32(2.0))
    record = json.loads((configured / "app.log").read_text().splitlines()[0])
    assert record["event"] == "take_done" and record["seconds"] == 1.5 and record["scalar"] == 2.0
    assert (configured / "fault.log").exists()


@pytest.mark.parametrize(
    "bad",
    [np.zeros(4, np.float32), b"\x00\x01", bytearray(3), "x" * 201, [0.0] * 50, {"a": np.zeros(2)}],
)
def test_strict_rejects_audio_like_fields(configured: Path, bad: object) -> None:
    with pytest.raises(log.LogRejected):
        log.event("bad", payload=bad)
    assert not (configured / "app.log").read_text()


def test_prod_mode_drops_instead_of_raising(tmp_path: Path) -> None:
    log.configure(tmp_path, strict=False)
    try:
        log.event("bad", payload=np.zeros(3))
        log.event("good", n=1)
    finally:
        log.shutdown()
    lines = (tmp_path / "app.log").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["event"] == "good"


def test_event_before_configure_is_silent() -> None:
    log.shutdown()
    log.event("early", n=1)
    with pytest.raises(log.LogRejected):
        log.event("early", payload=b"x")
