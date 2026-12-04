"""Real-audio inputs for the gpu tests (never committed): owner recording, spike clips."""

from __future__ import annotations

import wave
from pathlib import Path

import av
import numpy as np
import numpy.typing as npt
import pytest
import soxr

ROOT = Path(__file__).resolve().parents[2]
RECORDING = ROOT / ".scratch" / "Recording.m4a"
CLIPS = ROOT / ".scratch" / "spikes" / "clips"
FloatArray = npt.NDArray[np.float32]


def decode_mono(path: Path, rate: int) -> FloatArray:
    """Decode any clip with PyAV, downmix to mono, resample to `rate` (soxr HQ)."""
    chunks: list[FloatArray] = []
    native = 0
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        native = int(stream.codec_context.sample_rate)
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=native)
        for frame in container.decode(stream):
            for converted in resampler.resample(frame):
                chunks.append(np.asarray(converted.to_ndarray()[0], dtype=np.float32))
    mono = np.concatenate(chunks)
    if native != rate:
        mono = np.asarray(soxr.resample(mono, native, rate, quality="HQ"), dtype=np.float32)
    return mono


def require(path: Path) -> Path:
    if not path.is_file():
        pytest.skip(f"{path.name} not present (optional local audio, never committed)")
    return path


def spike_clip(name: str, rate: int) -> FloatArray:
    return decode_mono(require(CLIPS / f"{name}.wav"), rate)


def write_wav(path: Path, samples: FloatArray, rate: int) -> None:
    """Listening files only (scripts under .scratch); the app never writes audio."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())
