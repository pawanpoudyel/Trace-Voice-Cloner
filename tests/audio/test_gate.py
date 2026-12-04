"""VirtualMicGate: generation race, closed means no passthrough, ring drained, clip queue."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.ring import Ring

FloatArray = npt.NDArray[np.float32]

MARK = np.float32(0.123)


def _setup() -> tuple[Ring, VirtualMicGate, FloatArray]:
    ring = Ring()
    return ring, VirtualMicGate(ring), np.zeros((480, 1), dtype=np.float32)


def _feed(ring: Ring) -> None:
    ring.write(np.full(480, MARK, dtype=np.float32))


def _has_mark(out: FloatArray) -> bool:
    return bool((out == MARK).any())


def test_starts_closed_and_open_passes() -> None:
    ring, gate, out = _setup()
    _feed(ring)
    gate.render(out, 480)
    assert not out.any()
    gate.open(gate.generation)
    _feed(ring)
    gate.render(out, 480)
    assert (out[:, 0] == MARK).all()


def test_closed_drains_ring() -> None:
    ring, gate, out = _setup()
    _feed(ring)
    gate.render(out, 480)
    assert ring.available == 0


def test_close_blocks_next_render_and_returns_increasing_generations() -> None:
    ring, gate, out = _setup()
    gate.open(0)
    assert gate.close() == 1
    assert gate.close() == 2
    _feed(ring)
    gate.render(out, 480)
    assert not _has_mark(out)


def test_late_open_with_stale_generation_cannot_reopen() -> None:
    """KeyDown closed the gate (gen 1) but the controller has not seen it yet and opens with gen 0."""
    ring, gate, out = _setup()
    gate.open(0)
    gen = gate.close()  # hotkey thread
    gate.open(0)  # controller acts on state from before the press
    _feed(ring)
    gate.render(out, 480)
    assert not _has_mark(out)
    # once the controller has processed the KeyDown (gen) and the key is up, a fresh open works
    gate.open(gen)
    _feed(ring)
    gate.render(out, 480)
    assert _has_mark(out)


def test_press_between_controller_read_and_open() -> None:
    ring, gate, out = _setup()
    seen = gate.generation  # controller samples the generation
    gate.close()  # press arrives
    gate.open(seen)
    _feed(ring)
    gate.render(out, 480)
    assert not _has_mark(out)


def test_close_from_controller_never_passes() -> None:
    ring, gate, out = _setup()
    gate.open(0)
    gate.close_from_controller()
    _feed(ring)
    gate.render(out, 480)
    assert not _has_mark(out)
    assert not gate.passing_through


def test_clip_plays_instead_of_passthrough_and_drains_ring() -> None:
    ring, gate, out = _setup()
    gate.open(0)
    assert gate.enqueue_clip(np.full(600, 0.5, dtype=np.float32))
    _feed(ring)
    gate.render(out, 480)
    assert (out[:, 0] == 0.5).all()
    assert ring.available == 0
    _feed(ring)
    gate.render(out, 480)  # 120 clip samples, then zeros (no passthrough mixed into the clip block)
    assert (out[:120, 0] == 0.5).all() and not out[120:].any()
    assert gate.clips_idle
    _feed(ring)
    gate.render(out, 480)  # clip over: passthrough resumes when open
    assert (out[:, 0] == MARK).all()


def test_queue_holds_two_clips_and_plays_back_to_back() -> None:
    _, gate, out = _setup()
    assert gate.enqueue_clip(np.full(480, 0.25, dtype=np.float32))
    assert gate.enqueue_clip(np.full(480, 0.5, dtype=np.float32))
    assert not gate.enqueue_clip(np.full(480, 0.75, dtype=np.float32))
    gate.render(out, 480)
    assert (out == 0.25).all()
    assert not gate.clips_idle
    gate.render(out, 480)
    assert (out == 0.5).all()
    assert gate.clips_idle


def test_clip_boundary_inside_a_block_is_gapless() -> None:
    _, gate, out = _setup()
    gate.enqueue_clip(np.full(200, 0.25, dtype=np.float32))
    gate.enqueue_clip(np.full(400, 0.5, dtype=np.float32))
    gate.render(out, 480)
    assert (out[:200, 0] == 0.25).all() and (out[200:, 0] == 0.5).all()


def test_zero_fill_clips_wipes_finished_buffers() -> None:
    _, gate, out = _setup()
    samples = np.full(480, 0.5, dtype=np.float32)
    gate.enqueue_clip(samples)
    gate.zero_fill_clips()
    assert samples.any()  # still playing: untouched
    gate.render(out, 480)
    gate.zero_fill_clips()
    assert not samples.any()
