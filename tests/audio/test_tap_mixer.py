"""RealMicTap (passthrough only when the gate passes, take buffer) and HeadphoneMixer."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.headphones import HeadphoneMixer
from trace_vc.audio.rt.mic import RealMicTap
from trace_vc.audio.rt.ring import Ring

FloatArray = npt.NDArray[np.float32]


def _block(value: float) -> FloatArray:
    return np.full((480, 1), value, dtype=np.float32)


def _tap() -> tuple[Ring, VirtualMicGate, RealMicTap]:
    ring = Ring()
    gate = VirtualMicGate(ring)
    return ring, gate, RealMicTap(ring, gate)


def test_ring_written_only_when_passing() -> None:
    ring, gate, tap = _tap()
    tap.capture(_block(0.1), 480)
    assert ring.available == 0
    gate.open(0)
    tap.capture(_block(0.1), 480)
    assert ring.available == 480
    gate.close()
    tap.capture(_block(0.1), 480)
    assert ring.available == 480


def test_take_records_while_armed_even_with_gate_closed() -> None:
    ring, _, tap = _tap()
    tap.capture(_block(0.9), 480)  # not armed: not recorded
    tap.arm()
    tap.capture(_block(0.2), 480)
    tap.capture(_block(0.3), 480)
    samples = tap.end_take()
    assert len(samples) == 960
    assert (samples[:480] == 0.2).all() and (samples[480:] == 0.3).all()
    assert ring.available == 0


def test_take_buffer_zero_filled_after_end_take_and_discard() -> None:
    _, _, tap = _tap()
    tap.arm()
    tap.capture(_block(0.5), 480)
    tap.end_take()
    assert not tap._take.any()
    tap.arm()
    tap.capture(_block(0.5), 480)
    tap.discard()
    assert not tap._take.any()
    assert not tap.armed
    tap.capture(_block(0.5), 480)
    assert not tap._take.any()


def test_take_is_capped_at_max_length() -> None:
    tap_ = RealMicTap(Ring(), VirtualMicGate(Ring()), max_take_s=1)
    tap_.arm()
    for _ in range(110):
        tap_.capture(_block(0.1), 480)
    assert len(tap_.end_take()) == 48000


def test_mixer_plays_clip_and_cue_mixed() -> None:
    mixer = HeadphoneMixer()
    out = np.full((480, 1), 9.0, dtype=np.float32)
    mixer.render(out, 480)
    assert not out.any()
    mixer.play_clip(np.full(480, 0.25, dtype=np.float32))
    mixer.play_cue(np.full(100, 0.5, dtype=np.float32))
    mixer.render(out, 480)
    assert (out[:100, 0] == 0.75).all() and (out[100:, 0] == 0.25).all()
    assert mixer.clips_idle
    mixer.render(out, 480)
    assert not out.any()


def test_mixer_clip_queue_semantics_match_gate() -> None:
    mixer = HeadphoneMixer()
    assert mixer.play_clip(np.zeros(10, dtype=np.float32))
    assert mixer.play_clip(np.zeros(10, dtype=np.float32))
    assert not mixer.play_clip(np.zeros(10, dtype=np.float32))


def test_mixer_cue_longer_than_a_block_and_slots() -> None:
    mixer = HeadphoneMixer()
    assert mixer.play_cue(np.full(700, 0.1, dtype=np.float32))
    out = np.zeros((480, 1), dtype=np.float32)
    mixer.render(out, 480)
    mixer.render(out, 480)
    assert (out[:220, 0] == np.float32(0.1)).all() and not out[220:].any()
    for _ in range(4):
        assert mixer.play_cue(np.full(10, 0.1, dtype=np.float32))
    assert not mixer.play_cue(np.full(10, 0.1, dtype=np.float32))
