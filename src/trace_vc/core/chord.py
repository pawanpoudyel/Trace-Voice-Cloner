"""Hotkey chord edge detection with auto-repeat filtering. Ignores keys outside the chord (I7)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from trace_vc.core.types import MAX_CHORD_KEYS, Chord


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


ESCAPE_VK = 0x1B


@dataclass(frozen=True)
class Captured:
    """The end of a capture: the chord the owner pressed, or None when Esc cancelled."""

    chord: Chord | None


class ChordCapture:
    """Capture mode (press the key or combination): remembers the keys seen since the first press and
    reports them all at once when every key is released. Esc cancels. It keeps only the pressed key
    codes (at most 4) in memory and returns the chord; it never logs or stores anything else (I7)."""

    def __init__(self) -> None:
        self._held: set[int] = set()
        self._seen: set[int] = set()

    def feed(self, vk: int, is_down: bool) -> Captured | None:
        if is_down:
            if vk == ESCAPE_VK:
                return Captured(None)
            if len(self._seen) < MAX_CHORD_KEYS:
                self._seen.add(vk)
                self._held.add(vk)
            return None
        self._held.discard(vk)
        if self._seen and not self._held:
            return Captured(Chord.from_vks(sorted(self._seen)))
        return None
