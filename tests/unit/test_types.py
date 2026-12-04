from __future__ import annotations

import numpy as np
import pytest

from trace_vc.core.errors import InvalidChord, InvalidVoiceId
from trace_vc.core.roles import VB_CABLE_CAPTURE_NAME, VB_CABLE_RENDER_NAME, DeviceRole
from trace_vc.core.types import Chord, ClonedClip, CueSound, Hz, Take, parse_voice_id


@pytest.mark.parametrize("good", ["v_000000000000", "v_3f9a1c2e7b41"])
def test_voice_id_ok(good: str) -> None:
    assert parse_voice_id(good) == good


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "v_3f9a1c2e7b4",
        "v_3f9a1c2e7b411",
        "V_3f9a1c2e7b41",
        "v_3F9A1C2E7B41",
        "x_3f9a1c2e7b41",
        "v_3f9a1c2e7b4g",
        "v_3f9a1c2e7b41\n",
        "../v_3f9a1c2e7b41",
    ],
)
def test_voice_id_bad(bad: str) -> None:
    with pytest.raises(InvalidVoiceId):
        parse_voice_id(bad)


@pytest.mark.parametrize(
    ("vks", "name"),
    [
        ((0x78,), "F9"),
        ((0x10, 0x11, 0x56), "Ctrl+Shift+V"),
        ((0x11, 0x12, 0x2E), "Ctrl+Alt+Delete"),
        ((0x20,), "Space"),
        ((0x41, 0x5B), "Win+A"),
        ((0x31,), "1"),
        ((0xFE,), "Key0xFE"),
    ],
)
def test_chord_display(vks: tuple[int, ...], name: str) -> None:
    assert Chord(vks).display_name() == name


def test_chord_validation() -> None:
    for bad in ((), (1, 2, 3, 4, 5), (5, 3), (3, 3), (0,), (255,)):
        with pytest.raises(InvalidChord):
            Chord(bad)
    assert Chord.from_vks([0x56, 0x11, 0x11]).vks == (0x11, 0x56)


def test_distinct_audio_types() -> None:
    samples = np.zeros(3, dtype=np.float32)
    assert not issubclass(CueSound, ClonedClip) and not issubclass(ClonedClip, CueSound)
    assert not issubclass(Take, ClonedClip)
    assert ClonedClip(samples, Hz(48000)).rate == 48000


def test_roles() -> None:
    assert {r.value for r in DeviceRole} == {"real_mic", "virtual_mic", "headphones"}
    assert (VB_CABLE_RENDER_NAME, VB_CABLE_CAPTURE_NAME) == ("CABLE Input", "CABLE Output")
