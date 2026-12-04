"""Realtime callbacks: p99 < 0.5 ms over 2000 blocks and zero retained allocations."""

from __future__ import annotations

import time
import tracemalloc
from collections.abc import Callable

import numpy as np

from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.headphones import HeadphoneMixer
from trace_vc.audio.rt.mic import RealMicTap
from trace_vc.audio.rt.ring import Ring

BLOCKS = 2000


class _Rig:
    def __init__(self) -> None:
        self.ring = Ring()
        self.gate = VirtualMicGate(self.ring)
        self.tap = RealMicTap(self.ring, self.gate)
        self.mixer = HeadphoneMixer()
        self.indata = np.full((480, 1), 0.123, dtype=np.float32)
        self.vm_out = np.zeros((480, 1), dtype=np.float32)
        self.hp_out = np.zeros((480, 1), dtype=np.float32)
        self.gate.open(0)
        self.tap.arm()
        self.gate.enqueue_clip(np.full(480 * 700, 0.5, dtype=np.float32))
        self.mixer.play_clip(np.full(480 * 700, 0.5, dtype=np.float32))
        self.mixer.play_cue(np.full(480 * 100, 0.1, dtype=np.float32))

    def one_block(self) -> None:
        self.tap.capture(self.indata, 480)
        self.gate.render(self.vm_out, 480)
        self.mixer.render(self.hp_out, 480)


def test_callbacks_p99_under_half_a_millisecond() -> None:
    rig = _Rig()
    for _ in range(50):
        rig.one_block()
    stamps: list[int] = []
    callbacks: tuple[Callable[[], None], ...] = (
        lambda: rig.tap.capture(rig.indata, 480),
        lambda: rig.gate.render(rig.vm_out, 480),
        lambda: rig.mixer.render(rig.hp_out, 480),
    )
    for _ in range(BLOCKS):
        for call in callbacks:
            start = time.perf_counter_ns()
            call()
            stamps.append(time.perf_counter_ns() - start)
    p99_ms = sorted(stamps)[int(len(stamps) * 0.99)] / 1e6
    assert p99_ms < 0.5, f"p99 {p99_ms:.3f} ms"


def test_callbacks_retain_no_allocations() -> None:
    rig = _Rig()
    for _ in range(100):
        rig.one_block()
    tracemalloc.start()
    try:
        before = tracemalloc.take_snapshot()
        for _ in range(BLOCKS):
            rig.one_block()
        after = tracemalloc.take_snapshot()
    finally:
        tracemalloc.stop()
    growth = [
        stat
        for stat in after.compare_to(before, "filename")
        if "audio" in stat.traceback[0].filename and "rt" in stat.traceback[0].filename
    ]
    assert sum(stat.size_diff for stat in growth) < 1024, growth
