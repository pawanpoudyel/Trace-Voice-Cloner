"""HeadlessUi: a window stand-in for tests and --headless-smoke. Records what a real window would show."""

from __future__ import annotations

from collections.abc import Callable

from trace_vc.core.types import VoiceId
from trace_vc.ui.bridge import (
    Command,
    ErrorUpdate,
    HotkeyUpdate,
    NoticeUpdate,
    StatusUpdate,
    TuningUpdate,
    UiBridge,
    VoicesUpdate,
)


class HeadlessUi:
    def __init__(self, bridge: UiBridge, commands: Callable[[Command], None]) -> None:
        self._bridge = bridge
        self.commands = commands
        self.statuses: list[str] = []
        self.notices: list[str] = []
        self.errors: list[str] = []
        self.voices: tuple[tuple[VoiceId, str], ...] = ()  # what the Voice dropdown would list
        self.selected_voice: VoiceId | None = None
        self.tuning: TuningUpdate | None = None
        self.hotkey_updates: list[HotkeyUpdate] = []

    def pump(self) -> None:
        """What the Tk `after(30)` pump does: drain the bridge into the recorded lists."""
        for update in self._bridge.drain():
            if isinstance(update, StatusUpdate):
                self.statuses.append(update.text)
            elif isinstance(update, NoticeUpdate):
                self.notices.append(update.text)
            elif isinstance(update, ErrorUpdate):
                self.errors.append(update.text)
            elif isinstance(update, VoicesUpdate):
                self.voices, self.selected_voice = update.voices, update.selected
            elif isinstance(update, TuningUpdate):
                self.tuning = update
            elif isinstance(update, HotkeyUpdate):
                self.hotkey_updates.append(update)

    @property
    def status(self) -> str:
        self.pump()
        return self.statuses[-1] if self.statuses else ""
