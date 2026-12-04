"""Hotkey chord edge detection with auto-repeat filtering. Ignores keys outside the chord (I7)."""

from __future__ import annotations

from enum import Enum

from trace_vc.core.types import Chord


class Edge(Enum):
    DOWN = "down"
    UP = "up"


class ChordTracker:
    """Feed every key event; returns DOWN when the whole chord becomes held, UP when it breaks."""

    def __init__(self, chord: Chord) -> None:
        self._chord = chord
        self._keys = frozenset(chord.vks)
        self._held: set[int] = set()
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def feed(self, vk: int, is_down: bool) -> Edge | None:
        if vk not in self._keys:
            return None  # I7: nothing outside the chord is looked at or stored
        if is_down:
            self._held.add(vk)
            if not self._active and len(self._held) == len(self._keys):
                self._active = True
                return Edge.DOWN
            return None
        self._held.discard(vk)
        if self._active:
            self._active = False
            return Edge.UP
        return None

    def set_chord(self, chord: Chord) -> Edge | None:
        """Switch chord, forgetting held keys. Returns UP if the old chord was active."""
        was_active = self._active
        self._chord = chord
        self._keys = frozenset(chord.vks)
        self._held.clear()
        self._active = False
        return Edge.UP if was_active else None
