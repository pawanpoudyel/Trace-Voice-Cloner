"""Synthetic voice clips for storage and UI tests: speech-like noise bursts and silence, encoded with PyAV."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import av
import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float32]

CODECS: dict[str, tuple[str, str, str]] = {  # extension -> (container format, codec, sample format)
    ".wav": ("wav", "pcm_s16le", "s16"),
    ".flac": ("flac", "flac", "s16"),
    ".ogg": (
        "ogg",
        "libopus",
        "s16",
    ),  # Ogg container with Opus (the wheel has no Vorbis encoder); use 48000 Hz
    ".mp3": ("mp3", "libmp3lame", "fltp"),
    ".m4a": ("ipod", "aac", "fltp"),
}


def speech_like(seconds: float, rate: int = 44100, speech_fraction: float = 0.8, seed: int = 1) -> FloatArray:
    """Syllable-like bursts of modulated noise (about 4 Hz) at -14 dBFS peak, separated by quiet gaps."""
    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    t = np.arange(n) / rate
    noise = rng.standard_normal(n)
    carrier = noise * (0.5 + 0.5 * np.sin(2 * np.pi * 130 * t))
    syllable = 0.5 + 0.5 * np.sin(2 * np.pi * 4.0 * t)
    voiced = (np.sin(2 * np.pi * 0.25 * t) > np.cos(np.pi * speech_fraction)).astype(np.float64)
    out = 0.2 * carrier * syllable * voiced + 0.0005 * rng.standard_normal(n)  # a faint noise floor
    return np.asarray(out, dtype=np.float32)


def silence(seconds: float, rate: int = 44100) -> FloatArray:
    return np.zeros(int(seconds * rate), dtype=np.float32)


def write_clip(path: Path, samples: FloatArray, rate: int = 44100, channels: int = 1) -> Path:
    """Encode `samples` (mono float32) into `path`; the extension picks the container and codec."""
    fmt, codec, sample_format = CODECS[path.suffix.lower()]
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    with av.open(str(path), "w", format=fmt) as container:
        stream: Any = container.add_stream(codec, rate=rate)
        stream.layout = "stereo" if channels == 2 else "mono"
        stream.format = sample_format
        step = 1024
        for start in range(0, len(pcm), step):
            block = pcm[start : start + step]
            data = np.tile(block, (channels, 1)) if channels == 2 else block[None, :]
            frame = av.AudioFrame.from_ndarray(
                np.ascontiguousarray(data), format="s16p", layout="stereo" if channels == 2 else "mono"
            )
            frame.sample_rate = rate
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return path
