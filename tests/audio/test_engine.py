"""AudioEngine on FakeBackend: passthrough, cable missing, take, clips, cues, deferred reopen."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest
from controller_helper import CLIP_VALUE, make_clip

from fakes.backend import FakeBackend
from fakes.clock import FakeClock
from trace_vc.audio.engine import AudioEngine
from trace_vc.core.roles import DeviceRole
from trace_vc.core.settings import RealMicRef
from trace_vc.core.types import ClonedClip, CueKind, Gain, Hz

FloatArray = npt.NDArray[np.float32]

MARKER = 0.123


def _marker_mic(block: int, frames: int) -> FloatArray:
    return np.full(frames, MARKER, dtype=np.float32)


def _make(with_cable: bool = True) -> tuple[FakeBackend, AudioEngine]:
    backend = FakeBackend(FakeClock(), _marker_mic, with_cable=with_cable)
    engine = AudioEngine(backend)
    engine.start(None)
    return backend, engine


def test_idle_passthrough_reaches_virtual_mic_only_after_open() -> None:
    backend, engine = _make()
    backend.step(3)
    assert not backend.received_concat(DeviceRole.VIRTUAL_MIC).any()  # gate starts closed
    engine.open_gate(0)
    backend.step(3)
    tail = backend.received[DeviceRole.VIRTUAL_MIC][3:]
    assert all((b == np.float32(MARKER)).all() for b in tail)
    assert not backend.received_concat(DeviceRole.HEADPHONES).any()


def test_close_gate_silences_immediately() -> None:
    backend, engine = _make()
    engine.open_gate(0)
    backend.step(2)
    engine.close_gate()
    backend.step(2)
    assert not np.concatenate(backend.received[DeviceRole.VIRTUAL_MIC][2:]).any()


def test_without_cable_virtual_mic_stream_is_not_opened_and_app_runs() -> None:
    backend, engine = _make(with_cable=False)
    stats = engine.stats()
    assert not stats.cable_present and not stats.virtual_mic_open
    assert stats.real_mic_open and stats.headphones_open
    assert any("VB-Cable not installed" in m for m in stats.messages)
    engine.begin_take()
    backend.step(5)
    assert len(engine.end_take().samples) == 5 * 480


def test_take_returns_recorded_mic_and_buffer_is_zeroed() -> None:
    backend, engine = _make()
    engine.begin_take()
    backend.step(10)
    take = engine.end_take()
    assert take.rate == 48000
    assert len(take.samples) == 4800 and (take.samples == np.float32(MARKER)).all()
    assert not engine._tap._take.any()


def test_clip_plays_on_both_outputs_with_separate_gains_then_zero_filled() -> None:
    backend, engine = _make()
    clip = make_clip(960)
    engine.enqueue_clip(clip, Gain(0.5), Gain(0.25))
    assert not engine.clips_idle()
    backend.step(3)
    vm = backend.received_concat(DeviceRole.VIRTUAL_MIC)
    hp = backend.received_concat(DeviceRole.HEADPHONES)
    assert (vm[:960] == np.float32(CLIP_VALUE * 0.5)).all() and not vm[960:].any()
    assert (hp[:960] == np.float32(CLIP_VALUE * 0.25)).all() and not hp[960:].any()
    assert engine.clips_idle()
    engine.zero_fill_clips()
    assert (clip.samples == CLIP_VALUE).all()  # the caller's clip is never modified


def test_cue_goes_to_headphones_only() -> None:
    backend, engine = _make()
    engine.open_gate(0)
    backend.step(1)
    engine.cue(CueKind.TICK)
    engine.cue(CueKind.WARN, rate=2.0)
    backend.step(4)
    assert backend.received_concat(DeviceRole.HEADPHONES).any()
    vm = backend.received_concat(DeviceRole.VIRTUAL_MIC)
    assert set(np.unique(vm)) <= {0.0, np.float32(MARKER)}


def test_clip_rate_must_be_48k() -> None:
    _, engine = _make()
    with pytest.raises(ValueError):
        engine.enqueue_clip(ClonedClip(np.zeros(10, dtype=np.float32), Hz(22050)), Gain(1.0), Gain(1.0))


def test_third_clip_is_dropped_and_counted() -> None:
    _, engine = _make()
    for _ in range(3):
        engine.enqueue_clip(make_clip(), Gain(1.0), Gain(1.0))
    assert engine.stats().clips_dropped == 1


def test_reopen_is_deferred_while_busy() -> None:
    backend, engine = _make()
    first = backend.callbacks[DeviceRole.REAL_MIC]
    engine.reopen(RealMicRef("Microphone (Fake Real Mic)", "Windows WASAPI"), busy=True)
    assert engine.stats().reopen_pending and backend.callbacks[DeviceRole.REAL_MIC] is first
    assert engine.apply_deferred_reopen()
    assert not engine.stats().reopen_pending
    assert DeviceRole.REAL_MIC in backend.callbacks
    assert not engine.apply_deferred_reopen()


def test_unknown_real_mic_is_reported_not_fatal() -> None:
    backend = FakeBackend(FakeClock())
    engine = AudioEngine(backend)
    engine.start(RealMicRef("Nope", "Windows WASAPI"))
    stats = engine.stats()
    assert not stats.real_mic_open and "real mic not found" in stats.messages
    assert stats.headphones_open


def test_cable_capture_end_is_never_chosen_as_real_mic() -> None:
    backend = FakeBackend(FakeClock())
    engine = AudioEngine(backend)
    engine.start(RealMicRef("CABLE Output (VB-Audio Virtual Cable)", "Windows WASAPI"))
    assert not engine.stats().real_mic_open


def test_stop_closes_streams_and_gate() -> None:
    backend, engine = _make()
    engine.open_gate(0)
    engine.stop()
    assert not backend.callbacks
    assert not engine.gate.passing_through
