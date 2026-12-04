"""Generated cues."""

from __future__ import annotations

import numpy as np

from trace_vc.audio.cues import CUES
from trace_vc.core.types import CueKind


def test_cues_exist_short_soft_and_finite() -> None:
    assert set(CUES) == set(CueKind)
    for sound in CUES.values():
        assert sound.rate == 48000 and sound.samples.dtype == np.float32
        assert 0 < len(sound.samples) < 0.3 * 48000
        assert np.isfinite(sound.samples).all() and np.abs(sound.samples).max() <= 0.25
