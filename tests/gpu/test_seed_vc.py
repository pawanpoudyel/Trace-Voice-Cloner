"""Real Seed-VC on the owner's GPU (`-m gpu`): preset budgets, VRAM, end to end, offline, forced OOM, unload.

Audio comes from the optional local files (`.scratch/spikes/clips`, `.scratch/Recording.m4a`); every test
skips when its audio or the model files are missing. Nothing is written to disk.
"""

from __future__ import annotations

import gc
import importlib
import statistics
import sys
import threading
import time
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from gpu_audio import RECORDING, decode_mono, require, spike_clip

import trace_vc.infer  # noqa: F401  (registers the engines)
from trace_vc.core.session import ConversionDone, ConversionFailed, EngineFailed, EngineReady, Event
from trace_vc.core.settings import VoiceTuning, effective_values, with_tuning
from trace_vc.core.types import ConversionParams, Hz, Preset, Take, VoiceId
from trace_vc.diag import offline
from trace_vc.infer.engines import base
from trace_vc.infer.engines.seed_vc import loader
from trace_vc.infer.engines.seed_vc.engine import SeedVcEngine
from trace_vc.infer.worker import ConversionJob, InferenceWorker
from trace_vc.storage import paths

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system"))
from rig import BLOCKS_PER_SECOND, make_rig

from trace_vc.core.roles import DeviceRole
from trace_vc.ui.bridge import AddVoice, SetPreset

pytestmark = pytest.mark.gpu

VOICE = VoiceId("v_0123456789ab")
SYNTHETIC_VOICE = VoiceId("v_abcdefabcdef")
STREAM_RATE = 48000
TAKE_SECONDS = 10
GIB = 2**30
BUDGET_S = {Preset.LIGHT: 1.5, Preset.QUALITY: 3.0}  # release -> first clip sample (design section 4)
VRAM_BUDGET_GIB = 2.0
LOAD_TIMEOUT_S = 90.0


@pytest.fixture(scope="module")
def models_dir() -> Path:
    folder = paths.models_dir()
    problems = loader.model_problems(folder)
    if problems:
        pytest.skip(f"{loader.MISSING_TEXT} ({problems[0]})")
    return folder


@pytest.fixture(scope="module")
def take_48k() -> Any:
    return spike_clip("source_10s", STREAM_RATE)[: TAKE_SECONDS * STREAM_RATE]


@pytest.fixture(scope="module")
def reference() -> Any:
    return spike_clip("target_ref", 22050)


class Harness:
    """A real InferenceWorker thread with the real engine; results arrive on a queue-like list."""

    def __init__(self, models: Path, **knobs: Any) -> None:
        self.events: list[Event] = []
        self._cond = threading.Condition()
        self.engines: list[Any] = []
        self.load_seconds = 0.0

        def factory(name: str) -> Any:
            engine = base.create(name, models, **knobs)
            self.engines.append(engine)
            return engine

        self.worker = InferenceWorker(factory, self._on_result)
        self._thread = threading.Thread(target=self.worker.run, name="gpu-test-worker")
        self._thread.start()

    def _on_result(self, event: Event) -> None:
        with self._cond:
            self.events.append(event)
            self._cond.notify_all()

    def wait(self, kind: Any, timeout_s: float) -> Event:
        deadline = time.monotonic() + timeout_s
        with self._cond:
            while True:
                for index, event in enumerate(self.events):
                    if isinstance(event, kind | EngineFailed):
                        del self.events[index]
                        if isinstance(event, EngineFailed):
                            raise AssertionError(f"engine failed: {event.reason}")
                        found: Event = event
                        return found
                left = deadline - time.monotonic()
                if left <= 0:
                    raise AssertionError(f"timed out waiting for {kind.__name__}")
                self._cond.wait(left)

    def load(self) -> float:
        started = time.perf_counter()
        self.worker.load("seed_vc")
        self.wait(EngineReady, LOAD_TIMEOUT_S)
        self.load_seconds = time.perf_counter() - started
        return self.load_seconds

    def convert(
        self,
        take: Any,
        preset: Preset,
        reference: Any = None,
        params: ConversionParams | None = None,
        voice_id: VoiceId = VOICE,
    ) -> tuple[Event, float]:
        job = ConversionJob(
            Take(np.array(take, dtype=np.float32), Hz(STREAM_RATE)),
            voice_id,
            preset,
            None if reference is None else (reference, Hz(22050)),
            params,
        )
        started = time.perf_counter()
        assert self.worker.submit(job)
        event = self.wait(ConversionDone | ConversionFailed, 60.0)
        return event, time.perf_counter() - started

    def close(self) -> None:
        self.worker.shutdown()
        self._thread.join(30)


@pytest.fixture(scope="module")
def harness(models_dir: Path) -> Iterator[Harness]:
    import torch

    if not torch.cuda.is_available():
        pytest.skip("CUDA is not available")
    h = Harness(models_dir, seed=0)
    h.load()
    yield h
    h.close()


# ---- budgets and VRAM


def test_loaded_model_weights_use_fp16(models_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import torch

    if not torch.cuda.is_available():
        pytest.skip("CUDA is not available")
    loader._add_third_party()
    whisper_module = importlib.import_module("whisper_enc.modeling_whisper")
    create_encoder = whisper_module.WhisperEncoder
    encoders: list[Any] = []

    def remember_encoder(config: Any) -> Any:
        encoder = create_encoder(config)
        encoders.append(encoder)
        return encoder

    monkeypatch.setattr(whisper_module, "WhisperEncoder", remember_encoder)
    engine = SeedVcEngine(models_dir, warm_up=False)
    try:
        engine.load()
        models = engine._need_models()
        assert len(encoders) == 1
        for model in (models.model.cfm.estimator, models.vocoder, encoders[0]):
            assert {parameter.dtype for parameter in model.parameters()} == {torch.float16}
    finally:
        engine.unload()


@pytest.mark.parametrize("preset", [Preset.LIGHT, Preset.QUALITY])
def test_preset_budget_and_vram(harness: Harness, take_48k: Any, reference: Any, preset: Preset) -> None:
    import torch

    event, _ = harness.convert(take_48k, preset, reference)  # first job also prepares the voice
    assert isinstance(event, ConversionDone), event
    torch.cuda.reset_peak_memory_stats()
    times = []
    for _ in range(3):
        event, seconds = harness.convert(take_48k, preset)
        assert isinstance(event, ConversionDone), event
        times.append(seconds)
    clip = event.clip
    assert clip.rate == STREAM_RATE and clip.samples.size > 0.9 * take_48k.size
    median = statistics.median(times)
    peak_alloc = torch.cuda.max_memory_allocated() / GIB
    peak_reserved = torch.cuda.max_memory_reserved() / GIB
    print(
        f"\n{preset.name}: median {median:.2f}s of {[round(t, 2) for t in times]} "
        f"(budget {BUDGET_S[preset]}s); load {harness.load_seconds:.1f}s; "
        f"VRAM peak allocated {peak_alloc:.2f} GiB, reserved {peak_reserved:.2f} GiB"
    )
    assert median <= BUDGET_S[preset]
    assert peak_reserved <= VRAM_BUDGET_GIB


@pytest.mark.parametrize("semitones", [-6.0, 6.0])
@pytest.mark.parametrize("preset", [Preset.LIGHT, Preset.QUALITY])
def test_pitch_shifted_conversion_meets_the_budget(
    harness: Harness, take_48k: Any, reference: Any, preset: Preset, semitones: float
) -> None:
    params = ConversionParams(*effective_values(VoiceTuning(pitch_semitones=semitones), preset))
    event, _ = harness.convert(take_48k, preset, reference, params)  # first job also prepares the voice
    assert isinstance(event, ConversionDone), event
    times = []
    for _ in range(3):
        event, seconds = harness.convert(take_48k, preset, None, params)
        assert isinstance(event, ConversionDone), event
        times.append(seconds)
    median = statistics.median(times)
    print(
        f"\n{preset.name} pitch {semitones:+.0f} st: median {median:.2f}s of {[round(t, 2) for t in times]} "
        f"(budget {BUDGET_S[preset]}s)"
    )
    assert np.all(np.isfinite(event.clip.samples)) and float(np.max(np.abs(event.clip.samples))) <= 1.0
    assert median <= BUDGET_S[preset]


def test_owner_recording_converts_to_a_non_silent_clip(harness: Harness, reference: Any) -> None:
    take = decode_mono(require(RECORDING), STREAM_RATE)
    event, _ = harness.convert(take, Preset.LIGHT, reference)
    assert isinstance(event, ConversionDone), event
    assert np.all(np.isfinite(event.clip.samples)) and float(np.max(np.abs(event.clip.samples))) > 0.01
    assert (
        abs(event.clip.samples.size / STREAM_RATE - take.size / STREAM_RATE) <= 0.1 * take.size / STREAM_RATE
    )


# ---- regression against a saved output (arrays from `.scratch/build/bench.py`)


@pytest.mark.parametrize("preset", [Preset.LIGHT, Preset.QUALITY])
def test_engine_output_matches_the_saved_reference(models_dir: Path, reference: Any, preset: Preset) -> None:
    """Seed 0, spike clips: output correlates >= 0.999 with the saved array (skips when it is missing).

    `.cache/ref/engine_<PRESET>.npy` came from `.scratch/build/bench.py` with the vendored Whisper encoder and
    fp16 weights; the vendored encoder was proved bit-identical to transformers before that was removed."""
    saved = Path(__file__).resolve().parents[2] / ".cache" / "ref" / f"engine_{preset.name}.npy"
    if not saved.is_file():
        pytest.skip("no saved reference output (.cache/ref)")
    source = spike_clip("source_10s", 22050)
    engine: Any = base.create("seed_vc", models_dir, seed=0)
    engine.load()
    try:
        engine.prepare_voice(VOICE, reference, Hz(22050))
        out = engine.convert(source, Hz(22050), VOICE, preset)
        neutral = engine.convert(source, Hz(22050), VOICE, preset, _params(preset))
    finally:
        engine.unload()
    expected = np.load(saved)
    assert out.shape == expected.shape
    correlation = float(np.corrcoef(out, expected)[0, 1])
    print(f"\n{preset.name}: correlation with the saved output {correlation:.6f}")
    assert correlation >= 0.999
    assert neutral.shape == expected.shape
    neutral_correlation = float(np.corrcoef(neutral, expected)[0, 1])
    print(f"{preset.name}: neutral correlation with the saved output {neutral_correlation:.6f}")
    assert neutral_correlation >= 0.999


# ---- forced OOM, then a successful take


def test_forced_oom_is_a_gpu_error_and_the_reload_recovers(
    models_dir: Path, take_48k: Any, reference: Any
) -> None:
    import torch

    harness = Harness(models_dir)
    try:
        harness.load()
        victim = harness.engines[0]

        def exhaust(*args: Any, **kwargs: Any) -> Any:
            total = torch.cuda.get_device_properties(0).total_memory
            return torch.empty(total * 2, dtype=torch.uint8, device="cuda")  # a real CUDA OOM

        victim._run = exhaust
        failed, _ = harness.convert(take_48k, Preset.LIGHT, reference)
        assert isinstance(failed, ConversionFailed)
        assert failed.gpu_error, failed.reason
        harness.load()  # what the controller does once after a gpu_error
        assert len(harness.engines) == 2
        event, seconds = harness.convert(take_48k, Preset.LIGHT, reference)
        assert isinstance(event, ConversionDone), event
        assert seconds <= BUDGET_S[Preset.LIGHT] + 1.0  # the first take after a reload prepares the voice
    finally:
        harness.close()


# ---- offline, unload, owner clip


def test_offline_convert_under_the_guard(models_dir: Path, take_48k: Any, reference: Any) -> None:
    import soxr

    offline.install_guard()
    try:
        engine: Any = base.create("seed_vc", models_dir, seed=0)
        engine.load()
        engine.prepare_voice(VOICE, reference, Hz(22050))
        wave = np.asarray(soxr.resample(take_48k[: 3 * STREAM_RATE], STREAM_RATE, 22050), dtype=np.float32)
        out = engine.convert(wave, Hz(22050), VOICE, Preset.LIGHT)
        assert out.size > 0 and bool(np.all(np.isfinite(out)))
        with pytest.raises(offline.OfflineViolation):
            import socket

            socket.create_connection(("example.com", 80))  # the guard is really active
        engine.unload()
    finally:
        offline.uninstall_guard()


def test_vram_is_freed_after_unload(models_dir: Path, reference: Any) -> None:
    import torch

    gc.collect()
    torch.cuda.empty_cache()
    before = torch.cuda.memory_allocated()
    reserved_before = torch.cuda.memory_reserved()
    engine: Any = base.create("seed_vc", models_dir)
    engine.load()
    engine.prepare_voice(VOICE, reference, Hz(22050))
    assert torch.cuda.memory_allocated() - before > 0.5 * GIB  # the models really are on the GPU
    engine.unload()
    gc.collect()
    torch.cuda.empty_cache()
    assert torch.cuda.memory_allocated() - before < 0.05 * GIB
    assert torch.cuda.memory_reserved() - reserved_before < 0.1 * GIB


# ---- end to end on the fake backend: KeyUp -> first non-silent virtual-mic sample


@pytest.mark.parametrize("preset", [Preset.LIGHT, Preset.QUALITY])
def test_key_up_to_first_virtual_mic_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, models_dir: Path, take_48k: Any, preset: Preset
) -> None:
    import torch

    monkeypatch.setattr(paths, "models_dir", lambda root=None: models_dir)
    target_ref = require(
        Path(__file__).resolve().parents[2] / ".scratch" / "spikes" / "clips" / "target_ref.wav"
    )
    audio = take_48k

    def source(block: int, frames: int) -> Any:
        chunk = audio[block * frames : (block + 1) * frames]
        return np.pad(chunk, (0, frames - chunk.size)) if chunk.size < frames else chunk

    rig = make_rig(tmp_path, engine="seed_vc", source=source, wait_ready=False)
    try:
        rig.settle(lambda: rig.ui.status == "Ready", timeout_s=LOAD_TIMEOUT_S)
        rig.command(AddVoice("Target", target_ref))
        rig.settle(lambda: not rig.app.controller.adding_voice)
        assert rig.ui.errors == [], rig.ui.errors
        rig.command(SetPreset(preset))
        rig.wait_status("Ready")
        for round_index in range(2):  # first use of the target voice, then reuse of its cached features
            rig.backend.blocks_done = 0
            rig.press()
            rig.blocks(TAKE_SECONDS * BLOCKS_PER_SECOND)
            seen = len(rig.backend.received[DeviceRole.VIRTUAL_MIC])
            torch.cuda.synchronize()
            started = time.perf_counter()
            rig.release()
            done_blocks = 0
            while True:
                elapsed = time.perf_counter() - started
                assert elapsed < 60.0, f"no clip; status {rig.ui.status!r}"
                want = int(elapsed * BLOCKS_PER_SECOND)
                if want > done_blocks:
                    rig.blocks(want - done_blocks, pump_every=1)
                    done_blocks = want
                else:
                    rig.app.pump()
                    time.sleep(0.004)
                fresh = rig.backend.received[DeviceRole.VIRTUAL_MIC][seen:]
                if any(float(np.max(np.abs(block))) > 1e-4 for block in fresh):
                    break
                seen += len(fresh)
            latency = time.perf_counter() - started
            print(f"\n{preset.name} round {round_index}: KeyUp -> first virtual-mic sample {latency:.2f}s")
            rig.play_out(max_s=60.0)
            if preset is Preset.LIGHT or round_index == 1:
                assert latency <= BUDGET_S[preset], f"{latency:.2f}s over {BUDGET_S[preset]}s"
    finally:
        not_joined = rig.shutdown()
    assert not_joined == []


# ---- per-voice tuning: similarity, steps, pitch, speed (synthetic audio, so no owner files are needed)


def _synthetic_voice(rate: int, seconds: float, f0: float = 140.0) -> Any:
    """Harmonic 'syllables' with vibrato: voiced-like, deterministic, never silent."""
    t = np.arange(int(rate * seconds)) / rate
    phase = 2 * np.pi * np.cumsum(f0 * (1 + 0.03 * np.sin(2 * np.pi * 5 * t))) / rate
    wave = sum(np.sin(k * phase) / k for k in range(1, 12))
    envelope = 0.55 + 0.45 * np.sin(2 * np.pi * 2.5 * t) ** 2
    return np.asarray(0.25 * wave * envelope / 2.0, dtype=np.float32)


@pytest.fixture(scope="module")
def synthetic_source() -> Any:
    return _synthetic_voice(STREAM_RATE, TAKE_SECONDS)


@pytest.fixture(scope="module")
def synthetic_reference() -> Any:
    return _synthetic_voice(22050, 6.0, f0=210.0)


def _params(preset: Preset, **overrides: Any) -> ConversionParams:
    return ConversionParams(*effective_values(VoiceTuning(**overrides), preset))


def test_neutral_params_give_the_same_output_as_no_params(
    harness: Harness, synthetic_source: Any, synthetic_reference: Any
) -> None:
    for preset in Preset:
        old_path, _ = harness.convert(synthetic_source, preset, synthetic_reference, voice_id=SYNTHETIC_VOICE)
        neutral, _ = harness.convert(
            synthetic_source, preset, params=_params(preset), voice_id=SYNTHETIC_VOICE
        )
        assert isinstance(old_path, ConversionDone), old_path
        assert isinstance(neutral, ConversionDone), neutral
        assert np.array_equal(old_path.clip.samples, neutral.clip.samples), preset


TUNINGS = {
    "defaults": ({}, 1.0),
    "steps40_similarity1": ({"steps": 40, "similarity": 1.0}, 1.0),
    "speed0.7": ({"speed": 0.7}, 0.7),
    "speed1.3": ({"speed": 1.3}, 1.3),
}


@pytest.mark.parametrize("name", list(TUNINGS))
def test_tuned_conversion_is_audible_finite_and_scaled_by_speed(
    harness: Harness, synthetic_source: Any, synthetic_reference: Any, name: str
) -> None:
    overrides, speed = TUNINGS[name]
    params = _params(Preset.LIGHT, **overrides)
    event, _ = harness.convert(
        synthetic_source, Preset.LIGHT, synthetic_reference, params, SYNTHETIC_VOICE
    )  # prepares the voice
    assert isinstance(event, ConversionDone), event
    baseline, _ = harness.convert(
        synthetic_source, Preset.LIGHT, None, _params(Preset.LIGHT), SYNTHETIC_VOICE
    )
    assert isinstance(baseline, ConversionDone), baseline
    event, seconds = harness.convert(synthetic_source, Preset.LIGHT, None, params, SYNTHETIC_VOICE)
    assert isinstance(event, ConversionDone), event
    samples = event.clip.samples
    assert event.clip.rate == STREAM_RATE
    assert np.all(np.isfinite(samples)) and float(np.max(np.abs(samples))) > 0.01
    assert float(np.sqrt(np.mean(samples**2))) > 0.002
    expected = baseline.clip.samples.size / speed
    print(
        f"\n{name}: {seconds:.2f}s, output {samples.size / STREAM_RATE:.2f}s "
        f"(expected {expected / STREAM_RATE:.2f}s)"
    )
    assert abs(samples.size - expected) <= 0.05 * expected


def _fundamental(samples: Any, rate: int) -> float:
    samples = samples[rate : 3 * rate].astype(np.float64)
    samples -= samples.mean()
    spectrum = np.fft.rfft(samples, n=2 * samples.size)
    correlation = np.fft.irfft(np.abs(spectrum) ** 2)
    lo, hi = rate // 400, rate // 70
    lag = lo + int(np.argmax(correlation[lo:hi]))
    return rate / lag


@pytest.mark.parametrize("semitones", [-12.0, -6.0, -3.0, 3.0, 6.0, 12.0])
def test_pitch_shift_changes_cloned_clip_f0(
    harness: Harness, synthetic_source: Any, synthetic_reference: Any, semitones: float
) -> None:
    neutral, _ = harness.convert(
        synthetic_source, Preset.LIGHT, synthetic_reference, _params(Preset.LIGHT), SYNTHETIC_VOICE
    )
    shifted, _ = harness.convert(
        synthetic_source,
        Preset.LIGHT,
        None,
        _params(Preset.LIGHT, pitch_semitones=semitones),
        SYNTHETIC_VOICE,
    )
    assert isinstance(neutral, ConversionDone), neutral
    assert isinstance(shifted, ConversionDone), shifted
    base_f0 = _fundamental(neutral.clip.samples, STREAM_RATE)
    shifted_f0 = _fundamental(shifted.clip.samples, STREAM_RATE)
    measured = 12 * np.log2(shifted_f0 / base_f0)
    print(f"\nrequested {semitones:+.1f} st; measured {measured:+.2f} st")
    assert measured * semitones >= semitones**2 / 2


def test_key_up_to_first_sample_with_40_steps_and_similarity_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, models_dir: Path, synthetic_source: Any
) -> None:
    """The (b) tuning end to end on the fake backend: KeyUp -> first non-silent virtual-mic sample."""
    import torch

    monkeypatch.setattr(paths, "models_dir", lambda root=None: models_dir)
    reference_wav = tmp_path / "reference.wav"
    pcm = (np.clip(_synthetic_voice(22050, 6.0, f0=210.0), -1, 1) * 32767).astype("<i2")
    with wave.open(str(reference_wav), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(22050)
        writer.writeframes(pcm.tobytes())
    audio = synthetic_source

    def source(block: int, frames: int) -> Any:
        chunk = audio[block * frames : (block + 1) * frames]
        return np.pad(chunk, (0, frames - chunk.size)) if chunk.size < frames else chunk

    rig = make_rig(tmp_path, engine="seed_vc", source=source, wait_ready=False)
    try:
        rig.settle(lambda: rig.ui.status == "Ready", timeout_s=LOAD_TIMEOUT_S)
        rig.command(AddVoice("Target", reference_wav))
        rig.settle(
            lambda: bool(rig.app.controller.voices.list_voices()) or bool(rig.ui.errors), timeout_s=30.0
        )
        rig.settle(lambda: not rig.app.controller.adding_voice)
        assert rig.ui.errors == [], rig.ui.errors
        voice_id = rig.app.controller.settings.voice_id
        assert voice_id is not None
        controller = rig.app.controller
        controller.session.update_settings(
            with_tuning(controller.settings, voice_id, VoiceTuning(similarity=1.0, steps=40))
        )
        jobs: list[ConversionJob] = []
        submit = rig.app.worker.submit

        def remember_job(job: ConversionJob) -> bool:
            jobs.append(job)
            return submit(job)

        monkeypatch.setattr(rig.app.worker, "submit", remember_job)
        latencies = []
        for round_index in range(2):  # first use of the voice, then its cached features
            rig.backend.blocks_done = 0
            rig.press()
            rig.blocks(TAKE_SECONDS * BLOCKS_PER_SECOND)
            seen = len(rig.backend.received[DeviceRole.VIRTUAL_MIC])
            torch.cuda.synchronize()
            started = time.perf_counter()
            rig.release()
            done_blocks = 0
            while True:
                elapsed = time.perf_counter() - started
                assert elapsed < 60.0, f"no clip; status {rig.ui.status!r}"
                want = int(elapsed * BLOCKS_PER_SECOND)
                if want > done_blocks:
                    rig.blocks(want - done_blocks, pump_every=1)
                    done_blocks = want
                else:
                    rig.app.pump()
                    time.sleep(0.004)
                fresh = rig.backend.received[DeviceRole.VIRTUAL_MIC][seen:]
                if any(float(np.max(np.abs(block))) > 1e-4 for block in fresh):
                    break
                seen += len(fresh)
            latencies.append(time.perf_counter() - started)
            print(
                f"\nsteps=40 similarity=1.0 round {round_index}: KeyUp -> first sample {latencies[-1]:.2f}s"
            )
            rig.play_out(max_s=60.0)
        assert [job.params for job in jobs] == [ConversionParams(1.0, 40, 0.0, 1.0)] * 2
    finally:
        not_joined = rig.shutdown()
    assert not_joined == []
