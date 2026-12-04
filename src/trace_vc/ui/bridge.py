"""UI <-> controller messages: Commands (UI to controller) and the thread-safe UiBridge (controller to UI)."""

from __future__ import annotations

import queue
from dataclasses import dataclass

from trace_vc.core.session import SessionState
from trace_vc.core.settings import RealMicRef, Settings
from trace_vc.core.types import Gain, Preset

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
    OpenDataFolder,
    Quit,
)


@dataclass(frozen=True)
class UiContext:
    """What a window needs at construction: the settings to show and the choices it may offer."""

    settings: Settings
    real_mics: tuple[RealMicRef, ...]
    hotkey_name: str
    voices: tuple[str, ...] = ()  # display names; the voice library UI is slice 3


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

    def drain(self) -> list[Update]:
        """Everything queued so far, oldest first (never blocks)."""
        out: list[Update] = []
        while True:
            try:
                out.append(self._queue.get_nowait())
            except queue.Empty:
                return out
