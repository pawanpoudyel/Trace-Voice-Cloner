"""Run the real app with a WavMic, silent headphones, and only the two WASAPI cable streams."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
from cable_rig import BLOCK_S, Capture, FloatArray, cable_capture_endpoint

from fakes.wav_mic import WavMic
from trace_vc.app.single_instance import init_com_on_this_thread
from trace_vc.app.wiring import App, build
from trace_vc.audio import devices
from trace_vc.audio.backend import (
    BLOCK_FRAMES,
    SAMPLE_RATE,
    DeviceInfo,
    SoundDeviceBackend,
    StreamCallback,
    StreamHandle,
)
from trace_vc.audio.null_backend import NullBackend
from trace_vc.core.ports import Clock
from trace_vc.core.roles import DeviceRole
from trace_vc.core.types import Chord, ClonedClip, Gain, Preset
from trace_vc.hotkey.rawinput import EdgeSink, GateCloser, HotkeyListener
from trace_vc.ui.bridge import AddVoice, SetPreset
from trace_vc.ui.headless import HeadlessUi

VK_F9 = 0x78


class WallClock:
    def now(self) -> float:
        return time.monotonic()


class TestHotkey(HotkeyListener):
    physically_down = False
    up_polls = 0

    def run(self) -> None:
        """Tests call the actual edge handler directly."""

    def is_physically_down(self, vks: Sequence[int]) -> bool:
        down = self.physically_down
        if not down:
            self.up_polls += 1
        return down


class CableBackend(NullBackend):
    """Only the explicit WASAPI cable endpoints ever reach SoundDeviceBackend."""

    def __init__(self, backend: SoundDeviceBackend, virtual_mic: DeviceInfo, source: WavMic) -> None:
        self._backend = backend
        self._virtual_mic = virtual_mic
        self._source = source
        self._fake_callbacks: dict[DeviceRole, StreamCallback] = {}
        self._real_mic_buf = np.zeros((BLOCK_FRAMES, 1), dtype=np.float32)
        self._headphones_buf = np.zeros_like(self._real_mic_buf)
        self.rendered = Capture()
        self.headphones: Capture | None = None
        self.probe: FloatArray | None = None
        self.probe_index: int | None = None

    def list_devices(self) -> list[DeviceInfo]:
        non_cable = [endpoint for endpoint in super().list_devices() if not devices.is_cable_render(endpoint)]
        return [*non_cable, self._virtual_mic]

    def open_stream(self, role: DeviceRole, endpoint: DeviceInfo, callback: StreamCallback) -> StreamHandle:
        if role is DeviceRole.REAL_MIC or role is DeviceRole.HEADPHONES:
            assert endpoint == (
                self.default_input() if role is DeviceRole.REAL_MIC else self.default_output()
            )
            self._fake_callbacks[role] = callback
            return super().open_stream(role, endpoint, callback)
        assert endpoint == self._virtual_mic
        assert devices.is_cable_render(endpoint) and devices.PREFERRED_HOST_API in endpoint.host_api

        def feed_and_render(outdata: FloatArray, frames: int) -> None:
            block = len(self.rendered.blocks)
            probe = self.probe
            if probe is not None:
                self.probe = None
                self.probe_index = block * BLOCK_FRAMES
            self._real_mic_buf[:, 0] = self._source(block, frames) if probe is None else probe
            self._fake_callbacks[DeviceRole.REAL_MIC](self._real_mic_buf, frames)
            callback(outdata, frames)
            self.rendered.callback(outdata, frames)
            # Drain the real mixer so the controller observes playback completion on both paths.
            self._fake_callbacks[DeviceRole.HEADPHONES](self._headphones_buf, frames)
            if self.headphones is not None:
                self.headphones.callback(self._headphones_buf, frames)

        return self._backend.open_stream(role, endpoint, feed_and_render)


@dataclass(frozen=True)
class Recording:
    origin: float
    samples: FloatArray

    @classmethod
    def snapshot(cls, capture: Capture, origin_adjustment_s: float = 0.0) -> Recording:
        count = len(capture.blocks)
        assert count, "cable callback delivered no samples"
        # The callback appends the stamp first, then the block. Read only complete pairs.
        complete = Capture(capture.stamps[:count], capture.blocks[:count])
        return cls(complete.origin() + origin_adjustment_s, complete.samples())

    def index(self, stamp: float) -> int:
        return round((stamp - self.origin) * SAMPLE_RATE)

    def at(self, index: int) -> float:
        return self.origin + index / SAMPLE_RATE


def match_start(samples: FloatArray, template: FloatArray, lo: int, hi: int) -> int:
    """Find a short non-silent signature and require a strong normalized correlation."""
    lo, hi = max(lo, 0), min(hi, len(samples) - len(template))
    assert lo <= hi, "capture does not cover the search window"
    window = samples[lo : hi + len(template)]
    peaks = np.correlate(window, template, mode="valid")
    energy = np.cumsum(np.pad(window**2, (1, 0)), dtype=np.float64)
    norm = np.sqrt(energy[len(template) :] - energy[: -len(template)]) * np.linalg.norm(template)
    # A louder, unrelated speech peak must not win the search.
    normalized = np.divide(peaks, norm, out=np.zeros_like(norm), where=norm > 1e-6)
    start = lo + int(np.argmax(normalized))
    correlation = float(normalized[start - lo])
    assert correlation >= 0.95, f"cable waveform match {correlation:.3f}"
    return start


def wait_for(condition: Callable[[], bool], what: str, timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.01)


def wait_until(stamp: float) -> None:
    while (remaining := stamp - time.perf_counter()) > 0:
        time.sleep(min(remaining, 0.02))


@dataclass
class EndToEnd:
    app: App
    hotkey: TestHotkey
    ui: HeadlessUi
    backend: CableBackend
    capture: Capture
    clips: list[FloatArray]
    gate_opens: list[tuple[float, int]]
    silence_start: int = 0

    def press(self) -> float:
        self.hotkey.physically_down = True
        pressed = time.perf_counter()
        self.hotkey.handle_key(VK_F9, True)
        # One render callback may have begun before the hotkey closed the gate.
        self.silence_start = (len(self.backend.rendered.blocks) + 1) * BLOCK_FRAMES
        return pressed

    def release(self) -> float:
        stamp = time.perf_counter()
        self.hotkey.handle_key(VK_F9, False)
        self.hotkey.physically_down = False
        return stamp

    def calibrate_route(self) -> tuple[float, float]:
        """Measure sample transit time and gain using an idle passthrough burst."""
        probe = np.random.default_rng(12).uniform(-0.1, 0.1, BLOCK_FRAMES).astype(np.float32)
        self.backend.probe_index = None
        self.backend.probe = probe
        wait_for(lambda: self.backend.probe_index is not None, "calibration burst")
        probe_index = self.backend.probe_index
        assert probe_index is not None
        wait_until(time.perf_counter() + 0.3)
        rendered = Recording.snapshot(self.backend.rendered, BLOCK_S)
        received = Recording.snapshot(self.capture)
        sent = match_start(rendered.samples, probe, probe_index, probe_index + BLOCK_FRAMES)
        send_time = rendered.at(sent)
        arrived = match_start(
            received.samples, probe, received.index(send_time), received.index(send_time + 0.25)
        )
        route = received.at(arrived) - send_time
        observed = received.samples[arrived : arrived + len(probe)]
        gain = float(np.dot(observed, probe) / np.dot(probe, probe))
        assert 0 < route < 0.25 and gain > 0
        return route, gain


@contextmanager
def run_app(
    data_root: Path,
    models_dir: Path,
    source: WavMic,
    target_ref: Path,
    preset: Preset,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[EndToEnd]:
    sound = SoundDeviceBackend(thread_setup=init_com_on_this_thread)
    virtual_mic = devices.find(sound, DeviceRole.VIRTUAL_MIC)
    if virtual_mic is None or not devices.cable_present(sound):
        pytest.skip("VB-Cable not installed")
    capture_endpoint = cable_capture_endpoint(sound)
    backend = CableBackend(sound, virtual_mic, source)
    capture = Capture()

    def hotkey_factory(chord: Chord, gate: GateCloser, events_put: EdgeSink, clock: Clock) -> TestHotkey:
        return TestHotkey(chord, gate, events_put, clock)

    app = build(
        engine_name="seed_vc",
        backend=backend,
        hotkey_factory=hotkey_factory,
        clock=WallClock(),
        ui_factory=lambda _, bridge, command: HeadlessUi(bridge, command),
        data_root=data_root,
        models_dir=models_dir,
    )
    assert app.engine_name == "seed_vc"
    assert isinstance(app.hotkey, TestHotkey)
    assert isinstance(app.ui, HeadlessUi)
    rig = EndToEnd(app, app.hotkey, app.ui, backend, capture, [], [])
    enqueue_clip = app.audio.enqueue_clip
    open_gate = app.audio.open_gate

    def remember_clip(clip: ClonedClip, virtual_mic_gain: Gain, headphones_gain: Gain) -> None:
        enqueue_clip(clip, virtual_mic_gain, headphones_gain)
        rig.clips.append(clip.samples * np.float32(virtual_mic_gain))

    def remember_reopen(expected_generation: int | None = None) -> None:
        completed_samples = len(backend.rendered.blocks) * BLOCK_FRAMES
        open_gate(expected_generation)
        if app.audio.gate.passing_through:
            rig.gate_opens.append((time.perf_counter(), completed_samples))

    monkeypatch.setattr(app.audio, "enqueue_clip", remember_clip)
    monkeypatch.setattr(app.audio, "open_gate", remember_reopen)
    # The capture endpoint was selected by cable_capture_endpoint, never from the system default.
    capture_stream = sound.open_stream(DeviceRole.REAL_MIC, capture_endpoint, capture.callback)
    try:
        app.start(drive_controller=True)
        stats = app.audio.stats()
        assert stats.virtual_mic_open and stats.real_mic_open and stats.headphones_open, stats.messages
        wait_for(lambda: rig.ui.status == "Ready", "Seed-VC engine to load", timeout_s=30)
        app.controller.command(SetPreset(preset))
        app.controller.command(AddVoice("Target", target_ref))

        def voice_added() -> bool:
            rig.ui.pump()
            return rig.ui.selected_voice is not None or bool(rig.ui.errors)

        wait_for(voice_added, "target voice")
        assert rig.ui.selected_voice is not None, rig.ui.errors
        assert app.controller.settings.preset is preset
        yield rig
        assert app.audio.stats().clips_dropped == 0
    finally:
        try:
            assert app.shutdown() == []
        finally:
            capture_stream.close()
