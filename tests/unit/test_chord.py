from __future__ import annotations

from trace_vc.core.chord import ChordTracker, Edge
from trace_vc.core.types import Chord

F9 = 0x78
CTRL, SHIFT, V = 0x11, 0x10, 0x56


def test_single_key_edges_and_auto_repeat() -> None:
    t = ChordTracker(Chord((F9,)))
    assert t.feed(F9, True) is Edge.DOWN
    assert t.feed(F9, True) is None
    assert t.feed(F9, True) is None
    assert t.feed(F9, False) is Edge.UP
    assert t.feed(F9, False) is None


def test_combo_down_when_all_held_up_on_first_release() -> None:
    t = ChordTracker(Chord.from_vks([CTRL, SHIFT, V]))
    assert t.feed(CTRL, True) is None
    assert t.feed(V, True) is None
    assert t.feed(SHIFT, True) is Edge.DOWN
    assert t.feed(V, True) is None
    assert t.feed(CTRL, False) is Edge.UP
    assert t.feed(V, False) is None
    assert t.feed(SHIFT, False) is None
    assert t.active is False


def test_other_keys_ignored_and_not_stored() -> None:
    t = ChordTracker(Chord((F9,)))
    for vk in range(1, 255):
        if vk != F9:
            assert t.feed(vk, True) is None
            assert t.feed(vk, False) is None
    assert t._held == set()
    assert t.feed(F9, True) is Edge.DOWN


def test_press_chord_after_release_again() -> None:
    t = ChordTracker(Chord.from_vks([CTRL, V]))
    assert t.feed(CTRL, True) is None
    assert t.feed(V, True) is Edge.DOWN
    assert t.feed(V, False) is Edge.UP
    assert t.feed(V, True) is Edge.DOWN


def test_set_chord_resets() -> None:
    t = ChordTracker(Chord((F9,)))
    t.feed(F9, True)
    assert t.set_chord(Chord((0x77,))) is Edge.UP
    assert t.feed(F9, True) is None
    assert t.feed(0x77, True) is Edge.DOWN
    assert t.set_chord(Chord((F9,))) is Edge.UP
    assert t.set_chord(Chord((F9,))) is None
