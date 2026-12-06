"""Typed buffers and ids: Hz, Gain, VoiceId, Take, ClonedClip, CueSound, Preset, CueKind, Chord."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import NewType

import numpy as np
import numpy.typing as npt

from trace_vc.core.errors import InvalidChord, InvalidVoiceId

Hz = NewType("Hz", int)
Gain = NewType("Gain", float)
VoiceId = NewType("VoiceId", str)
Mono = npt.NDArray[np.float32]

_VOICE_ID_RE = re.compile(r"^v_[0-9a-f]{12}$")


def parse_voice_id(text: str) -> VoiceId:
    """Validate and return a voice id; raise InvalidVoiceId otherwise."""
    if not _VOICE_ID_RE.fullmatch(text):
        raise InvalidVoiceId("voice id must be 'v_' + 12 lowercase hex digits")
    return VoiceId(text)


@dataclass(frozen=True, eq=False)
class Take:
    """One recording of the owner's real voice (mono float32)."""

    samples: Mono
    rate: Hz


@dataclass(frozen=True, eq=False)
class ClonedClip:
    """A take converted into the target voice. The only audio the virtual mic gate may play."""

    samples: Mono
    rate: Hz


@dataclass(frozen=True, eq=False)
class CueSound:
    """A headphones-only cue. Deliberately unrelated to ClonedClip (invariant I2)."""

    samples: Mono
    rate: Hz


class CueKind(Enum):
    TICK = "tick"
    BUSY = "busy"
    WARN = "warn"


class Preset(Enum):
    LIGHT = "light"
    QUALITY = "quality"


@dataclass(frozen=True)
class ConversionParams:
    """The effective per-conversion values (`core.settings.effective_values`), carried to the engine.

    `similarity` is the guidance (cfg) rate, `steps` the diffusion steps, `pitch_semitones` shifts the source
    take (0.0 = off), `speed` > 1.0 is faster (shorter output), < 1.0 slower (1.0 = off).
    """

    similarity: float
    steps: int
    pitch_semitones: float
    speed: float


MAX_CHORD_KEYS = 4

_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Win")
_MODIFIER_NAMES: dict[int, str] = {
    0x10: "Shift",
    0x11: "Ctrl",
    0x12: "Alt",
    0xA0: "Shift",
    0xA1: "Shift",
    0xA2: "Ctrl",
    0xA3: "Ctrl",
    0xA4: "Alt",
    0xA5: "Alt",
    0x5B: "Win",
    0x5C: "Win",
}
_KEY_NAMES: dict[int, str] = {
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x13: "Pause",
    0x14: "CapsLock",
    0x1B: "Esc",
    0x20: "Space",
    0x21: "PageUp",
    0x22: "PageDown",
    0x23: "End",
    0x24: "Home",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x2D: "Insert",
    0x2E: "Delete",
    0x90: "NumLock",
    0x91: "ScrollLock",
}
_KEY_NAMES.update({vk: chr(vk) for vk in range(0x30, 0x3A)})
_KEY_NAMES.update({vk: chr(vk) for vk in range(0x41, 0x5B)})
_KEY_NAMES.update({0x60 + i: f"Num{i}" for i in range(10)})
_KEY_NAMES.update({0x70 + i: f"F{i + 1}" for i in range(24)})


def vk_name(vk: int) -> str:
    """Human name of a virtual-key code."""
    return _MODIFIER_NAMES.get(vk) or _KEY_NAMES.get(vk) or f"Key0x{vk:02X}"


@dataclass(frozen=True)
class Chord:
    """The hotkey: 1 to 4 virtual-key codes, strictly increasing (sorted, unique)."""

    vks: tuple[int, ...]

    def __post_init__(self) -> None:
        if not 1 <= len(self.vks) <= MAX_CHORD_KEYS:
            raise InvalidChord(f"a chord needs 1 to {MAX_CHORD_KEYS} keys")
        if any(not 1 <= vk <= 254 for vk in self.vks):
            raise InvalidChord("virtual-key codes must be in 1..254")
        if list(self.vks) != sorted(set(self.vks)):
            raise InvalidChord("chord keys must be sorted and unique")

    @classmethod
    def from_vks(cls, vks: tuple[int, ...] | list[int]) -> Chord:
        """Build a chord from any iterable of codes, sorting and de-duplicating."""
        return cls(tuple(sorted(set(vks))))

    def display_name(self) -> str:
        """e.g. 'F9' or 'Ctrl+Shift+V' (modifiers first)."""
        mods: list[str] = []
        keys: list[str] = []
        for vk in self.vks:
            name = vk_name(vk)
            if vk in _MODIFIER_NAMES:
                if name not in mods:
                    mods.append(name)
            else:
                keys.append(name)
        mods.sort(key=_MODIFIER_ORDER.index)
        return "+".join(mods + keys)
