"""AudioEngine: implements core.ports.AudioPort over a StreamBackend plus the realtime gate, tap and mixer."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from trace_vc.audio.backend import SAMPLE_RATE, DeviceInfo, StreamBackend, StreamHandle
from trace_vc.audio.cues import CUES
from trace_vc.audio.devices import cable_present, find
from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.headphones import HeadphoneMixer
from trace_vc.audio.rt.mic import RealMicTap
from trace_vc.audio.rt.ring import Ring
from trace_vc.core.roles import DeviceRole
from trace_vc.core.settings import HeadphonesRef, RealMicRef
from trace_vc.core.types import ClonedClip, CueKind, CueSound, Gain, Hz, Take

FloatArray = npt.NDArray[np.float32]


@dataclass(frozen=True)
class AudioStats:
    real_mic_open: bool
    virtual_mic_open: bool
    headphones_open: bool
    cable_present: bool
    real_mic_name: str | None
    headphones_name: str | None
    messages: tuple[str, ...]
    ring_underruns: int
    ring_overflows: int
    ring_trimmed: int
    clips_dropped: int
    take_armed: bool
    reopen_pending: bool


class AudioEngine:
    """Controller-thread API. The three stream callbacks are bound once and never change."""

    def __init__(self, backend: StreamBackend) -> None:
        self._backend = backend
        self._ring = Ring()
        self._gate = VirtualMicGate(self._ring)
        self._tap = RealMicTap(self._ring, self._gate)
        self._mixer = HeadphoneMixer()
        self._streams: dict[DeviceRole, StreamHandle] = {}
        self._messages: list[str] = []
        self._real_mic_name: str | None = None
        self._cable = False
        self._clips_dropped = 0
        self._noted_generation = 0
        self._pending_reopen = False
        self._pending_real_mic: RealMicRef | None = None
        self._headphones_ref: HeadphonesRef | None = None  # None = System default
        self._headphones_name: str | None = None

    # -- wiring access (app and tests)
    @property
    def gate(self) -> VirtualMicGate:
        return self._gate

    @property
    def noted_generation(self) -> int:
        return self._noted_generation

    def set_headphones(self, headphones: HeadphonesRef | None) -> None:
        """Choose the headphones for the next (re)open: a named output, or None for the System default."""
        self._headphones_ref = headphones

    # -- lifecycle
    def start(self, real_mic: RealMicRef | None) -> None:
        self._messages = []
        self._open_streams(real_mic)

    def stop(self) -> None:
        self._close_streams()
        self._gate.close_from_controller()
        self._gate.zero_fill_all_clips()
        self._mixer.zero_fill_all_clips()
        self._tap.discard()

    def reopen(self, real_mic: RealMicRef | None, busy: bool = False) -> None:
        """Re-open the streams now, or when `busy` (converting or playing) remember it for later."""
        if busy:
            self._pending_reopen = True
            self._pending_real_mic = real_mic
            return
        self._pending_reopen = False
        self._close_streams()
        self.start(real_mic)

    def apply_deferred_reopen(self) -> bool:
        """Controller calls this when idle. True if a deferred reopen ran."""
        if not self._pending_reopen:
            return False
        self.reopen(self._pending_real_mic)
        return True

    def real_mic_active(self) -> bool:
        stream = self._streams.get(DeviceRole.REAL_MIC)
        return stream is not None and stream.active()

    def _close_streams(self) -> None:
        for stream in self._streams.values():
            try:
                stream.close()
            except Exception as exc:  # a dead device must not stop shutdown
                self._messages.append(f"close failed: {type(exc).__name__}")
        self._streams.clear()

    def _open_streams(self, real_mic: RealMicRef | None) -> None:
        self._cable = cable_present(self._backend)
        found_real_mic = find(
            self._backend,
            DeviceRole.REAL_MIC,
            None if real_mic is None else real_mic.name,
            None if real_mic is None else real_mic.host_api,
        )
        self._real_mic_name = None if found_real_mic is None else found_real_mic.name
        if found_real_mic is None:
            self._messages.append("real mic not found")
        else:
            self._open(DeviceRole.REAL_MIC, found_real_mic)
        phones = self._find_headphones()
        self._headphones_name = None if phones is None else phones.name
        if phones is None:
            self._messages.append("headphones not found")
        else:
            self._open(DeviceRole.HEADPHONES, phones)
        self._open_virtual_mic(self._gate)

    def _find_headphones(self) -> DeviceInfo | None:
        """The chosen headphones by name; when they are gone, the System default plus a notice (W8)."""
        ref = self._headphones_ref
        if ref is not None:
            named = find(self._backend, DeviceRole.HEADPHONES, ref.name, ref.host_api)
            if named is not None:
                return named
            self._messages.append(f"Headphones '{ref.name}' not found; using System default")
        return find(self._backend, DeviceRole.HEADPHONES)

    def _open(self, role: DeviceRole, endpoint: DeviceInfo) -> None:
        callback = self._tap.capture if role is DeviceRole.REAL_MIC else self._mixer.render
        try:
            self._streams[role] = self._backend.open_stream(role, endpoint, callback)
        except Exception as exc:
            self._messages.append(f"{role.value} failed to open: {type(exc).__name__} {str(exc)[:120]}")

    def _open_virtual_mic(self, gate: VirtualMicGate) -> None:
        """The only place the virtual-mic stream callback is bound; hard-wired to `gate.render` (LEAK001)."""
        endpoint = find(self._backend, DeviceRole.VIRTUAL_MIC)
        if endpoint is None:
            self._messages.append("VB-Cable not installed: virtual mic stream not opened")
            return
        try:
            self._streams[DeviceRole.VIRTUAL_MIC] = self._backend.open_stream(
                DeviceRole.VIRTUAL_MIC, endpoint, gate.render
            )
        except Exception as exc:
            self._messages.append(f"virtual_mic failed to open: {type(exc).__name__} {str(exc)[:120]}")

    # -- gate (controller only)
    def note_press_generation(self, generation: int) -> None:
        """Remember the generation of the newest KeyDown the controller has processed."""
        self._noted_generation = generation

    def open_gate(self, expected_generation: int | None = None) -> None:
        """Passthrough on, unless a newer press has happened than `expected_generation` (default: noted)."""
        self._gate.open(self._noted_generation if expected_generation is None else expected_generation)

    def close_gate(self) -> None:
        self._gate.close_from_controller()

    # -- take recorder
    def begin_take(self) -> None:
        self._tap.arm()

    def end_take(self) -> Take:
        return Take(self._tap.end_take(), Hz(SAMPLE_RATE))

    def discard_take(self) -> None:
        self._tap.discard()

    # -- playback
    def enqueue_clip(self, clip: ClonedClip, virtual_mic_gain: Gain, headphones_gain: Gain) -> None:
        if clip.rate != SAMPLE_RATE:
            raise ValueError(f"clips must be {SAMPLE_RATE} Hz, got {clip.rate}")
        for_virtual_mic = np.multiply(
            clip.samples, np.float32(virtual_mic_gain), out=np.empty_like(clip.samples)
        )
        for_headphones = np.multiply(
            clip.samples, np.float32(headphones_gain), out=np.empty_like(clip.samples)
        )
        if not self._gate.enqueue_clip(for_virtual_mic):
            self._clips_dropped += 1
            return
        if not self._mixer.play_clip(for_headphones):
            self._clips_dropped += 1

    def cue(self, cue: CueSound | CueKind, rate: float = 1.0) -> None:
        sound = CUES[cue] if isinstance(cue, CueKind) else cue
        samples = sound.samples
        if rate > 1.0 and len(samples) > 1:
            n = max(1, int(len(samples) / rate))
            samples = np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples).astype(
                np.float32
            )
        self._mixer.play_cue(samples)

    def clips_idle(self) -> bool:
        return self._gate.clips_idle and self._mixer.clips_idle

    def zero_fill_clips(self) -> None:
        self._gate.zero_fill_clips()
        self._mixer.zero_fill_clips()

    def stats(self) -> AudioStats:
        return AudioStats(
            real_mic_open=DeviceRole.REAL_MIC in self._streams,
            virtual_mic_open=DeviceRole.VIRTUAL_MIC in self._streams,
            headphones_open=DeviceRole.HEADPHONES in self._streams,
            cable_present=self._cable,
            real_mic_name=self._real_mic_name,
            headphones_name=self._headphones_name,
            messages=tuple(self._messages),
            ring_underruns=self._ring.underruns,
            ring_overflows=self._ring.overflows,
            ring_trimmed=self._ring.trimmed,
            clips_dropped=self._clips_dropped,
            take_armed=self._tap.armed,
            reopen_pending=self._pending_reopen,
        )
