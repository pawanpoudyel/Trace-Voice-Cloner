"""Ports (Protocols) the controller drives. Adapters implement them; core never imports adapters."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from trace_vc.core.session import SessionState
from trace_vc.core.settings import HeadphonesRef, LoadResult, RealMicRef, Settings
from trace_vc.core.types import (
    Chord,
    ClonedClip,
    ConversionParams,
    CueKind,
    CueSound,
    Gain,
    Hz,
    Mono,
    Preset,
    Take,
    VoiceId,
)


class Clock(Protocol):
    def now(self) -> float:
        """Monotonic seconds."""
        ...


class VoiceConverter(Protocol):
    name: str
    model_rate: Hz

    def load(self) -> None:  # idempotent; worker thread only
        ...

    def prepare_voice(self, voice_id: VoiceId, reference: Mono, rate: Hz) -> None:
        """Cache speaker features in memory."""
        ...

    def convert(
        self, take: Mono, rate: Hz, voice_id: VoiceId, preset: Preset, params: ConversionParams | None = None
    ) -> Mono:
        """Converted audio at model_rate. `params=None`: the preset defaults, no pitch shift, speed 1.0."""
        ...

    def unload(self) -> None: ...


class AudioPort(Protocol):
    """Streams, gate, take recorder, clip playback and cues. Controller thread only."""

    def set_headphones(self, headphones: HeadphonesRef | None) -> None:
        """Named headphones output for the next (re)open; None = System default (follows Windows)."""
        ...

    def start(self, real_mic: RealMicRef | None) -> None: ...

    def reopen(self, real_mic: RealMicRef | None, busy: bool = False) -> None:
        """Re-open streams now, or (when `busy`: converting or playing) remember it for later."""
        ...

    def apply_deferred_reopen(self) -> bool:
        """Run a re-open that was deferred while busy. True if one ran."""
        ...

    def real_mic_active(self) -> bool: ...

    def note_press_generation(self, generation: int) -> None:
        """Remember the generation of the newest KeyDown processed (before `Session.handle`)."""
        ...

    def open_gate(self, expected_generation: int | None = None) -> None:
        """Passthrough on, unless a newer press happened. Controller only (LEAK002)."""
        ...

    def close_gate(self) -> None: ...

    def begin_take(self) -> None: ...

    def end_take(self) -> Take:
        """Copy the recorded samples out and zero-fill the take buffer."""
        ...

    def discard_take(self) -> None: ...

    def enqueue_clip(self, clip: ClonedClip, virtual_mic_gain: Gain, headphones_gain: Gain) -> None: ...

    def cue(self, cue: CueSound | CueKind, rate: float = 1.0) -> None:
        """Headphones only; never reaches the virtual mic."""
        ...

    def clips_idle(self) -> bool:
        """True when no clip is playing or queued (controller turns it into PlaybackDone)."""
        ...

    def zero_fill_clips(self) -> None: ...

    def stop(self) -> None: ...


class HotkeyPort(Protocol):
    """The real `hotkey.rawinput.HotkeyListener` (constructor takes `events_put(event, generation | None)`).

    `capture_next_chord` is the read-only "press the key or combination" mode (Esc cancels)."""

    def run(self) -> None:
        """Blocks (an app-spawned thread runs it) until `stop()`."""
        ...

    def stop(self) -> None: ...

    def set_chord(self, vks: Sequence[int]) -> None: ...

    def is_physically_down(self, vks: Sequence[int]) -> bool: ...

    def capture_next_chord(self, on_done: Callable[[Chord | None], None]) -> None:
        """`on_done(chord)` once on the hotkey thread, or `on_done(None)` on Esc / `cancel_capture`."""
        ...

    def cancel_capture(self) -> None: ...


class UiPort(Protocol):
    def post_status(self, text: str) -> None: ...

    def post_state(self, state: SessionState) -> None: ...


class SettingsStore(Protocol):
    def load(self) -> LoadResult: ...

    def save(self, settings: Settings) -> None: ...


class VoiceLibrary(Protocol):
    def list_voices(self) -> Sequence[tuple[VoiceId, str]]:
        """(voice_id, display name) pairs."""
        ...

    def load_reference(self, voice_id: VoiceId) -> tuple[Mono, Hz]: ...
