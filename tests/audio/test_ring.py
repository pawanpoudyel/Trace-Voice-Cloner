"""Ring: order, wrap-around, underrun zeros, drift trimming, drain."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from trace_vc.audio.rt.ring import Ring

FloatArray = npt.NDArray[np.float32]


def _ramp(start: int, n: int) -> FloatArray:
    return np.arange(start, start + n, dtype=np.float32)


def test_fifo_order_across_wrap() -> None:
    ring = Ring(capacity=1000, high_water=900, trim_to=500)
    out = np.zeros(300, dtype=np.float32)
    for k in range(10):
        ring.write(_ramp(k * 300, 300))
        assert ring.read_into(out) == 300
        assert np.array_equal(out, _ramp(k * 300, 300))


def test_underrun_gives_zeros_for_the_shortfall() -> None:
    ring = Ring()
    ring.write(_ramp(1, 100))
    out = np.full(480, 7.0, dtype=np.float32)
    assert ring.read_into(out) == 100
    assert np.array_equal(out[:100], _ramp(1, 100))
    assert not out[100:].any()
    assert ring.underruns == 1


def test_above_high_water_drops_oldest() -> None:
    ring = Ring(capacity=4096, high_water=1000, trim_to=400)
    ring.write(_ramp(0, 1500))
    out = np.zeros(100, dtype=np.float32)
    assert ring.read_into(out) == 100
    assert np.array_equal(out, _ramp(1100, 100))  # newest 400 kept, oldest dropped
    assert ring.trimmed == 1


def test_overflow_drops_newest_and_counts() -> None:
    ring = Ring(capacity=100, high_water=80, trim_to=40)
    assert ring.write(_ramp(0, 150)) == 100
    assert ring.overflows == 1


def test_drain_empties() -> None:
    ring = Ring()
    ring.write(_ramp(0, 300))
    ring.drain()
    assert ring.available == 0
