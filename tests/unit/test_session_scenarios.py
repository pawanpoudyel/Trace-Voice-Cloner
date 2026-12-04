"""Acceptance scenarios 2, 4, 5, 6, 7 plus failure branches, driven through Session.handle."""

from __future__ import annotations

from dataclasses import replace

from session_helpers import S, clip, run, session_in

from trace_vc.core.session import (
    GPU_FATAL_TEXT,
    ArmRecorder,
    ConversionDone,
    ConversionFailed,
    DiscardTake,
    Effect,
    EndTake,
    EngineFailed,
    EngineReady,
    EnqueueClip,
    KeyDown,
    KeyPhysicallyUp,
    KeyUp,
    KeyWatchdog,
    MicLost,
    MicRestored,
    OpenGate,
    PlaybackDone,
    PlayCue,
    PollKey,
    ReloadEngine,
    Session,
    SessionState,
    Status,
    SubmitConversion,
    Tick,
)
from trace_vc.core.settings import DEFAULTS, Gains
from trace_vc.core.types import CueKind, Gain, Preset


def st(session: Session) -> SessionState:
    return session.state


def kinds(effects: list[Effect]) -> list[type[Effect]]:
    return [type(e) for e in effects]


def test_acceptance_2_hold_10s_then_convert_and_play() -> None:
    s = session_in(S.IDLE)
    assert kinds(s.handle(KeyDown(100.0), 100.0))[:2] == [ArmRecorder, PlayCue]
    for i in range(1, 200):  # 10 s of ticks, no warning before 25 s
        fx = s.handle(Tick(100.0 + i * 0.05), 100.0 + i * 0.05)
        assert kinds(fx) == [PollKey]
    fx = s.handle(KeyUp(110.0), 110.0)
    assert kinds(fx)[:2] == [EndTake, SubmitConversion]
    assert fx[1] == SubmitConversion(Preset.LIGHT)
    assert st(s) is S.CONVERTING
    fx = s.handle(ConversionDone(clip()), 111.0)
    assert any(isinstance(e, EnqueueClip) for e in fx)
    assert st(s) is S.PLAYING
    fx = s.handle(PlaybackDone(), 112.0)
    assert OpenGate in kinds(fx)
    assert st(s) is S.IDLE


def test_acceptance_4_35s_hold() -> None:
    s = session_in(S.IDLE)
    s.update_settings(replace(DEFAULTS, sounds=False))  # warning must still play
    s.handle(KeyDown(0.0), 0.0)
    rates: list[float] = []
    cap_t: float | None = None
    n = 0
    while n * 0.05 <= 35.0:
        now = n * 0.05
        n += 1
        if n == 1:
            continue
        fx = s.handle(Tick(now), now)
        for e in fx:
            if isinstance(e, PlayCue):
                assert e.kind is CueKind.WARN
                assert now >= 25.0 - 1e-9
                rates.append(e.rate)
            if isinstance(e, EndTake):
                cap_t = now
        if cap_t is not None:
            break
    assert cap_t is not None and 29.9 < cap_t < 30.1
    assert rates and rates == sorted(rates) and rates[-1] > rates[0]
    assert rates[0] == 1.0 and rates[-1] <= 5.0
    assert st(s) is S.CONVERTING and s.key_down
    # more ticks while held produce no further take or cue
    assert kinds(s.handle(Tick(31.0), 31.0)) == [PollKey]
    # clip auto-plays while the key is still held
    fx = s.handle(ConversionDone(clip()), 32.0)
    assert any(isinstance(e, EnqueueClip) for e in fx)
    assert st(s) is S.PLAYING
    fx = s.handle(PlaybackDone(), 33.0)
    assert OpenGate not in kinds(fx)
    assert st(s) is S.HELD_SILENT
    fx = s.handle(Tick(34.0), 34.0)
    assert OpenGate not in kinds(fx)
    fx = s.handle(KeyUp(35.0), 35.0)
    assert OpenGate in kinds(fx)
    assert st(s) is S.IDLE


def test_acceptance_5_queue_second_clip_behind_first() -> None:
    s = session_in(S.PLAYING)
    fx = s.handle(KeyDown(20.0), 20.0)
    assert st(s) is S.RECORDING_OVER_CLIP
    assert ArmRecorder in kinds(fx) and OpenGate not in kinds(fx)
    s.handle(KeyUp(24.0), 24.0)
    assert st(s) is S.CONVERTING_OVER_CLIP
    fx = s.handle(ConversionDone(clip()), 25.0)
    assert st(s) is S.PLAYING
    assert kinds(fx).count(EnqueueClip) == 1
    assert OpenGate not in kinds(fx)
    fx = s.handle(PlaybackDone(), 26.0)
    assert kinds(fx).count(OpenGate) == 1
    assert st(s) is S.IDLE


def test_first_clip_ends_while_recording_keeps_gate_closed() -> None:
    s = session_in(S.RECORDING_OVER_CLIP)
    fx = s.handle(PlaybackDone(), 12.5)
    assert OpenGate not in kinds(fx) and st(s) is S.RECORDING


def test_acceptance_6_gains_propagate() -> None:
    s = session_in(S.CONVERTING)
    s.update_settings(replace(DEFAULTS, gain=Gains(Gain(0.4), Gain(0.8))))
    fx = s.handle(ConversionDone(clip()), 12.0)
    enq = next(e for e in fx if isinstance(e, EnqueueClip))
    assert (enq.virtual_mic_gain, enq.headphones_gain) == (0.4, 0.8)


def test_acceptance_7_tap_is_discarded() -> None:
    s = session_in(S.IDLE)
    s.handle(KeyDown(5.0), 5.0)
    fx = s.handle(KeyUp(5.2), 5.2)
    assert kinds(fx) == [DiscardTake, OpenGate, Status]
    assert st(s) is S.IDLE


def test_tap_over_clip_returns_to_playing_without_gate() -> None:
    s = session_in(S.PLAYING)
    s.handle(KeyDown(20.0), 20.0)
    fx = s.handle(KeyUp(20.2), 20.0 + 0.2)
    assert DiscardTake in kinds(fx) and OpenGate not in kinds(fx)
    assert st(s) is S.PLAYING


def test_press_while_converting_is_busy_cue_only_if_sounds_on() -> None:
    s = session_in(S.CONVERTING)
    fx = s.handle(KeyDown(12.0), 12.0)
    assert fx == [PlayCue(CueKind.BUSY)]
    s = session_in(S.CONVERTING)
    s.update_settings(replace(DEFAULTS, sounds=False))
    assert s.handle(KeyDown(12.0), 12.0) == []
    # released later: the ignored press never recorded, gate opens once all done
    s.handle(KeyUp(12.1), 12.1)
    fx = s.handle(ConversionDone(clip()), 13.0)
    assert OpenGate not in kinds(fx)
    assert OpenGate in kinds(s.handle(PlaybackDone(), 14.0))


def test_held_key_during_conversion_gives_held_silent_after_playback() -> None:
    s = session_in(S.CONVERTING)
    s.handle(KeyDown(12.0), 12.0)
    s.handle(ConversionDone(clip()), 13.0)
    s.handle(PlaybackDone(), 14.0)
    assert st(s) is S.HELD_SILENT


def test_watchdog_synthetic_key_up() -> None:
    s = session_in(S.RECORDING)
    watchdog = KeyWatchdog(2)
    assert watchdog.observe(True) is False
    assert watchdog.observe(False) is False
    assert watchdog.observe(False) is True
    fx = s.handle(KeyPhysicallyUp(), 12.0)
    assert kinds(fx)[:2] == [EndTake, SubmitConversion]
    assert not s.key_down
    assert kinds(s.handle(KeyPhysicallyUp(), 12.1)) == []


def test_conversion_failure_keeps_gate_closed_until_idle_rules() -> None:
    s = session_in(S.CONVERTING)
    s.handle(KeyDown(12.0), 12.0)
    fx = s.handle(ConversionFailed("nope"), 13.0)
    assert OpenGate not in kinds(fx) and st(s) is S.HELD_SILENT
    assert Status("Conversion failed: nope") in fx
    assert OpenGate in kinds(s.handle(KeyUp(14.0), 14.0))


def test_verbatim_failure_shows_its_text_as_is_and_still_reopens_the_gate() -> None:
    s = session_in(S.CONVERTING)
    fx = s.handle(ConversionFailed("Add a voice first", verbatim=True), 13.0)
    assert Status("Add a voice first") in fx and OpenGate in kinds(fx) and st(s) is S.IDLE


def test_gpu_failure_reloads_once_then_fatal() -> None:
    s = session_in(S.CONVERTING)
    fx = s.handle(ConversionFailed("oom", gpu_error=True), 12.0)
    assert ReloadEngine in kinds(fx) and st(s) is S.LOADING
    assert kinds(s.handle(EngineReady(), 13.0)) == [OpenGate, Status]
    s.handle(KeyDown(20.0), 20.0)
    s.handle(KeyUp(22.0), 22.0)
    fx = s.handle(ConversionFailed("oom", gpu_error=True), 23.0)
    assert ReloadEngine not in kinds(fx)
    assert st(s) is S.FATAL
    assert Status(GPU_FATAL_TEXT) in fx


def test_successful_conversion_resets_reload_allowance() -> None:
    s = session_in(S.CONVERTING)
    s.handle(ConversionFailed("oom", gpu_error=True), 12.0)
    s.handle(EngineReady(), 13.0)
    run(
        s,
        (KeyDown(20.0), 20.0),
        (KeyUp(22.0), 22.0),
        (ConversionDone(clip()), 23.0),
        (PlaybackDone(), 24.0),
        (KeyDown(30.0), 30.0),
        (KeyUp(32.0), 32.0),
    )
    assert ReloadEngine in kinds(s.handle(ConversionFailed("oom", gpu_error=True), 33.0))


def test_mic_lost_and_restored() -> None:
    s = session_in(S.RECORDING)
    assert kinds(s.handle(MicLost(), 11.0)) == [DiscardTake, Status]
    s.handle(KeyUp(12.0), 12.0)
    assert OpenGate in kinds(s.handle(MicRestored(), 13.0))
    assert st(s) is S.IDLE


def test_engine_failed_while_loading_is_fatal() -> None:
    s = Session()
    s.handle(EngineFailed("no gpu"), 0.0)
    assert st(s) is S.FATAL
