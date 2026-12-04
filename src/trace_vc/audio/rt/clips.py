"""Two-slot clip queue (playing + one queued) shared by the gate and the headphone mixer.

Controller thread calls `put` and `zero_fill_finished`; the stream callback calls `fill`. `_wr` is written
by the controller, `_rd` (clips finished) by the callback, so no lock is needed.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float32]


class ClipQueue:
    def __init__(self) -> None:
        self._slots: list[FloatArray | None] = [None, None]
        self._wr = 0
        self._rd = 0
        self._cur: FloatArray | None = None
        self._pos = 0
        self._owned: dict[int, FloatArray] = {}

    @property
    def idle(self) -> bool:
        """No clip playing or queued."""
        return self._wr == self._rd

    def put(self, samples: FloatArray) -> bool:
        """Controller. False when a clip is already playing and another is queued."""
        wr = self._wr
        if wr - self._rd >= 2:
            return False
        self._slots[wr & 1] = samples
        self._owned[wr] = samples
        self._wr = wr + 1
        return True

    def zero_fill_finished(self) -> None:
        """Controller. Zero the buffers of clips that finished playing (I3)."""
        rd = self._rd
        for seq in [s for s in self._owned if s < rd]:
            self._owned.pop(seq).fill(0.0)

    def zero_fill_all(self) -> None:
        """Controller. Drop everything (used on stop)."""
        for samples in self._owned.values():
            samples.fill(0.0)
        self._owned.clear()
        self._slots[0] = None
        self._slots[1] = None
        self._cur = None
        self._rd = self._wr

    def fill(self, out: FloatArray, frames: int, add: bool) -> bool:
        """Callback. Copy (or add) clip audio into `out[:frames]`. True if a clip produced samples.

        With `add=False` the whole block is written (zeros after the last clip sample).
        """
        done = 0
        while done < frames:
            cur = self._cur
            if cur is None:
                if self._rd >= self._wr:
                    break
                cur = self._slots[self._rd & 1]
                self._cur = cur
                self._pos = 0
                if cur is None:
                    self._rd += 1
                    continue
            pos = self._pos
            left = len(cur) - pos
            k = frames - done
            if left < k:
                k = left
            if k > 0:
                if add:
                    seg = out[done : done + k]
                    np.add(seg, cur[pos : pos + k], out=seg)
                else:
                    out[done : done + k] = cur[pos : pos + k]
                done += k
                pos += k
            self._pos = pos
            if pos >= len(cur):
                self._cur = None
                self._rd += 1
        if done > 0 and not add and done < frames:
            out[done:frames] = 0.0
        return done > 0
