"""Optional real-voice check: the owner's recording passes sample-exact through idle passthrough."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from fakes.backend import FakeBackend
from fakes.clock import FakeClock
from fakes.wav_mic import WavMic
from trace_vc.audio.engine import AudioEngine
from trace_vc.core.roles import DeviceRole

FloatArray = npt.NDArray[np.float32]

RECORDING = Path(__file__).resolve().parents[2] / ".scratch" / "Recording.m4a"


def _decode(path: Path) -> FloatArray:
    import av

    resampler = av.AudioResampler(format="flt", layout="mono", rate=48000)
    chunks: list[npt.NDArray[Any]] = []
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    joined: FloatArray = np.concatenate(chunks).astype(np.float32)
    return joined


@pytest.mark.skipif(not RECORDING.exists(), reason="owner recording .scratch/Recording.m4a not present")
def test_recording_arrives_sample_exact_at_virtual_mic() -> None:
    signal = _decode(RECORDING)
    assert len(signal) > 48000
    backend = FakeBackend(FakeClock(), WavMic(signal))
    engine = AudioEngine(backend)
    engine.start(None)
    engine.open_gate(0)
    blocks = len(signal) // 480
    backend.step(blocks)
    got = backend.received_concat(DeviceRole.VIRTUAL_MIC)
    assert np.array_equal(got, signal[: blocks * 480])
