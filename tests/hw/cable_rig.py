"""Shared rig for the VB-Cable hardware tests: real tap/ring/gate on a real CABLE Input stream, captured from CABLE Output.

The feed is synchronous: the CABLE Input stream callback first hands one WavMic block to the real
`RealMicTap.capture`, then calls the real `VirtualMicGate.render`. Nothing here opens the headphones.
Timing uses `time.perf_counter` stamps of the stream callbacks (one origin per stream, median-fitted).
"""

# ruff: noqa: E501
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from fakes.wav_mic import WavMic
from trace_vc.audio import devices
from trace_vc.audio.backend import BLOCK_FRAMES, SAMPLE_RATE, DeviceInfo, SoundDeviceBackend, StreamHandle
from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.mic import RealMicTap
from trace_vc.audio.rt.ring import Ring
from trace_vc.core.roles import DeviceRole

FloatArray = npt.NDArray[np.float32]
BLOCK_S = BLOCK_FRAMES / SAMPLE_RATE


def cable_capture_endpoint(backend: SoundDeviceBackend) -> DeviceInfo:
    found = [
        d
        for d in backend.list_devices()
        if devices.is_cable_capture(d) and d.max_input_channels > 0 and "WASAPI" in d.host_api
    ]
    assert len(found) == 1, found
    return found[0]


def tone(freq: float, seconds: float, amp: float = 0.5) -> FloatArray:
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    wave: FloatArray = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return wave


@dataclass
class Capture:
    """Everything the CABLE Output stream delivered, with arrival stamps."""

    stamps: list[float] = field(default_factory=list)
    blocks: list[FloatArray] = field(default_factory=list)

    def callback(self, indata: FloatArray, frames: int) -> None:
        self.stamps.append(time.perf_counter())
        self.blocks.append(indata[:frames, 0].copy())

    def samples(self, since: int = 0) -> FloatArray:
        return np.concatenate(self.blocks[since:]) if self.blocks[since:] else np.zeros(0, np.float32)

    def origin(self) -> float:
        """perf_counter time of capture sample 0 (median fit of block-end arrival stamps)."""
        ends = np.cumsum([len(b) for b in self.blocks]) / SAMPLE_RATE
        return float(np.median(np.asarray(self.stamps) - ends))


class Rig:
    """Real tap -> ring -> gate.render on CABLE Input, driven by a WavMic, with CABLE Output captured."""

    def __init__(self, backend: SoundDeviceBackend, source: WavMic, bare: bool = False) -> None:
        self.bare = bare  # baseline: write the source straight to the stream, no tap/ring/gate
        self.passing: list[bool] = []
        self.backend = backend
        self.ring = Ring()
        self.gate = VirtualMicGate(self.ring)
        self.tap = RealMicTap(self.ring, self.gate)
        self.source = source
        self.capture = Capture()
        self.out_stamps: list[float] = []
        self._block = 0
        self._indata = np.zeros((BLOCK_FRAMES, 1), dtype=np.float32)
        self._streams: list[StreamHandle] = []
        self.lock = threading.Lock()

    def _feed_and_render(self, outdata: FloatArray, frames: int) -> None:
        self.out_stamps.append(time.perf_counter())
        self._indata[:, 0] = self.source(self._block, frames)
        self._block += 1
        if self.bare:
            outdata[:frames, 0] = self._indata[:frames, 0]
            return
        self.passing.append(self.gate.passing_through)
        self.tap.capture(self._indata, frames)
        self.gate.render(outdata, frames)

    def start(self, open_gate: bool = True) -> None:
        if open_gate:
            self.gate.open(self.gate.generation)
        cap = cable_capture_endpoint(self.backend)
        self._streams.append(self.backend.open_stream(DeviceRole.REAL_MIC, cap, self.capture.callback))
        time.sleep(0.5)  # let the capture settle before the first output block
        endpoint = devices.find(self.backend, DeviceRole.VIRTUAL_MIC)
        assert endpoint is not None and endpoint.name.startswith("CABLE Input")
        self._streams.append(
            self.backend.open_stream(DeviceRole.VIRTUAL_MIC, endpoint, self._feed_and_render)
        )

    def capture_only_start(self) -> None:
        """Capture CABLE Output without opening any output stream (another process plays)."""
        cap = cable_capture_endpoint(self.backend)
        self._streams.append(self.backend.open_stream(DeviceRole.REAL_MIC, cap, self.capture.callback))

    def stop(self) -> None:
        for stream in reversed(self._streams):
            stream.close()
        self._streams.clear()

    def out_origin(self) -> float:
        """perf_counter time at which output sample 0 was handed to the stream (median fit of callback starts)."""
        idx = np.arange(len(self.out_stamps)) * BLOCK_S
        return float(np.median(np.asarray(self.out_stamps) - idx))


def find_bursts(samples: FloatArray, template: FloatArray, min_gap_s: float = 0.2) -> list[int]:
    """Sample indices where `template` best matches, strongest first, suppressing neighbours."""
    corr = np.abs(np.correlate(samples, template, mode="valid"))
    if len(corr) == 0:
        return []
    floor = 0.5 * float(corr.max())
    order = np.argsort(corr)[::-1]
    picked: list[int] = []
    gap = int(min_gap_s * SAMPLE_RATE)
    for i in order:
        if corr[i] < floor:
            break
        if all(abs(int(i) - p) > gap for p in picked):
            picked.append(int(i))
    return sorted(picked)
