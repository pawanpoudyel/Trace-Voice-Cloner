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
    voice_min_speech_s: float = (
        1.0  # below this there is nothing to clone (refused); less than good_speech warns
    )
    voice_good_speech_s: float = 10.0
    voice_target_s: float = 15.0  # a longer clip is cut to its most speech-dense stretch of this length
    voice_max_s: float = 120.0  # decoded and searched for that stretch
    voice_max_bytes: int = 100_000_000
    accepted_exts: tuple[str, ...] = (".wav", ".mp3", ".flac", ".m4a", ".ogg")
    voice_name_max_chars: int = 40
    voice_rate: int = 24000  # reference clips are stored mono PCM16 at this rate
    decode_timeout_s: float = 20.0  # the decode child is killed after this
    # Energy VAD ("speech" = loud frames), see storage.decode.speech_seconds. A frame is speech when its
    # RMS is above BOTH the absolute floor and (the 95th-percentile frame RMS minus vad_relative_db).
    vad_frame_s: float = 0.02
    vad_floor_dbfs: float = -45.0
    vad_relative_db: float = 30.0
    stream_rate: int = 48000
    block_frames: int = 480
    watchdog_ticks: int = 2
    tick_s: float = 0.05
    model_dtype: Literal["float16", "float32"] = "float16"


DEFAULT_POLICY = Policy()
