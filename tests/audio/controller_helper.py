"""A minimal controller loop for audio tests: events -> real Session -> effects -> AudioEngine."""

from __future__ import annotations

from collections import deque

import numpy as np

from fakes.clock import FakeClock
from trace_vc.audio.engine import AudioEngine
from trace_vc.core.session import (
    ArmRecorder,
    CloseGate,
    ConversionDone,
    ConversionFailed,
    DiscardTake,
    Effect,
    EndTake,
    EngineReady,
    EnqueueClip,
    Event,
    KeyDown,
    OpenGate,
    PlaybackDone,
    PlayCue,
    ReloadEngine,
    Session,
    SubmitConversion,
    ZeroFillClips,
)
from trace_vc.core.types import ClonedClip, Hz, Take

CLIP_VALUE = 0.5


def make_clip(n: int = 960) -> ClonedClip:
    return ClonedClip(np.full(n, CLIP_VALUE, dtype=np.float32), Hz(48000))


class MiniController:
    def __init__(self, engine: AudioEngine, clock: FakeClock, auto_convert: bool = False) -> None:
        self.engine = engine
        self.clock = clock
        self.session = Session()
        self.queue: deque[tuple[Event, int | None]] = deque()
        self.opened_log: list[int] = []
        self.open_ok = False  # single-threaded tests: the controller has opened the gate and no press since
        self.pending_conversions = 0
        self.takes: list[Take] = []
        self.auto_convert = auto_convert
        self._conversions = 0

    def put(self, event: Event, generation: int | None = None) -> None:
        self.queue.append((event, generation))

    def process(self) -> None:
        while self.queue:
            event, generation = self.queue.popleft()
            self.dispatch(event, generation)
        if self.session.playing and self.engine.clips_idle():
            self.dispatch(PlaybackDone(), None)

    def dispatch(self, event: Event, generation: int | None) -> None:
        if isinstance(event, KeyDown) and generation is not None:
            self.engine.note_press_generation(generation)
        for effect in self.session.handle(event, self.clock.now()):
            self._execute(effect)

    def _execute(self, effect: Effect) -> None:
        engine = self.engine
        if isinstance(effect, OpenGate):
            self.opened_log.append(engine.noted_generation)
            self.open_ok = True
            engine.open_gate()
        elif isinstance(effect, CloseGate):
            self.open_ok = False
            engine.close_gate()
        elif isinstance(effect, ArmRecorder):
            engine.begin_take()
        elif isinstance(effect, EndTake):
            self.takes.append(engine.end_take())
        elif isinstance(effect, DiscardTake):
            engine.discard_take()
        elif isinstance(effect, SubmitConversion):
            self.pending_conversions += 1
            if self.auto_convert:
                self._conversions += 1
                if self._conversions % 5 == 0:
                    self.put(ConversionFailed("simulated"))
                else:
                    self.put(ConversionDone(make_clip()))
        elif isinstance(effect, EnqueueClip):
            engine.enqueue_clip(effect.clip, effect.virtual_mic_gain, effect.headphones_gain)
        elif isinstance(effect, PlayCue):
            engine.cue(effect.kind, effect.rate)
        elif isinstance(effect, ZeroFillClips):
            engine.zero_fill_clips()
        elif isinstance(effect, ReloadEngine):
            self.put(EngineReady())
