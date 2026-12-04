"""Policy: every tunable product number, in one frozen place."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Policy:
    max_take_s: float = 30.0
    warn_from_s: float = 25.0
    warn_base_interval_s: float = 0.5  # gap between warning ticks at rate 1.0
    warn_max_rate: float = 5.0  # rate reached at max_take_s
    min_hold_s: float = 0.3
    press_while_converting: Literal["ignore"] = "ignore"
    press_while_playing: Literal["queue"] = "queue"
    voice_min_speech_s: float = 5.0
    voice_max_s: float = 30.0
    voice_max_bytes: int = 100_000_000
    accepted_exts: tuple[str, ...] = (".wav", ".mp3", ".flac", ".m4a", ".ogg")
    stream_rate: int = 48000
    block_frames: int = 480
    watchdog_ticks: int = 2
    tick_s: float = 0.05
    model_dtype: Literal["float16", "float32"] = "float16"


DEFAULT_POLICY = Policy()
