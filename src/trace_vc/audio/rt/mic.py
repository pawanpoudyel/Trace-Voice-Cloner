"""RealMicTap: the real-mic callback. Feeds the ring (only while the gate passes) and the take buffer."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.marker import rt_callback
from trace_vc.audio.rt.ring import Ring

FloatArray = npt.NDArray[np.float32]

TAKE_RATE = 48000
MAX_TAKE_S = 30


class RealMicTap:
    def __init__(self, ring: Ring, gate: VirtualMicGate, max_take_s: int = MAX_TAKE_S) -> None:
        self._ring = ring
        self._gate = gate
        self._take: FloatArray = np.zeros(max_take_s * TAKE_RATE, dtype=np.float32)
        self._cap = len(self._take)
        self._pos = 0
        self._armed = False

    @property
    def armed(self) -> bool:
        return self._armed

    def arm(self) -> None:
        """Controller. Start a fresh take."""
        self._pos = 0
        self._armed = True

    def end_take(self) -> FloatArray:
        """Controller. Copy the recorded samples out (not in the callback), then zero-fill the buffer."""
        self._armed = False
        n = self._pos
        samples = self._take[:n].copy()
        self._take[: max(n, self._pos)] = 0.0
        self._pos = 0
        return samples

    def discard(self) -> None:
        self._armed = False
        self._take[: self._pos] = 0.0
        self._pos = 0

    @rt_callback
    def capture(self, indata: FloatArray, frames: int) -> None:
        block = indata[:frames, 0]
        if self._armed:
            pos = self._pos
            n = self._cap - pos
            if n > frames:
                n = frames
            if n > 0:
                self._take[pos : pos + n] = block[:n]
                self._pos = pos + n
        if self._gate.passing_through:
            self._ring.write(block)
