"""Decode child process: `python -I -m trace_vc.tools.decode_clip <path> <rate> <max_seconds>`.

Decodes any file PyAV can read (WAV, MP3, FLAC, M4A, OGG) to mono, resamples with soxr, keeps at most
`max_seconds` of audio, and writes ONE binary message to stdout: the 12-byte header `TVC1`, uint32 rate,
uint32 frame count (little endian) followed by the frames as little-endian int16. Nothing is written to disk.
Failure: exit code 2 (unreadable or no audio), a short reason on stderr, nothing on stdout. The parent
(`storage.decode`) enforces the file-size cap and the timeout, so a hostile file can only crash this process.
"""

from __future__ import annotations

import struct
import sys
from typing import Any

import numpy as np
import numpy.typing as npt

MAGIC = b"TVC1"
HEADER = struct.Struct("<4sII")
EXIT_UNREADABLE = 2

FloatArray = npt.NDArray[np.float32]


def _frame_to_mono(frame: Any) -> FloatArray:
    data = frame.to_ndarray()
    channels = len(frame.layout.channels)
    mono = data.mean(axis=0) if frame.format.is_planar else data.reshape(-1, channels).mean(axis=1)
    if np.issubdtype(data.dtype, np.integer):
        mono = mono / float(np.iinfo(data.dtype).max + 1)
    return np.asarray(mono, dtype=np.float32)


def decode(path: str, rate: int, max_seconds: float) -> FloatArray:
    """Mono float32 at `rate`, at most `max_seconds` long. Raises on unreadable or empty audio."""
    import av
    import soxr

    chunks: list[FloatArray] = []
    total = 0
    with av.open(path) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("no audio stream")
        native = int(getattr(stream, "rate", 0) or 0)
        if native <= 0:
            raise ValueError("unknown sample rate")
        limit = int(max_seconds * native)
        for frame in container.decode(stream):
            piece = _frame_to_mono(frame)
            chunks.append(piece)
            total += len(piece)
            if total >= limit:
                break
    if total == 0:
        raise ValueError("no audio")
    mono = np.concatenate(chunks)[:limit]
    out = mono if native == rate else soxr.resample(mono, native, rate)
    return np.asarray(out, dtype=np.float32)[: int(max_seconds * rate)]


def encode(samples: FloatArray, rate: int) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    return HEADER.pack(MAGIC, rate, len(pcm)) + pcm.tobytes()


def main(argv: list[str]) -> int:
    try:
        path, rate, max_seconds = argv[0], int(argv[1]), float(argv[2])
        message = encode(decode(path, rate, max_seconds), rate)
    except Exception as exc:  # any decoder failure is "unreadable"; the parent shows one fixed message
        sys.stderr.write(f"{type(exc).__name__}: {str(exc)[:200]}\n")
        return EXIT_UNREADABLE
    sys.stdout.buffer.write(message)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
