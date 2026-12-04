"""NullBackend: silent in-memory StreamBackend (fake virtual mic, real mic, headphones) for --fake-audio.


Streams never call their callbacks and own no threads; it never touches a real audio device.
"""

from __future__ import annotations

from trace_vc.audio.backend import DeviceInfo, StreamCallback, StreamHandle
from trace_vc.core.roles import VB_CABLE_RENDER_NAME, DeviceRole

_FAKE_REAL_MIC = DeviceInfo(0, "Fake Microphone", "Windows WASAPI", 1, 0, 48000.0)
_FAKE_CABLE = DeviceInfo(1, VB_CABLE_RENDER_NAME, "Windows WASAPI", 0, 2, 48000.0)
_FAKE_HEADPHONES = DeviceInfo(2, "Fake Headphones", "Windows WASAPI", 0, 2, 48000.0)


class _NullStream:
    def __init__(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False

    def active(self) -> bool:
        return self._open


class NullBackend:
    def list_devices(self) -> list[DeviceInfo]:
        return [_FAKE_REAL_MIC, _FAKE_CABLE, _FAKE_HEADPHONES]

    def default_input(self) -> DeviceInfo | None:
        return _FAKE_REAL_MIC

    def default_output(self) -> DeviceInfo | None:
        return _FAKE_HEADPHONES

    def open_stream(self, role: DeviceRole, endpoint: DeviceInfo, callback: StreamCallback) -> StreamHandle:
        return _NullStream()
