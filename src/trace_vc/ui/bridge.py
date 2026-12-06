"""UI <-> controller messages: Commands (UI to controller) and the thread-safe UiBridge (controller to UI)."""

from __future__ import annotations

import queue
from dataclasses import dataclass
from pathlib import Path

from trace_vc.core.session import SessionState
from trace_vc.core.settings import HeadphonesRef, RealMicRef, Settings, VoiceTuning
from trace_vc.core.tuning import TuningKnob
from trace_vc.core.types import Chord, Gain, Preset, VoiceId

# --------------------------------------------------------------------------- commands (UI -> controller)


class Command:
    """Base class of everything the window asks the controller to do."""


@dataclass(frozen=True)
class SetRealMic(Command):
    real_mic: RealMicRef | None


@dataclass(frozen=True)
class SetPreset(Command):
    preset: Preset


@dataclass(frozen=True)
class SetVirtualMicGain(Command):
    gain: Gain


@dataclass(frozen=True)
class SetHeadphonesGain(Command):
    gain: Gain


@dataclass(frozen=True)
class SetSounds(Command):
    enabled: bool


@dataclass(frozen=True)
class SetHeadphones(Command):
    headphones: HeadphonesRef | None  # None = System default


@dataclass(frozen=True)
class SelectVoice(Command):
    voice_id: VoiceId | None


@dataclass(frozen=True)
class SetTuningValue(Command):
    voice_id: VoiceId
    knob: TuningKnob
    value: float


@dataclass(frozen=True)
class SetEffectsEnabled(Command):
    voice_id: VoiceId
    enabled: bool


@dataclass(frozen=True)
class ResetTuning(Command):
    voice_id: VoiceId


@dataclass(frozen=True)
class AddVoice(Command):
    name: str
    path: Path


@dataclass(frozen=True)
class VoiceAdded(Command):
    """Posted by the voice-add worker after storing a reference clip."""

    voice_id: VoiceId
    name: str
    notes: tuple[str, ...] = ()  # plain-language remarks about the clip (short, noisy, distorted, trimmed)


@dataclass(frozen=True)
class VoiceAddFailed(Command):
    """Posted by the voice-add worker with the message to show."""

    message: str


@dataclass(frozen=True)
class RemoveVoice(Command):
    """Sent only after the window's confirmation dialog (I5)."""

    voice_id: VoiceId


@dataclass(frozen=True)
class CaptureHotkey(Command):
    """Start "press the key or combination"."""


@dataclass(frozen=True)
class CancelHotkeyCapture(Command):
    pass


@dataclass(frozen=True)
class HotkeyCaptured(Command):
    """Posted by the hotkey thread's capture callback: the chord, or None when Esc cancelled."""

    chord: Chord | None


@dataclass(frozen=True)
class OpenDataFolder(Command):
    pass


@dataclass(frozen=True)
class Quit(Command):
    pass


COMMAND_TYPES: tuple[type[Command], ...] = (
    SetRealMic,
    SetPreset,
    SetVirtualMicGain,
    SetHeadphonesGain,
    SetSounds,
    SetHeadphones,
    SelectVoice,
    SetTuningValue,
    SetEffectsEnabled,
    ResetTuning,
    AddVoice,
    VoiceAdded,
    VoiceAddFailed,
    RemoveVoice,
    CaptureHotkey,
    CancelHotkeyCapture,
    HotkeyCaptured,
    OpenDataFolder,
    Quit,
)


@dataclass(frozen=True)
class UiContext:
    """What a window needs at construction: the settings to show and the choices it may offer."""

    settings: Settings
    real_mics: tuple[RealMicRef, ...]
    hotkey_name: str
    headphones: tuple[HeadphonesRef, ...] = ()  # real outputs to offer after "System default"
    voices: tuple[tuple[VoiceId, str], ...] = ()  # (id, display name) of the healthy voices


# --------------------------------------------------------------------------- updates (controller -> UI)


class Update:
    """Base class of everything the controller tells the window."""


@dataclass(frozen=True)
class StatusUpdate(Update):
    text: str


@dataclass(frozen=True)
class StateUpdate(Update):
    state: SessionState


@dataclass(frozen=True)
class NoticeUpdate(Update):
    """A one-line message that stays under the status line (settings repair, VB-Cable missing, ...)."""

    text: str


@dataclass(frozen=True)
class ErrorUpdate(Update):
    """A message the window shows in a dialog (for example a voice that could not be added)."""

    text: str


@dataclass(frozen=True)
class VoicesUpdate(Update):
    voices: tuple[tuple[VoiceId, str], ...]
    selected: VoiceId | None
    selection_ack: bool = False


@dataclass(frozen=True)
class TuningUpdate(Update):
    voice_id: VoiceId | None
    tuning: VoiceTuning
    preset: Preset


@dataclass(frozen=True)
class HotkeyUpdate(Update):
    """The hotkey name to show; `captured` is False when the capture was cancelled."""

    name: str
    captured: bool


class UiBridge:
    """Thread-safe queue of updates from T-ctl to T-ui. The window drains it from `after(30)`."""

    def __init__(self) -> None:
        self._queue: queue.Queue[Update] = queue.Queue()

    def post(self, update: Update) -> None:
        self._queue.put_nowait(update)

    def post_status(self, text: str) -> None:
        self.post(StatusUpdate(text))

    def post_state(self, state: SessionState) -> None:
        self.post(StateUpdate(state))

    def post_notice(self, text: str) -> None:
        self.post(NoticeUpdate(text))

    def post_error(self, text: str) -> None:
        self.post(ErrorUpdate(text))

    def drain(self) -> list[Update]:
        """Everything queued so far, oldest first (never blocks)."""
        out: list[Update] = []
        while True:
            try:
                out.append(self._queue.get_nowait())
            except queue.Empty:
                return out
