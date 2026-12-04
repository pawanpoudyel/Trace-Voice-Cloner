"""FakeBackend: a StreamBackend whose `step(n)` drives the REAL tap, gate and mixer callbacks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from fakes.clock import FakeClock
from trace_vc.audio.backend import BLOCK_FRAMES, DeviceInfo, StreamCallback, StreamHandle
from trace_vc.core.roles import DeviceRole

FloatArray = npt.NDArray[np.float32]
HOST_API = "Windows WASAPI"
SENTINEL = 9.0  # output buffers are pre-filled with this so a callback that skips samples is caught


@dataclass(frozen=True)
class VirtualMicBlock:
    samples: FloatArray
    generation_before: int
    opened_before: int


class _FakeStream:
    def __init__(self, backend: FakeBackend, role: DeviceRole) -> None:
        self._backend = backend
        self._role = role
        self.alive = True

    def close(self) -> None:
        self._backend.callbacks.pop(self._role, None)
        self.alive = False

    def active(self) -> bool:
        return self.alive


class FakeBackend:
    def __init__(
        self,
        clock: FakeClock,
        real_mic_source: Callable[[int, int], FloatArray] | None = None,
        with_cable: bool = True,
        probe: Callable[[], tuple[int, int]] | None = None,
    ) -> None:
        self.clock = clock
        self.source = real_mic_source or (lambda block, frames: np.zeros(frames, dtype=np.float32))
        self.with_cable = with_cable
        self.probe = (
            probe  # returns (gate generation, number of gate opens logged) before each virtual-mic block
        )
        self.callbacks: dict[DeviceRole, StreamCallback] = {}
        self.headphones_names = ["Headphones (Fake)"]  # real outputs; the first is the Windows default
        self.opened: dict[DeviceRole, DeviceInfo] = {}  # the endpoint each role was last opened on
        self.blocks_done = 0
        self.received: dict[DeviceRole, list[FloatArray]] = {r: [] for r in DeviceRole}
        self.virtual_mic_blocks: list[VirtualMicBlock] = []
        self._indata = np.zeros((BLOCK_FRAMES, 1), dtype=np.float32)
        self._out = np.zeros((BLOCK_FRAMES, 1), dtype=np.float32)

    def list_devices(self) -> list[DeviceInfo]:
        devices = [DeviceInfo(0, "Microphone (Fake Real Mic)", HOST_API, 1, 0, 48000.0)]
        devices += [
            DeviceInfo(10 + i, name, HOST_API, 0, 2, 48000.0) for i, name in enumerate(self.headphones_names)
        ]
        if self.with_cable:
            devices.append(DeviceInfo(2, "CABLE Input (VB-Audio Virtual Cable)", HOST_API, 0, 2, 48000.0))
            devices.append(DeviceInfo(3, "CABLE Output (VB-Audio Virtual Cable)", HOST_API, 2, 0, 48000.0))
        return devices

    def default_input(self) -> DeviceInfo | None:
        return self.list_devices()[0]

    def default_output(self) -> DeviceInfo | None:
        return self.list_devices()[1] if self.headphones_names else None

    def open_stream(self, role: DeviceRole, endpoint: DeviceInfo, callback: StreamCallback) -> StreamHandle:
        self.callbacks[role] = callback
        self.opened[role] = endpoint
        return _FakeStream(self, role)

    def step(self, n_blocks: int = 1) -> None:
        for _ in range(n_blocks):
            self._one_block()

    def _one_block(self) -> None:
        mic = self.callbacks.get(DeviceRole.REAL_MIC)
        if mic is not None:
            self._indata[:, 0] = self.source(self.blocks_done, BLOCK_FRAMES)
            mic(self._indata, BLOCK_FRAMES)
        virtual = self.callbacks.get(DeviceRole.VIRTUAL_MIC)
        if virtual is not None:
            before = self.probe() if self.probe else (0, 0)
            self._out.fill(SENTINEL)
            virtual(self._out, BLOCK_FRAMES)
            block = self._out[:, 0].copy()
            self.received[DeviceRole.VIRTUAL_MIC].append(block)
            self.virtual_mic_blocks.append(VirtualMicBlock(block, before[0], before[1]))
        phones = self.callbacks.get(DeviceRole.HEADPHONES)
        if phones is not None:
            self._out.fill(SENTINEL)
            phones(self._out, BLOCK_FRAMES)
            self.received[DeviceRole.HEADPHONES].append(self._out[:, 0].copy())
        self.blocks_done += 1
        self.clock.advance(BLOCK_FRAMES / 48000.0)

    def received_concat(self, role: DeviceRole) -> FloatArray:
        blocks = self.received[role]
        return np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)
