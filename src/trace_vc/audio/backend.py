"""The only file touching sounddevice: the StreamBackend protocol and its WASAPI implementation."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from trace_vc.core.roles import DeviceRole

SAMPLE_RATE = 48000
BLOCK_FRAMES = 480
START_ATTEMPTS = 2
START_RETRY_S = 0.2

FloatArray = npt.NDArray[np.float32]
StreamCallback = Callable[[FloatArray, int], None]  # (indata or outdata of shape (frames, 1), frames)


@dataclass(frozen=True)
class DeviceInfo:
    index: int
    name: str
    host_api: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float


class StreamHandle(Protocol):
    def close(self) -> None: ...

    def active(self) -> bool: ...


class StreamBackend(Protocol):
    def list_devices(self) -> list[DeviceInfo]: ...

    def default_input(self) -> DeviceInfo | None: ...

    def default_output(self) -> DeviceInfo | None: ...

    def open_stream(self, role: DeviceRole, endpoint: DeviceInfo, callback: StreamCallback) -> StreamHandle:
        """Open one 48 kHz, 480-frame, float32 mono stream. REAL_MIC is an input, the others are outputs."""
        ...


class _SdStream:
    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def close(self) -> None:
        self._stream.stop()
        self._stream.close()

    def active(self) -> bool:
        return bool(self._stream.active)


class SoundDeviceBackend:
    """WASAPI shared mode through sounddevice. The library is imported lazily."""

    def __init__(self, thread_setup: Callable[[], None] | None = None) -> None:
        """`thread_setup` runs once on every thread that opens a stream. PortAudio's WASAPI start fails
        (PaErrorCode -9999) on a thread that has not initialised COM, so the app passes a COM initialiser."""
        self._sd: Any = None
        self._thread_setup = thread_setup
        self._seen = threading.local()

    def _prepare_thread(self) -> None:
        if self._thread_setup is not None and not getattr(self._seen, "ready", False):
            self._thread_setup()
            self._seen.ready = True

    def _lib(self) -> Any:
        if self._sd is None:
            import sounddevice

            self._sd = sounddevice
        return self._sd

    def list_devices(self) -> list[DeviceInfo]:
        sd = self._lib()
        apis = [str(a["name"]) for a in sd.query_hostapis()]
        return [
            DeviceInfo(
                index=i,
                name=str(d["name"]),
                host_api=apis[int(d["hostapi"])],
                max_input_channels=int(d["max_input_channels"]),
                max_output_channels=int(d["max_output_channels"]),
                default_samplerate=float(d["default_samplerate"]),
            )
            for i, d in enumerate(sd.query_devices())
        ]

    def _default(self, key: str) -> DeviceInfo | None:
        sd = self._lib()
        apis = sd.query_hostapis()
        wasapi = next((a for a in apis if "WASAPI" in str(a["name"])), None)
        if wasapi is None or int(wasapi[key]) < 0:
            return None
        wanted = int(wasapi[key])
        return next((d for d in self.list_devices() if d.index == wanted), None)

    def default_input(self) -> DeviceInfo | None:
        return self._default("default_input_device")

    def default_output(self) -> DeviceInfo | None:
        return self._default("default_output_device")

    def open_stream(self, role: DeviceRole, endpoint: DeviceInfo, callback: StreamCallback) -> StreamHandle:
        sd = self._lib()
        self._prepare_thread()

        def adapter(data: FloatArray, frames: int, time_info: Any, status: Any) -> None:
            callback(data, frames)

        extra = sd.WasapiSettings(auto_convert=True) if "WASAPI" in endpoint.host_api else None
        common: dict[str, Any] = {
            "device": endpoint.index,
            "samplerate": SAMPLE_RATE,
            "blocksize": BLOCK_FRAMES,
            "channels": 1,
            "dtype": "float32",
            "callback": adapter,
            "extra_settings": extra,
        }
        for attempt in range(START_ATTEMPTS):
            stream = sd.InputStream(**common) if role is DeviceRole.REAL_MIC else sd.OutputStream(**common)
            try:
                stream.start()
            except sd.PortAudioError:
                stream.close()  # a stream that failed to start still holds the endpoint
                if attempt == START_ATTEMPTS - 1:
                    raise
                time.sleep(START_RETRY_S)
            else:
                return _SdStream(stream)
        raise AssertionError("unreachable")
