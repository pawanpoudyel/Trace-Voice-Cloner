"""FakeKeyboard: feeds (vk, down) pairs to the real HotkeyListener edge handler."""

from __future__ import annotations

from collections.abc import Sequence

from trace_vc.hotkey.rawinput import HotkeyListener


class FakeKeyboard:
    def __init__(self, listener: HotkeyListener) -> None:
        self._listener = listener
        self.held: set[int] = set()

    def key(self, vk: int, is_down: bool) -> None:
        if is_down:
            self.held.add(vk)
        else:
            self.held.discard(vk)
        self._listener.handle_key(vk, is_down)

    def press(self, vks: Sequence[int]) -> None:
        for vk in vks:
            self.key(vk, True)

    def release(self, vks: Sequence[int]) -> None:
        for vk in reversed(list(vks)):
            self.key(vk, False)

    def repeat(self, vk: int, times: int = 3) -> None:
        """Auto-repeat: more key-downs while held."""
        for _ in range(times):
            self._listener.handle_key(vk, True)
