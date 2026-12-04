"""HeadphoneMixer: the headphones callback. Plays cloned clips (own copy at headphone gain) plus cues."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from trace_vc.audio.rt.clips import ClipQueue
from trace_vc.audio.rt.marker import rt_callback

FloatArray = npt.NDArray[np.float32]

MAX_CUES = 4


class HeadphoneMixer:
    def __init__(self) -> None:
        self._clips = ClipQueue()
        self._cues: list[FloatArray | None] = [None] * MAX_CUES
        self._cue_pos = [0] * MAX_CUES

    @property
    def clips_idle(self) -> bool:
        return self._clips.idle

    def play_clip(self, samples: FloatArray) -> bool:
        """Controller. Same queue rule as the gate: one playing, one queued."""
        return self._clips.put(samples)

    def play_cue(self, samples: FloatArray) -> bool:
        """Controller. Mix a precomputed cue (False if all cue slots are busy)."""
        for i in range(MAX_CUES):
            if self._cues[i] is None:
                self._cue_pos[i] = 0
                self._cues[i] = samples
                return True
        return False

    def zero_fill_clips(self) -> None:
        self._clips.zero_fill_finished()

    def zero_fill_all_clips(self) -> None:
        self._clips.zero_fill_all()

    @rt_callback
    def render(self, outdata: FloatArray, frames: int) -> None:
        out = outdata[:frames, 0]
        out.fill(0.0)
        self._clips.fill(out, frames, True)
        for i in range(MAX_CUES):
            cue = self._cues[i]
            if cue is None:
                continue
            pos = self._cue_pos[i]
            k = len(cue) - pos
            if k > frames:
                k = frames
            seg = out[:k]
            np.add(seg, cue[pos : pos + k], out=seg)
            pos += k
            if pos >= len(cue):
                self._cues[i] = None
            else:
                self._cue_pos[i] = pos
        np.clip(out, -1.0, 1.0, out=out)
