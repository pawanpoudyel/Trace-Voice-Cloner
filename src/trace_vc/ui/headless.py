"""HeadlessUi: a window stand-in for tests and --headless-smoke. Records what a real window would show."""

from __future__ import annotations

from collections.abc import Callable

from trace_vc.ui.bridge import Command, NoticeUpdate, StatusUpdate, UiBridge


class HeadlessUi:
    def __init__(self, bridge: UiBridge, commands: Callable[[Command], None]) -> None:
        self._bridge = bridge
        self.commands = commands
        self.statuses: list[str] = []
        self.notices: list[str] = []

    def pump(self) -> None:
        """What the Tk `after(30)` pump does: drain the bridge into the recorded lists."""
        for update in self._bridge.drain():
            if isinstance(update, StatusUpdate):
                self.statuses.append(update.text)
            elif isinstance(update, NoticeUpdate):
                self.notices.append(update.text)

    @property
    def status(self) -> str:
        self.pump()
        return self.statuses[-1] if self.statuses else ""
