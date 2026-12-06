from __future__ import annotations

import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

import trace_vc.infer  # noqa: F401
from trace_vc.core.session import ConversionDone, ConversionFailed, EngineFailed, EngineReady, Event
from trace_vc.core.types import Hz, Mono, Preset, Take, VoiceId
from trace_vc.infer.engines import base
from trace_vc.infer.worker import ConversionJob, InferenceWorker, match_loudness

VOICE = VoiceId("v_0123456789ab")


def _job(seconds: float = 1.0, rate: int = 48000, amp: float = 0.2) -> ConversionJob:
    t = np.arange(int(rate * seconds)) / rate
    samples = (amp * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    return ConversionJob(Take(samples, Hz(rate)), VOICE, Preset.LIGHT)


@contextmanager
def running(
    factory: Callable[[str], object],
) -> Iterator[tuple[InferenceWorker, list[Event], threading.Semaphore]]:
    events: list[Event] = []
    got = threading.Semaphore(0)

    def on_result(event: Event) -> None:
        events.append(event)
        got.release()

    worker = InferenceWorker(factory, on_result)  # type: ignore[arg-type]
    thread = threading.Thread(target=worker.run)
    thread.start()
    try:
        yield worker, events, got
    finally:
        worker.shutdown()
        thread.join(5)
        assert not thread.is_alive()


def _factory(tmp_path: Path, **knobs: object) -> Callable[[str], object]:
    return lambda name: base.create(name, tmp_path, **knobs)


def test_identity_round_trip(tmp_path: Path) -> None:
    with running(_factory(tmp_path)) as (worker, events, got):
        worker.load("identity")
        assert got.acquire(timeout=5)
        job = _job()
        expected = job.take.samples.copy()
        assert worker.submit(job)
        assert got.acquire(timeout=5)
    assert isinstance(events[0], EngineReady)
    done = events[1]
    assert isinstance(done, ConversionDone) and done.clip.rate == 48000
    assert np.allclose(done.clip.samples, expected, atol=1e-4)
    assert not job.take.samples.any()  # take zero-filled (I3)


def test_fake_converts_to_48k(tmp_path: Path) -> None:
    with running(_factory(tmp_path)) as (worker, events, got):
        worker.load("fake")
        assert got.acquire(timeout=5)
        assert worker.submit(_job(2.0))
        assert got.acquire(timeout=5)
    done = events[1]
    assert isinstance(done, ConversionDone) and done.clip.rate == 48000
    assert abs(done.clip.samples.size / 48000 - 2.0) < 0.2


def test_queue_of_one(tmp_path: Path) -> None:
    gate = threading.Event()

    class Slow:
        name = "slow"
        model_rate = Hz(48000)

        def load(self) -> None: ...
        def prepare_voice(self, voice_id: VoiceId, reference: object, rate: Hz) -> None: ...
        def unload(self) -> None: ...

        def convert(
            self, take: object, rate: Hz, voice_id: VoiceId, preset: Preset, params: object = None
        ) -> object:
            assert gate.wait(5)
            return take

    with running(lambda _name: Slow()) as (worker, _events, got):
        worker.load("slow")
        assert got.acquire(timeout=5)
        assert worker.submit(_job())
        # the worker may or may not have popped the first job yet; the second slot is free either way
        results = [worker.submit(_job()) for _ in range(3)]
        assert results.count(True) <= 1 and not all(results)
        gate.set()
        assert got.acquire(timeout=5)


def test_failure_reports_conversion_failed(tmp_path: Path) -> None:
    with running(_factory(tmp_path, fail_with="boom")) as (worker, events, got):
        worker.load("fake")
        assert got.acquire(timeout=5)
        worker.submit(_job())
        assert got.acquire(timeout=5)
    failed = events[1]
    assert isinstance(failed, ConversionFailed) and not failed.gpu_error and "boom" in failed.reason


def test_oom_sets_gpu_error(tmp_path: Path) -> None:
    with running(_factory(tmp_path, oom=True)) as (worker, events, got):
        worker.load("fake")
        assert got.acquire(timeout=5)
        worker.submit(_job())
        assert got.acquire(timeout=5)
    failed = events[1]
    assert isinstance(failed, ConversionFailed) and failed.gpu_error


def test_convert_without_engine_fails_and_bad_engine_name(tmp_path: Path) -> None:
    with running(_factory(tmp_path)) as (worker, events, got):
        worker.submit(_job())
        assert got.acquire(timeout=5)
        worker.load("nope")
        assert got.acquire(timeout=5)
    assert isinstance(events[0], ConversionFailed)
    assert isinstance(events[1], EngineFailed)


def test_match_loudness_caps_peak() -> None:
    clip = np.array([0.0, 0.9, -0.9, 0.0], dtype=np.float32)
    out = match_loudness(clip, 0.9)
    assert float(np.max(np.abs(out))) <= 0.98 + 1e-6
    silent = np.zeros(10, dtype=np.float32)
    assert not match_loudness(silent, 0.5).any()


def test_torch_not_imported_by_fake_or_identity_paths() -> None:
    code = (
        "import sys, tempfile, pathlib\n"
        "import trace_vc.infer\n"
        "from trace_vc.infer.engines import base\n"
        "from trace_vc.infer.worker import InferenceWorker, ConversionJob\n"
        "import numpy as np\n"
        "from trace_vc.core.types import *\n"
        "for n in ('fake','identity'):\n"
        "    e = base.create(n, pathlib.Path('.')); e.load()\n"
        "    e.convert(np.zeros(4800, np.float32), Hz(48000), VoiceId('v_0123456789ab'), Preset.LIGHT)\n"
        "assert 'torch' not in sys.modules, 'torch imported'\n"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_real_recording_identity_round_trip(tmp_path: Path) -> None:
    path = Path(__file__).resolve().parents[2] / ".scratch" / "Recording.m4a"
    if not path.is_file():
        pytest.skip("no .scratch/Recording.m4a")
    import av
    import soxr

    chunks: list[Mono] = []
    with av.open(str(path)) as container:
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=48000)
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray()[0])
    samples = np.concatenate(chunks).astype(np.float32)
    assert samples.size > 4800
    expected = samples.copy()
    with running(_factory(tmp_path)) as (worker, events, got):
        worker.load("identity")
        assert got.acquire(timeout=5)
        assert worker.submit(ConversionJob(Take(samples, Hz(48000)), VOICE, Preset.LIGHT))
        assert got.acquire(timeout=30)
    done = events[1]
    assert isinstance(done, ConversionDone)
    assert done.clip.samples.size == expected.size
    assert np.allclose(done.clip.samples, expected, atol=1e-3)
    _ = soxr
