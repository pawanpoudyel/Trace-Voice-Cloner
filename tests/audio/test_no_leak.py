"""I1 no-leak property: the real-mic marker never reaches the virtual mic from a press until reopen."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import numpy as np
import numpy.typing as npt
from controller_helper import MiniController, make_clip
from hypothesis import given
from hypothesis import strategies as st

from fakes.backend import FakeBackend
from fakes.clock import FakeClock
from fakes.keyboard import FakeKeyboard
from trace_vc.audio.engine import AudioEngine
from trace_vc.core.session import (
    ConversionDone,
    ConversionFailed,
    EngineReady,
    MicLost,
    MicRestored,
    Tick,
)
from trace_vc.core.types import Chord, ClonedClip
from trace_vc.hotkey.rawinput import HotkeyListener

FloatArray = npt.NDArray[np.float32]

MARKER = np.float32(0.123)
CHORD = (0x11, 0x78)  # Ctrl+F9, exercises a two-key chord
LEFT_CTRL = 0xA2


def _marker_mic(block: int, frames: int) -> FloatArray:
    return np.full(frames, MARKER, dtype=np.float32)


class Rig:
    def __init__(self, auto_convert: bool = False, with_probe: bool = False) -> None:
        self.clock = FakeClock()
        self.backend = FakeBackend(self.clock, _marker_mic)
        self.engine = AudioEngine(self.backend)
        self.engine.start(None)
        self.controller = MiniController(self.engine, self.clock, auto_convert)
        self.listener = HotkeyListener(Chord(CHORD), self.engine.gate, self.controller.put, self.clock)
        self.keyboard = FakeKeyboard(self.listener)
        if with_probe:
            self.backend.probe = lambda: (self.engine.gate.generation, len(self.controller.opened_log))

    def press(self) -> None:
        self.keyboard.press([LEFT_CTRL, 0x78])
        self.controller.open_ok = False

    def release(self) -> None:
        self.keyboard.release([LEFT_CTRL, 0x78])


ACTIONS = st.sampled_from(
    [
        "press",
        "release",
        "step",
        "step",
        "process",
        "process",
        "tick",
        "advance",
        "longadvance",
        "done",
        "failed",
        "miclost",
        "micback",
        "ready",
        "queue",
    ]
)


@given(st.lists(ACTIONS, max_size=90), st.booleans())
def test_marker_never_leaks_between_press_and_reopen(actions: list[str], auto_convert: bool) -> None:
    rig = Rig(auto_convert)
    ctl, backend = rig.controller, rig.backend
    ctl.put(EngineReady())
    ctl.process()
    for action in actions:
        if action == "press":
            rig.press()
        elif action == "release":
            rig.release()
        elif action == "step":
            seen = len(backend.virtual_mic_blocks)
            was_open = ctl.open_ok
            backend.step(3)
            if not was_open:
                for block in backend.virtual_mic_blocks[seen:]:
                    assert not (block.samples == MARKER).any(), "real-mic marker reached the virtual mic"
        elif action == "process":
            ctl.process()
        elif action == "tick":
            ctl.put(Tick(rig.clock.now()))
        elif action == "advance":
            rig.clock.advance(0.2)
        elif action == "longadvance":
            rig.clock.advance(31.0)
        elif action == "done":
            ctl.put(ConversionDone(_clip()))
        elif action == "failed":
            ctl.put(ConversionFailed("x"))
        elif action == "miclost":
            ctl.put(MicLost())
        elif action == "micback":
            ctl.put(MicRestored())
        elif action == "ready":
            ctl.put(EngineReady())
        elif action == "queue":
            ctl.put(ConversionDone(_clip()))
            ctl.put(ConversionDone(_clip()))


def _clip() -> ClonedClip:
    return make_clip()


def test_stale_open_after_unprocessed_press_does_not_leak() -> None:
    """The race the generation protocol fixes: press is queued, controller opens from older state."""
    rig = Rig()
    ctl, backend = rig.controller, rig.backend
    ctl.put(EngineReady())
    ctl.process()
    backend.step(2)
    assert (backend.virtual_mic_blocks[-1].samples == MARKER).all()  # idle passthrough works
    rig.press()  # gate closed by the hotkey thread; KeyDown sits in the queue
    ctl.engine.open_gate()  # controller still thinks the key is up and emits OpenGate
    backend.step(3)
    assert not any((b.samples == MARKER).any() for b in backend.virtual_mic_blocks[2:])
    ctl.process()  # KeyDown handled
    backend.step(2)
    assert not any((b.samples == MARKER).any() for b in backend.virtual_mic_blocks[2:])
    rig.release()
    ctl.process()
    ctl.process()  # nothing queued: session returns to IDLE and reopens
    rig.clock.advance(1.0)
    ctl.put(Tick(rig.clock.now()))
    ctl.process()
    backend.step(2)


@contextmanager
def _fast_switching() -> Iterator[None]:
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)
    try:
        yield
    finally:
        sys.setswitchinterval(old)


def _spin_until(predicate: Callable[[], bool], seconds: float = 20.0) -> None:
    end = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        time.sleep(0)


def test_threaded_hotkey_vs_callbacks_vs_controller() -> None:
    rig = Rig(auto_convert=True, with_probe=True)
    ctl, backend, keyboard = rig.controller, rig.backend, rig.keyboard
    ctl.put(EngineReady())
    stop = threading.Event()
    errors: list[BaseException] = []

    def guarded(function: Callable[[], None]) -> Callable[[], None]:
        def run() -> None:
            try:
                function()
            except BaseException as exc:
                errors.append(exc)
                stop.set()

        return run

    def step_loop() -> None:
        while not stop.is_set():
            backend.step(1)

    def controller_loop() -> None:
        while not stop.is_set():
            ctl.put(Tick(rig.clock.now()))
            ctl.process()
            time.sleep(0)

    def wait_blocks(count: int) -> None:
        base = backend.blocks_done
        _spin_until(lambda: backend.blocks_done >= base + count or stop.is_set())

    def typist() -> None:
        for i in range(60):
            keyboard.press([LEFT_CTRL, 0x78])
            wait_blocks(3 + (i % 7) * 20)
            keyboard.release([LEFT_CTRL, 0x78])
            wait_blocks((i % 5) * 15)
        _spin_until(lambda: ctl.session.state.value == "idle" or stop.is_set())
        wait_blocks(20)
        stop.set()

    threads = [threading.Thread(target=guarded(f)) for f in (step_loop, controller_loop, typist)]
    with _fast_switching():
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
    assert not errors, errors
    assert not any(t.is_alive() for t in threads)

    blocks = backend.virtual_mic_blocks
    marker_blocks = 0
    for block in blocks:
        if (block.samples == MARKER).any():
            marker_blocks += 1
            allowed = ctl.opened_log[: block.opened_before]
            assert block.generation_before in allowed, (
                "marker after a press, before any reopen for that press"
            )
    assert marker_blocks > 0, "idle passthrough never observed"
    assert rig.engine.gate.generation == 60
