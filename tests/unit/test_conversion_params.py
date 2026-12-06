"""ConversionParams plumbing: worker -> engine, and the Seed-VC boundary (`resolve`, pitch/speed hand-off)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from trace_vc.core.settings import (
    NEUTRAL_TUNING,
    PITCH_RANGE,
    PRESET_STEPS,
    SIMILARITY_RANGE,
    SPEED_RANGE,
    STEPS_RANGE,
    VoiceTuning,
    effective_values,
)
from trace_vc.core.types import ConversionParams, Hz, Preset, Take, VoiceId
from trace_vc.infer.engines.seed_vc import engine as seed_engine
from trace_vc.infer.engines.seed_vc.loader import LoadedModels
from trace_vc.infer.engines.seed_vc.presets import PRESETS, SeedVcKnobs, resolve
from trace_vc.infer.worker import ConversionJob, InferenceWorker

VOICE = VoiceId("v_0123456789ab")


@pytest.mark.parametrize("preset", list(Preset))
def test_neutral_values_resolve_to_the_preset_defaults(preset: Preset) -> None:
    knobs = resolve(preset, None)
    assert knobs == SeedVcKnobs(PRESETS[preset].diffusion_steps, PRESETS[preset].cfg_rate, 0.0, 1.0)
    assert resolve(preset, ConversionParams(*effective_values(NEUTRAL_TUNING, preset))) == knobs


def test_resolve_passes_valid_values_through() -> None:
    knobs = resolve(Preset.LIGHT, ConversionParams(0.55, 25, -4.5, 1.2))
    assert knobs == SeedVcKnobs(25, 0.55, -4.5, 1.2)


def test_resolve_clamps_out_of_range_values() -> None:
    high = resolve(Preset.LIGHT, ConversionParams(9.0, 500, 99.0, 9.0))
    assert (high.cfg_rate, high.diffusion_steps, high.pitch_semitones, high.speed) == (
        SIMILARITY_RANGE[1],
        STEPS_RANGE[1],
        PITCH_RANGE[1],
        SPEED_RANGE[1],
    )
    low = resolve(Preset.QUALITY, ConversionParams(-1.0, 0, -99.0, 0.0))
    assert (low.cfg_rate, low.diffusion_steps, low.pitch_semitones, low.speed) == (
        SIMILARITY_RANGE[0],
        STEPS_RANGE[0],
        PITCH_RANGE[0],
        SPEED_RANGE[0],
    )
    for steps, expected in ((10**1000, STEPS_RANGE[1]), (-(10**1000), STEPS_RANGE[0])):
        assert resolve(Preset.LIGHT, ConversionParams(0.7, steps, 0.0, 1.0)).diffusion_steps == expected


def test_resolve_falls_back_for_non_finite_values() -> None:
    nan, inf = math.nan, math.inf
    knobs = resolve(Preset.QUALITY, ConversionParams(nan, 10, inf, -inf))
    assert knobs.cfg_rate == PRESETS[Preset.QUALITY].cfg_rate
    assert knobs.pitch_semitones == 0.0 and knobs.speed == 1.0


def test_worker_hands_the_params_to_the_engine() -> None:
    seen: list[Any] = []

    class Recorder:
        name = "rec"
        model_rate = Hz(22050)

        def load(self) -> None: ...
        def prepare_voice(self, voice_id: VoiceId, reference: object, rate: Hz) -> None: ...
        def unload(self) -> None: ...

        def convert(self, take: Any, rate: Hz, voice_id: VoiceId, preset: Preset, params: Any = None) -> Any:
            seen.append((preset, params))
            return np.full(1000, 0.1, dtype=np.float32)

    worker = InferenceWorker(lambda _name: Recorder(), lambda _event: None)
    worker._engine = Recorder()
    params = ConversionParams(0.5, 20, 3.0, 1.1)
    worker._do_convert(
        ConversionJob(
            Take(np.full(4800, 0.1, dtype=np.float32), Hz(48000)), VOICE, Preset.LIGHT, None, params
        )
    )
    worker._do_convert(
        ConversionJob(Take(np.full(4800, 0.1, dtype=np.float32), Hz(48000)), VOICE, Preset.LIGHT)
    )
    assert seen == [(Preset.LIGHT, params), (Preset.LIGHT, None)]


class _SpyEngine(seed_engine.SeedVcEngine):
    """The real engine's `convert` with the GPU part (`_run`) replaced: the boundary is what is under test."""

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp, warm_up=False)
        self._m = LoadedModels(None, None, None, lambda wave: wave, None, 22050, 256, None)
        self._voices[VOICE] = seed_engine._VoiceFeatures(None, None, None)
        self.calls: list[tuple[SeedVcKnobs, Any]] = []

    def _run(self, models: Any, voice: Any, wave: Any, knobs: SeedVcKnobs) -> Any:
        self.calls.append((knobs, wave.copy()))
        return np.ones(10, dtype=np.float32)


def _wave() -> Any:
    return np.sin(np.arange(22050) * 0.05).astype(np.float32) * 0.3


@pytest.mark.parametrize("preset", list(Preset))
def test_neutral_params_reach_run_exactly_like_no_params(
    tmp_path: Path, preset: Preset, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*_args: Any) -> Any:
        raise AssertionError("pitch shift must be skipped at pitch 0")

    monkeypatch.setattr(seed_engine, "shift_pitch", never)
    engine = _SpyEngine(tmp_path)
    wave = _wave()
    engine.convert(wave, Hz(22050), VOICE, preset)
    engine.convert(
        wave, Hz(22050), VOICE, preset, ConversionParams(*effective_values(NEUTRAL_TUNING, preset))
    )
    (old_knobs, old_wave), (new_knobs, new_wave) = engine.calls
    assert old_knobs == new_knobs == SeedVcKnobs(PRESET_STEPS[preset], PRESETS[preset].cfg_rate, 0.0, 1.0)
    assert np.array_equal(old_wave, new_wave) and np.array_equal(old_wave, wave)


def test_tuned_params_reach_run_and_pitch_is_applied_to_the_cloned_clip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shifted_calls: list[tuple[float, Any]] = []

    def fake_shift(wave: Any, rate: Hz, semitones: float) -> Any:
        shifted_calls.append((semitones, wave.copy()))
        return wave * np.float32(0.5)

    monkeypatch.setattr(seed_engine, "shift_pitch", fake_shift)
    engine = _SpyEngine(tmp_path)
    tuned = ConversionParams(*effective_values(VoiceTuning(0.4, 33, 5.0, 0.8), Preset.LIGHT))
    wave = _wave()
    out = engine.convert(wave, Hz(22050), VOICE, Preset.LIGHT, tuned)
    ((knobs, seen_wave),) = engine.calls
    assert knobs == SeedVcKnobs(33, 0.4, 5.0, 0.8)
    assert np.array_equal(seen_wave, wave)  # the take reaches the model unshifted
    ((semitones, shifted_input),) = shifted_calls
    assert semitones == 5.0 and np.array_equal(shifted_input, np.ones(10, dtype=np.float32))
    assert np.allclose(out, 0.5)


class _RecordingRun(_SpyEngine):
    """Keeps the array `_run` returned, so a test can look at it after `convert`."""

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        self.produced: Any = None

    def _run(self, models: Any, voice: Any, wave: Any, knobs: SeedVcKnobs) -> Any:
        self.produced = np.full(10, 0.7, dtype=np.float32)
        return self.produced


def test_unshifted_clip_is_zeroed_after_a_pitch_shift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seed_engine, "shift_pitch", lambda wave, rate, semitones: wave * np.float32(0.5))
    engine = _RecordingRun(tmp_path)
    out = engine.convert(_wave(), Hz(22050), VOICE, Preset.LIGHT, ConversionParams(0.7, 10, 4.0, 1.0))
    assert not np.shares_memory(out, engine.produced)
    assert np.array_equal(engine.produced, np.zeros(10, dtype=np.float32))
    assert np.allclose(out, 0.35)


def test_unshifted_clip_is_zeroed_when_the_pitch_shift_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any) -> Any:
        raise RuntimeError("shift failed")

    monkeypatch.setattr(seed_engine, "shift_pitch", boom)
    engine = _RecordingRun(tmp_path)
    with pytest.raises(RuntimeError, match="shift failed"):
        engine.convert(_wave(), Hz(22050), VOICE, Preset.LIGHT, ConversionParams(0.7, 10, 4.0, 1.0))
    assert np.array_equal(engine.produced, np.zeros(10, dtype=np.float32))


def test_a_shift_that_returns_the_same_buffer_is_not_wiped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seed_engine, "shift_pitch", lambda wave, rate, semitones: wave)
    engine = _RecordingRun(tmp_path)
    out = engine.convert(_wave(), Hz(22050), VOICE, Preset.LIGHT, ConversionParams(0.7, 10, 4.0, 1.0))
    assert np.allclose(out, 0.7)


def test_failed_conversion_does_not_shift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def never(*_args: Any) -> Any:
        raise AssertionError("nothing to shift when the conversion failed")

    monkeypatch.setattr(seed_engine, "shift_pitch", never)
    engine = _SpyEngine(tmp_path)

    def fail(*_args: Any) -> Any:
        raise RuntimeError("conversion failed")

    monkeypatch.setattr(engine, "_run", fail)
    with pytest.raises(RuntimeError, match="conversion failed"):
        engine.convert(_wave(), Hz(22050), VOICE, Preset.LIGHT, ConversionParams(0.7, 10, 6.0, 1.0))
