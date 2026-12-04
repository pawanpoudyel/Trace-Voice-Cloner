"""Shared helpers for core tests: building sessions in a given state."""

from __future__ import annotations

import numpy as np

from trace_vc.core.session import (
    ConversionDone,
    EngineFailed,
    EngineReady,
    Event,
    KeyDown,
    KeyUp,
    MicLost,
    Session,
    SessionState,
)
from trace_vc.core.types import ClonedClip, Hz

S = SessionState


def clip() -> ClonedClip:
    return ClonedClip(np.zeros(4, dtype=np.float32), Hz(48000))


def run(session: Session, *steps: tuple[Event, float]) -> Session:
    for event, now in steps:
        session.handle(event, now)
    return session


def session_in(state: SessionState) -> Session:
    """A Session in `state`. Key-down moments: RECORDING at t=10, RECORDING_OVER_CLIP at t=12."""
    s = Session()
    if state is S.LOADING:
        pass
    elif state is S.FATAL:
        run(s, (EngineFailed("x"), 0.0))
    elif state is S.HELD_SILENT:
        run(s, (KeyDown(10.0), 10.0), (EngineReady(), 10.0))
    else:
        run(s, (EngineReady(), 0.0))
        if state is S.MIC_LOST:
            run(s, (MicLost(), 1.0))
        elif state in (S.RECORDING, S.CONVERTING, S.PLAYING, S.RECORDING_OVER_CLIP, S.CONVERTING_OVER_CLIP):
            run(s, (KeyDown(10.0), 10.0))
            if state is not S.RECORDING:
                run(s, (KeyUp(11.0), 11.0))
            if state in (S.PLAYING, S.RECORDING_OVER_CLIP, S.CONVERTING_OVER_CLIP):
                run(s, (ConversionDone(clip()), 11.5))
            if state in (S.RECORDING_OVER_CLIP, S.CONVERTING_OVER_CLIP):
                run(s, (KeyDown(12.0), 12.0))
            if state is S.CONVERTING_OVER_CLIP:
                run(s, (KeyUp(13.0), 13.0))
    assert s.state is state
    return s
