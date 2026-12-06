"""infer/pitch.py: duration kept, no clipping, the pitch really moves, shift 0 is a no-op."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from trace_vc.core.types import Hz
from trace_vc.infer.pitch import PEAK_LIMIT, shift_pitch

BASE_HZ = 220.0


def _tone(rate: int, seconds: float = 1.0, amp: float = 0.3) -> Any:
    t = np.arange(int(rate * seconds)) / rate
    return (amp * np.sin(2 * np.pi * BASE_HZ * t)).astype(np.float32)


def _peak_hz(wave: Any, rate: int) -> float:
    spectrum = np.abs(np.fft.rfft(wave * np.hanning(wave.size)))
    return float(np.argmax(spectrum) * rate / wave.size)


def test_zero_shift_returns_the_same_array() -> None:
    wave = _tone(22050)
    assert shift_pitch(wave, Hz(22050), 0.0) is wave


@pytest.mark.parametrize("rate", [16000, 22050])
@pytest.mark.parametrize("semitones", [-12.0, -6.0, 3.5, 6.0, 12.0])
def test_shift_keeps_duration_moves_pitch_and_stays_finite(rate: int, semitones: float) -> None:
    wave = _tone(rate)
    out = shift_pitch(wave, Hz(rate), semitones)
    assert out.shape == wave.shape and out.dtype == np.float32
    assert np.all(np.isfinite(out)) and float(np.max(np.abs(out))) > 0.05
    expected = BASE_HZ * 2.0 ** (semitones / 12.0)
    assert abs(_peak_hz(out, rate) - expected) <= 0.03 * expected + 2.0


@pytest.mark.parametrize("semitones", [-12.0, 7.0, 12.0])
def test_loud_input_is_limited_not_clipped(semitones: float) -> None:
    wave = _tone(22050, amp=0.999)
    out = shift_pitch(wave, Hz(22050), semitones)
    assert float(np.max(np.abs(out))) <= PEAK_LIMIT + 1e-6


def test_non_finite_shift_is_rejected() -> None:
    with pytest.raises(ValueError):
        shift_pitch(_tone(22050), Hz(22050), float("nan"))
