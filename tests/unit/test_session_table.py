"""Exhaustive (state x event type) table for Session.handle. Missing rows fail the test."""

from __future__ import annotations

import itertools

import pytest
from session_helpers import S, clip, session_in

from trace_vc.core.session import (
    EVENT_TYPES,
    ArmRecorder,
    CloseGate,
    ConversionDone,
    ConversionFailed,
    DiscardTake,
    Effect,
    EndTake,
    EngineFailed,
    EngineReady,
    EnqueueClip,
    Event,
    KeyDown,
    KeyPhysicallyUp,
    KeyUp,
    MicLost,
    MicRestored,
    OpenGate,
    PlaybackDone,
    PlayCue,
    PollKey,
    SessionState,
    Status,
    SubmitConversion,
    Tick,
    ZeroFillClips,
)

Row = tuple[Event, float, SessionState, tuple[type[Effect], ...]]

_clip = clip()
ST, OG, CG = Status, OpenGate, CloseGate
ARM, CUE, DISC, END, SUB = ArmRecorder, PlayCue, DiscardTake, EndTake, SubmitConversion
ZF, POLL, ENQ = ZeroFillClips, PollKey, EnqueueClip


def _row(event: Event, now: float, nxt: SessionState, *effects: type[Effect]) -> Row:
    return (event, now, nxt, effects)


def _rows(state: SessionState, nxt: dict[type[Event], Row]) -> dict[tuple[SessionState, type[Event]], Row]:
    return {(state, ev_type): row for ev_type, row in nxt.items()}


def _same(state: SessionState, now: float, **special: Row) -> dict[type[Event], Row]:
    """Defaults for a state: every event ignored, no effects, same state."""
    base: dict[type[Event], Event] = {
        EngineReady: EngineReady(),
        EngineFailed: EngineFailed("boom"),
        KeyDown: KeyDown(now),
        KeyUp: KeyUp(now),
        Tick: Tick(now),
        ConversionDone: ConversionDone(_clip),
        ConversionFailed: ConversionFailed("bad"),
        PlaybackDone: PlaybackDone(),
        MicLost: MicLost(),
        MicRestored: MicRestored(),
        KeyPhysicallyUp: KeyPhysicallyUp(),
    }
    rows: dict[type[Event], Row] = {t: _row(e, now, state) for t, e in base.items()}
    for name, row in special.items():
        rows[next(t for t in base if t.__name__ == name)] = row
    return rows


def fatal_row(now: float, *fx: type[Effect]) -> Row:
    return _row(EngineFailed("boom"), now, S.FATAL, *fx)


def mic_row(now: float, *fx: type[Effect]) -> Row:
    return _row(MicLost(), now, S.MIC_LOST, *fx)


def _build() -> dict[tuple[SessionState, type[Event]], Row]:
    table: dict[tuple[SessionState, type[Event]], Row] = {}

    table |= _rows(
        S.LOADING,
        _same(
            S.LOADING,
            1.0,
            EngineReady=_row(EngineReady(), 1.0, S.IDLE, OG, ST),
            EngineFailed=fatal_row(1.0, ST),
        ),
    )
    table |= _rows(
        S.IDLE,
        _same(
            S.IDLE,
            1.0,
            EngineFailed=fatal_row(1.0, ST, CG),
            KeyDown=_row(KeyDown(1.0), 1.0, S.RECORDING, ARM, CUE, ST),
            MicLost=mic_row(1.0, CG, ST),
        ),
    )
    table |= _rows(
        S.RECORDING,
        _same(
            S.RECORDING,
            10.5,
            EngineFailed=fatal_row(10.5, DISC, ST),
            KeyUp=_row(KeyUp(11.0), 11.0, S.CONVERTING, END, SUB, ST),
            Tick=_row(Tick(10.5), 10.5, S.RECORDING, POLL),
            MicLost=mic_row(10.5, DISC, ST),
            KeyPhysicallyUp=_row(KeyPhysicallyUp(), 11.0, S.CONVERTING, END, SUB, ST),
        ),
    )
    table |= _rows(
        S.CONVERTING,
        _same(
            S.CONVERTING,
            12.0,
            EngineFailed=fatal_row(12.0, ST),
            KeyDown=_row(KeyDown(12.0), 12.0, S.CONVERTING, CUE),
            ConversionDone=_row(ConversionDone(_clip), 12.0, S.PLAYING, ENQ, ST),
            ConversionFailed=_row(ConversionFailed("bad"), 12.0, S.IDLE, ST, OG),
            MicLost=mic_row(12.0, ST),
        ),
    )
    table |= _rows(
        S.PLAYING,
        _same(
            S.PLAYING,
            12.0,
            EngineFailed=fatal_row(12.0, ST),
            KeyDown=_row(KeyDown(12.0), 12.0, S.RECORDING_OVER_CLIP, ARM, CUE, ST),
            PlaybackDone=_row(PlaybackDone(), 12.0, S.IDLE, ZF, OG, ST),
            MicLost=mic_row(12.0, ST),
        ),
    )
    table |= _rows(
        S.RECORDING_OVER_CLIP,
        _same(
            S.RECORDING_OVER_CLIP,
            12.5,
            EngineFailed=fatal_row(12.5, DISC, ST),
            KeyUp=_row(KeyUp(13.0), 13.0, S.CONVERTING_OVER_CLIP, END, SUB, ST),
            Tick=_row(Tick(12.5), 12.5, S.RECORDING_OVER_CLIP, POLL),
            PlaybackDone=_row(PlaybackDone(), 12.5, S.RECORDING, ZF, ST),
            MicLost=mic_row(12.5, DISC, ST),
            KeyPhysicallyUp=_row(KeyPhysicallyUp(), 13.0, S.CONVERTING_OVER_CLIP, END, SUB, ST),
        ),
    )
    table |= _rows(
        S.CONVERTING_OVER_CLIP,
        _same(
            S.CONVERTING_OVER_CLIP,
            14.0,
            EngineFailed=fatal_row(14.0, ST),
            KeyDown=_row(KeyDown(14.0), 14.0, S.CONVERTING_OVER_CLIP, CUE),
            ConversionDone=_row(ConversionDone(_clip), 14.0, S.PLAYING, ENQ, ST),
            ConversionFailed=_row(ConversionFailed("bad"), 14.0, S.PLAYING, ST),
            PlaybackDone=_row(PlaybackDone(), 14.0, S.CONVERTING, ZF, ST),
            MicLost=mic_row(14.0, ST),
        ),
    )
    table |= _rows(
        S.HELD_SILENT,
        _same(
            S.HELD_SILENT,
            11.0,
            EngineFailed=fatal_row(11.0, ST),
            KeyUp=_row(KeyUp(11.0), 11.0, S.IDLE, OG, ST),
            Tick=_row(Tick(11.0), 11.0, S.HELD_SILENT, POLL),
            MicLost=mic_row(11.0, ST),
            KeyPhysicallyUp=_row(KeyPhysicallyUp(), 11.0, S.IDLE, OG, ST),
        ),
    )
    table |= _rows(
        S.MIC_LOST,
        _same(
            S.MIC_LOST,
            2.0,
            EngineFailed=fatal_row(2.0, ST),
            MicRestored=_row(MicRestored(), 2.0, S.IDLE, OG, ST),
        ),
    )
    table |= _rows(S.FATAL, _same(S.FATAL, 2.0))
    return table


TABLE = _build()


def test_table_is_complete() -> None:
    expected = set(itertools.product(SessionState, EVENT_TYPES))
    assert set(TABLE) == expected, f"missing: {expected - set(TABLE)}; extra: {set(TABLE) - expected}"


def _key(k: tuple[SessionState, type[Event]]) -> tuple[str, str]:
    return (k[0].value, k[1].__name__)


_KEYS: list[tuple[SessionState, type[Event]]] = sorted(TABLE, key=_key)


@pytest.mark.parametrize(("state", "event_type"), _KEYS)
def test_row(state: SessionState, event_type: type[Event]) -> None:
    event, now, next_state, effect_types = TABLE[(state, event_type)]
    assert type(event) is event_type
    session = session_in(state)
    effects = session.handle(event, now)
    assert session.state is next_state
    assert tuple(type(e) for e in effects) == effect_types
