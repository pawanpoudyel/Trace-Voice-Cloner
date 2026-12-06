"""Safe decoding of a user's clip: size cap, a child process with a timeout, and the speech check.

`decode_reference(path)` never decodes in this process: it runs `python -I -m trace_vc.tools.decode_clip` and
reads its one binary message from stdout (no temp files). A hostile or broken file can only kill the child.
"""

from __future__ import annotations

import struct
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired
from threading import Event
from time import monotonic

import numpy as np

from trace_vc.core.errors import ClipTooLarge, ClipTooShort, ClipUnreadable, VoiceAddError
from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.types import Hz, Mono

_HEADER = struct.Struct("<4sII")
_MAGIC = b"TVC1"
MSG_UNREADABLE = "Could not read that audio file"
MSG_TOO_LARGE = "Clip is too large (100 MB at most)"
MSG_NO_SPEECH = "Clip needs at least 5 seconds of speech"
_CANCEL_POLL_S = 0.05


class DecodeCancelled(VoiceAddError):
    """Voice addition was cancelled during shutdown."""

    def __init__(self) -> None:
        super().__init__("Adding voice cancelled")


@dataclass(frozen=True, eq=False)
class Decoded:
    samples: Mono  # mono float32, at most policy.voice_max_s long
    rate: Hz

    @property
    def duration_s(self) -> float:
        return len(self.samples) / self.rate


def _file_size(path: Path) -> int:
    return path.stat().st_size


def decode_reference(
    path: Path,
    policy: Policy = DEFAULT_POLICY,
    *,
    size_of: Callable[[Path], int] | None = None,
    cancelled: Event | None = None,
) -> Decoded:
    """Decode `path` to mono at `policy.voice_rate`, keeping the first `policy.voice_max_s` seconds.

    Raises ClipTooLarge (over `voice_max_bytes`), ClipUnreadable (bad extension, decoder error, timeout),
    or DecodeCancelled when the app shuts down."""
    if path.suffix.lower() not in policy.accepted_exts:
        raise ClipUnreadable(MSG_UNREADABLE)
    try:
        size = (size_of or _file_size)(path)
    except OSError as exc:
        raise ClipUnreadable(MSG_UNREADABLE) from exc
    if size > policy.voice_max_bytes:
        raise ClipTooLarge(MSG_TOO_LARGE)
    command = [
        sys.executable,
        "-I",
        "-m",
        "trace_vc.tools.decode_clip",
        str(path),
        str(policy.voice_rate),
        str(policy.voice_max_s),
    ]
    try:
        message = _read_child(command, policy.decode_timeout_s, cancelled)
    except (TimeoutExpired, OSError) as exc:
        raise ClipUnreadable(MSG_UNREADABLE) from exc
    return _parse(message)


def _read_child(command: list[str], timeout_s: float, cancelled: Event | None) -> bytes:
    if cancelled is not None and cancelled.is_set():
        raise DecodeCancelled()
    with Popen(command, stdout=PIPE, stderr=DEVNULL) as child:
        deadline = monotonic() + timeout_s
        try:
            # The thread that launches the child also kills and reaps it, even if shutdown races startup.
            while cancelled is None or not cancelled.is_set():
                remaining = max(0.0, deadline - monotonic())
                wait_s = remaining if cancelled is None else min(remaining, _CANCEL_POLL_S)
                try:
                    message, _ = child.communicate(timeout=wait_s)
                except TimeoutExpired:
                    if cancelled is None or monotonic() >= deadline:
                        raise
                else:
                    if child.returncode != 0:
                        raise ClipUnreadable(MSG_UNREADABLE)
                    return message
            raise DecodeCancelled()
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()


def _parse(message: bytes) -> Decoded:
    if len(message) < _HEADER.size:
        raise ClipUnreadable(MSG_UNREADABLE)
    magic, rate, frames = _HEADER.unpack_from(message)
    body = message[_HEADER.size :]
    if magic != _MAGIC or rate <= 0 or len(body) != frames * 2 or frames == 0:
        raise ClipUnreadable(MSG_UNREADABLE)
    samples = np.frombuffer(body, dtype="<i2").astype(np.float32) / 32768.0
    return Decoded(samples, Hz(rate))


def speech_seconds(samples: Mono, rate: Hz, policy: Policy = DEFAULT_POLICY) -> float:
    """Seconds of speech by a simple energy VAD (numbers in `Policy`).

    Frames of `vad_frame_s`; a frame is speech when its RMS exceeds both `vad_floor_dbfs` and the 95th
    percentile frame RMS minus `vad_relative_db`. It cannot tell steady noise from speech (documented limit);
    it does reject silence, near-silence and quiet room noise next to speech."""
    frame = max(1, round(policy.vad_frame_s * rate))
    count = len(samples) // frame
    if count == 0:
        return 0.0
    blocks = samples[: count * frame].reshape(count, frame).astype(np.float64)
    rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    floor = 10.0 ** (policy.vad_floor_dbfs / 20.0)
    relative = float(np.percentile(rms, 95)) * 10.0 ** (-policy.vad_relative_db / 20.0)
    return float(np.count_nonzero(rms > max(floor, relative))) * frame / rate


def require_speech(decoded: Decoded, policy: Policy = DEFAULT_POLICY) -> None:
    """Raise ClipTooShort unless the (already truncated) clip holds `voice_min_speech_s` of speech."""
    if speech_seconds(decoded.samples, decoded.rate, policy) < policy.voice_min_speech_s:
        raise ClipTooShort(MSG_NO_SPEECH)
