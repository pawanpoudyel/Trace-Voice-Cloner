"""VirtualMicGate: the SOLE producer of virtual-mic samples (invariant I2).

Per block `render` plays, in priority order: the current cloned clip; else the real-mic ring (passthrough)
if the gate is open; else zeros. The ring is drained on every block that is not passing through (I1).

Press generations (race-safe open)
----------------------------------
`_generation` counts presses. Its only writer is the hotkey thread, through `close()`, which increments it
and returns the new value. That single store closes the gate. The hotkey thread then posts `KeyDown`
together with that generation. The controller remembers the generation of the last KeyDown it processed and
later calls `open(expected_generation)`, which sets `_open_token`. The gate passes audio through only while
`_open_token == _generation`. So an OpenGate computed from a state older than a newer press (the KeyDown
still sitting unprocessed in the controller queue) carries a stale generation and can never reopen the
gate; the newer press made the two unequal. `close_from_controller()` sets the token to -1 (never equal).
Nothing but `open()` can make token equal generation, and `open()` is controller-only (LEAK002).
"""

from __future__ import annotations

from typing import final

import numpy as np
import numpy.typing as npt

from trace_vc.audio.rt.clips import ClipQueue
from trace_vc.audio.rt.marker import rt_callback
from trace_vc.audio.rt.ring import Ring

FloatArray = npt.NDArray[np.float32]


@final
class VirtualMicGate:
    def __init__(self, ring: Ring) -> None:
        self._ring = ring
        self._clips = ClipQueue()
        self._generation = 0
        self._open_token = -1  # closed until the controller opens it

    # -- hotkey thread
    def close(self) -> int:
        """Close the gate (one store) and return the new press generation. Hotkey thread only."""
        self._generation += 1
        return self._generation

    # -- controller thread
    def open(self, expected_generation: int) -> None:
        """Open passthrough iff no press happened after `expected_generation`. Controller only (LEAK002)."""
        self._open_token = expected_generation

    def close_from_controller(self) -> None:
        self._open_token = -1

    def enqueue_clip(self, samples: FloatArray) -> bool:
        """Queue an already-scaled clip (at most the playing one plus one queued). False when full."""
        return self._clips.put(samples)

    def zero_fill_clips(self) -> None:
        self._clips.zero_fill_finished()

    def zero_fill_all_clips(self) -> None:
        self._clips.zero_fill_all()

    @property
    def clips_idle(self) -> bool:
        return self._clips.idle

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def passing_through(self) -> bool:
        return self._open_token == self._generation

    # -- virtual-mic stream callback
    @rt_callback
    def render(self, outdata: FloatArray, frames: int) -> None:
        out = outdata[:frames, 0]
        if self._clips.fill(out, frames, False):
            self._ring.drain()
        elif self._open_token == self._generation:
            self._ring.read_into(out)
        else:
            out.fill(0.0)
            self._ring.drain()
