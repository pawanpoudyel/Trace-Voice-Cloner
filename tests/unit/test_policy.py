from __future__ import annotations

import dataclasses

import pytest

from trace_vc.core.policy import DEFAULT_POLICY


def test_product_numbers() -> None:
    p = DEFAULT_POLICY
    assert (p.max_take_s, p.warn_from_s, p.min_hold_s) == (30, 25, 0.3)
    assert (p.press_while_converting, p.press_while_playing) == ("ignore", "queue")
    assert (p.voice_min_speech_s, p.voice_max_s, p.voice_max_bytes) == (1, 120, 100_000_000)
    assert (p.voice_good_speech_s, p.voice_target_s) == (10, 15)
    assert p.accepted_exts == (".wav", ".mp3", ".flac", ".m4a", ".ogg")
    assert (p.stream_rate, p.block_frames, p.watchdog_ticks, p.tick_s) == (48000, 480, 2, 0.05)
    assert p.model_dtype == "float16"
    assert p.warn_from_s < p.max_take_s


def test_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_POLICY.max_take_s = 1  # type: ignore[misc]
