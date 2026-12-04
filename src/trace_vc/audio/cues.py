"""Headphones-only cue tones (tick, busy, warn), generated with numpy at import. 48 kHz, short, soft."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from trace_vc.core.types import CueKind, CueSound, Hz

FloatArray = npt.NDArray[np.float32]

CUE_RATE = Hz(48000)


def _tone(freq: float, seconds: float, level: float) -> FloatArray:
    t = np.arange(int(seconds * CUE_RATE), dtype=np.float64) / CUE_RATE
    envelope = np.minimum(1.0, np.minimum(t, seconds - t) / 0.005)  # 5 ms fades
    wave: FloatArray = (level * envelope * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return wave


def _build() -> dict[CueKind, CueSound]:
    gap = np.zeros(int(0.04 * CUE_RATE), dtype=np.float32)
    busy = np.concatenate([_tone(330.0, 0.07, 0.18), gap, _tone(330.0, 0.07, 0.18)])
    return {
        CueKind.TICK: CueSound(_tone(1000.0, 0.03, 0.15), CUE_RATE),
        CueKind.BUSY: CueSound(busy, CUE_RATE),
        CueKind.WARN: CueSound(_tone(1500.0, 0.04, 0.2), CUE_RATE),
    }


CUES: dict[CueKind, CueSound] = _build()
