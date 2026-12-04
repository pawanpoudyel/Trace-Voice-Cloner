"""WavMic: plays a numpy signal (or a mono WAV file) into the real-mic callback, block by block."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float32]


class WavMic:
    """Source for FakeBackend: `mic(block_index, frames) -> float32[frames]`; zero-pads past the end."""

    def __init__(self, signal: FloatArray, loop: bool = False) -> None:
        self._signal = signal.astype(np.float32, copy=False)
        self._loop = loop

    @classmethod
    def from_wav(cls, path: Path, loop: bool = False) -> WavMic:
        with wave.open(str(path), "rb") as reader:
            if reader.getsampwidth() != 2:
                raise ValueError("only 16-bit PCM WAV is supported")
            channels = reader.getnchannels()
            raw = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")
        mono = raw.reshape(-1, channels)[:, 0].astype(np.float32) / 32768.0
        return cls(mono, loop)

    def __call__(self, block_index: int, frames: int) -> FloatArray:
        start = block_index * frames
        total = len(self._signal)
        out = np.zeros(frames, dtype=np.float32)
        if total == 0:
            return out
        if self._loop:
            idx = (np.arange(start, start + frames)) % total
            out[:] = self._signal[idx]
        elif start < total:
            chunk = self._signal[start : start + frames]
            out[: len(chunk)] = chunk
        return out
