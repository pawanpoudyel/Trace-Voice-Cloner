"""Test and dev engines needing no GPU and no torch: ``fake`` (deterministic transform) and ``identity``."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import soxr

from trace_vc.core.types import ConversionParams, Hz, Mono, Preset, VoiceId
from trace_vc.infer.engines.base import register

FAKE_MODEL_RATE = Hz(22050)
PITCH_FACTOR = 1.05  # output is read 5 % faster: audibly different, duration -4.8 %
ATTENUATION = 0.8


class FakeOutOfMemory(RuntimeError):
    """Stands in for a CUDA out-of-memory error."""


class _CountingEngine:
    name = "?"
    model_rate: Hz

    def __init__(self) -> None:
        self.load_count = 0
        self.unload_count = 0
        self.loaded = False
        self.prepared: set[VoiceId] = set()

    def load(self) -> None:
        if not self.loaded:
            self.loaded = True
            self.load_count += 1

    def prepare_voice(self, voice_id: VoiceId, reference: Mono, rate: Hz) -> None:
        self.prepared.add(voice_id)

    def unload(self) -> None:
        if self.loaded:
            self.unload_count += 1
        self.loaded = False
        self.prepared.clear()


class FakeEngine(_CountingEngine):
    """Pitch-shifts by resampling and attenuates. Knobs: ``delay_s``, ``fail_with``, ``oom``."""

    name = "fake"

    def __init__(
        self,
        models_dir: Path | None = None,
        delay_s: float = 0.0,
        fail_with: str | None = None,
        oom: bool = False,
    ) -> None:
        super().__init__()
        self.model_rate = FAKE_MODEL_RATE
        self.delay_s = delay_s
        self.fail_with = fail_with
        self.oom = oom

    def convert(
        self, take: Mono, rate: Hz, voice_id: VoiceId, preset: Preset, params: ConversionParams | None = None
    ) -> Mono:
        if not self.loaded:
            raise RuntimeError("engine not loaded")
        if self.delay_s > 0:
            time.sleep(self.delay_s)
        if self.oom:
            raise FakeOutOfMemory("CUDA out of memory (fake)")
        if self.fail_with is not None:
            raise RuntimeError(self.fail_with)
        at_model = soxr.resample(take, int(rate), int(self.model_rate)) if rate != self.model_rate else take
        shifted = soxr.resample(at_model, int(self.model_rate), int(self.model_rate / PITCH_FACTOR))
        return np.asarray(shifted * np.float32(ATTENUATION), dtype=np.float32)


class IdentityEngine(_CountingEngine):
    """The converted clip is the take; ``model_rate`` follows the input rate (48 kHz until the first take)."""

    name = "identity"

    def __init__(self, models_dir: Path | None = None) -> None:
        super().__init__()
        self.model_rate = Hz(48000)

    def convert(
        self, take: Mono, rate: Hz, voice_id: VoiceId, preset: Preset, params: ConversionParams | None = None
    ) -> Mono:
        if not self.loaded:
            raise RuntimeError("engine not loaded")
        self.model_rate = rate
        return np.array(take, dtype=np.float32)


register("fake")(FakeEngine)
register("identity")(IdentityEngine)
