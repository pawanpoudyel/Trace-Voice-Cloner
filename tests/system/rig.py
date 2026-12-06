"""System-test rig: `wiring.build` with FakeBackend, a FakeKeyboard-driven listener, FakeClock, HeadlessUi."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

from fakes.backend import FakeBackend
from fakes.clock import FakeClock
from fakes.keyboard import FakeKeyboard
from trace_vc.app.wiring import App, build
from trace_vc.audio.backend import SAMPLE_RATE
from trace_vc.core.ports import Clock
from trace_vc.core.roles import DeviceRole
from trace_vc.core.types import Chord, Hz, Mono, Preset, Take, VoiceId
from trace_vc.hotkey.rawinput import EdgeSink, GateCloser, HotkeyListener
from trace_vc.infer.engines.base import register
from trace_vc.ui.bridge import Command, UiBridge, UiContext
from trace_vc.ui.headless import HeadlessUi

FloatArray = npt.NDArray[np.float32]
F9 = 0x78
MIC_VALUE = 0.2  # constant real-mic signal; a clip is the same value times its gain, so gains tell them apart
BLOCKS_PER_SECOND = SAMPLE_RATE // 480


class QuietListener(HotkeyListener):
    """The real handler and gate protocol; no Win32 window; `is_physically_down` follows the FakeKeyboard."""

    def __init__(self, chord: Chord, gate: GateCloser, events_put: EdgeSink, clock: Clock) -> None:
        super().__init__(chord, gate, events_put, clock)
        self.keyboard: FakeKeyboard | None = None
        self._quit = threading.Event()

    def run(self) -> None:
        self._quit.wait()

    def stop(self) -> None:
        self._quit.set()

    def is_physically_down(self, vks: Sequence[int]) -> bool:
        return self.keyboard is not None and all(vk in self.keyboard.held for vk in vks)


class GatedEngine:
    """Identity engine whose `convert` blocks until the test sets RELEASE (to hold a take in CONVERTING)."""

    name = "gated"
    RELEASE = threading.Event()

    def __init__(self, models_dir: Path | None = None) -> None:
        self.model_rate = Hz(SAMPLE_RATE)

    def load(self) -> None:
        pass

    def prepare_voice(self, voice_id: VoiceId, reference: Mono, rate: Hz) -> None:
        pass

    def convert(self, take: Mono, rate: Hz, voice_id: VoiceId, preset: Preset, params: object = None) -> Mono:
        self.RELEASE.wait(timeout=10.0)
        return np.array(take, dtype=np.float32)

    def unload(self) -> None:
        pass


register("gated")(GatedEngine)


@dataclass
class Rig:
    app: App
    backend: FakeBackend
    clock: FakeClock
    keyboard: FakeKeyboard
    ui: HeadlessUi

    def command(self, command: Command) -> None:
        self.app.controller.command(command)
        self.app.pump()

    def blocks(self, n: int, pump_every: int = 5) -> None:
        done = 0
        while done < n:
            chunk = min(pump_every, n - done)
            self.backend.step(chunk)
            self.app.pump()
            done += chunk

    def seconds(self, s: float) -> None:
        self.blocks(round(s * BLOCKS_PER_SECOND))

    def play_out(self, max_s: float = 60.0) -> None:
        """Step blocks until the status is Ready again (the gate reopens only in the pump after a block)."""
        for _ in range(round(max_s * BLOCKS_PER_SECOND / 5)):
            self.blocks(5)
            if self.ui.status == "Ready":
                return
        raise AssertionError(f"never Ready; status {self.ui.status!r}")

    def settle(self, predicate: Callable[[], bool], timeout_s: float = 10.0) -> None:
        """Pump the controller until `predicate` holds (the worker thread runs in real time)."""
        deadline = time.monotonic() + timeout_s
        while True:
            self.app.pump()
            if predicate():
                return
            assert time.monotonic() < deadline, f"timed out; last status {self.ui.status!r}"
            time.sleep(0.002)

    def wait_status(self, text: str) -> None:
        self.settle(lambda: self.ui.status == text)

    def press(self) -> None:
        self.keyboard.press([F9])
        self.app.pump()

    def release(self) -> None:
        self.keyboard.release([F9])
        self.app.pump()

    def virtual_mic(self) -> FloatArray:
        return self.backend.received_concat(DeviceRole.VIRTUAL_MIC)

    def headphones(self) -> FloatArray:
        return self.backend.received_concat(DeviceRole.HEADPHONES)

    def shutdown(self) -> list[str]:
        return self.app.shutdown(timeout_s=5.0)


def make_rig(
    data_root: Path,
    engine: str = "identity",
    source_value: float = MIC_VALUE,
    source: Callable[[int, int], FloatArray] | None = None,
    with_cable: bool = True,
    start: bool = True,
    wait_ready: bool = True,
) -> Rig:
    clock = FakeClock()
    value = np.float32(source_value)
    backend = FakeBackend(
        clock,
        source or (lambda block, frames: np.full(frames, value, dtype=np.float32)),
        with_cable=with_cable,
    )
    holder: list[HeadlessUi] = []
    listeners: list[QuietListener] = []

    def ui_factory(context: UiContext, bridge: UiBridge, commands: Callable[[Command], None]) -> object:
        ui = HeadlessUi(bridge, commands)
        holder.append(ui)
        return ui

    def hotkey_factory(chord: Chord, gate: GateCloser, put: EdgeSink, clk: Clock) -> QuietListener:
        listener = QuietListener(chord, gate, put, clk)
        listeners.append(listener)
        return listener

    app = build(
        engine_name=engine,
        backend=backend,
        hotkey_factory=hotkey_factory,
        clock=clock,
        ui_factory=ui_factory,
        data_root=data_root,
    )
    keyboard = FakeKeyboard(listeners[0])
    listeners[0].keyboard = keyboard
    rig = Rig(app, backend, clock, keyboard, holder[0])
    if start:
        try:
            app.start(drive_controller=False)
            if wait_ready:
                rig.wait_status("Ready")
        except BaseException:
            app.shutdown(timeout_s=5.0)  # a failed setup must not leak the app's threads (I6)
            raise
    return rig


def remember_takes(rig: Rig) -> list[Take]:
    """Wrap `end_take` so a test can check that each take is zero-filled after conversion (I3)."""
    takes: list[Take] = []
    original = rig.app.audio.end_take

    def spy() -> Take:
        take = original()
        takes.append(take)
        return take

    rig.app.audio.end_take = spy  # type: ignore[method-assign]
    return takes
