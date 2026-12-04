"""HotkeyListener.handle_key: I7 (only chord keys), edge semantics, gate-close ordering (LEAK003)."""

from __future__ import annotations

from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from fakes.clock import FakeClock
from fakes.keyboard import FakeKeyboard
from trace_vc.core.session import Event, KeyDown, KeyUp
from trace_vc.core.types import Chord
from trace_vc.hotkey.rawinput import HotkeyListener

F9 = 0x78
CTRL = 0x11
LCTRL = 0xA2


class _Gate:
    def __init__(self, log: list[str]) -> None:
        self.generation = 0
        self.log = log

    def close(self) -> int:
        self.generation += 1
        self.log.append(f"close->{self.generation}")
        return self.generation


class _Rig:
    def __init__(self, vks: tuple[int, ...] = (F9,)) -> None:
        self.log: list[str] = []
        self.posted: list[tuple[Event, int | None]] = []
        self.gate = _Gate(self.log)
        self.clock = FakeClock(5.0)
        self.listener = HotkeyListener(Chord(vks), self.gate, self._put, self.clock)
        self.keyboard = FakeKeyboard(self.listener)

    def _put(self, event: Event, generation: int | None) -> None:
        self.log.append(f"post {type(event).__name__}")
        self.posted.append((event, generation))


@given(st.lists(st.tuples(st.integers(1, 254).filter(lambda v: v != F9), st.booleans()), max_size=200))
def test_keys_outside_the_chord_produce_nothing_and_leave_no_state(keys: list[tuple[int, bool]]) -> None:
    rig = _Rig()
    before = dict(vars(rig.listener._tracker))
    for vk, down in keys:
        rig.listener.handle_key(vk, down)
    assert rig.posted == [] and rig.log == []
    assert vars(rig.listener._tracker) == before
    assert rig.listener._tracker._held == set()


def test_down_closes_gate_before_posting_and_carries_generation() -> None:
    rig = _Rig()
    rig.keyboard.press([F9])
    assert rig.log == ["close->1", "post KeyDown"]
    event, generation = rig.posted[0]
    assert isinstance(event, KeyDown) and event.t == 5.0 and generation == 1


def test_auto_repeat_is_one_down_and_up_never_closes() -> None:
    rig = _Rig()
    rig.keyboard.press([F9])
    rig.keyboard.repeat(F9, 5)
    rig.clock.advance(1.0)
    rig.keyboard.release([F9])
    assert rig.log == ["close->1", "post KeyDown", "post KeyUp"]
    event, generation = rig.posted[1]
    assert isinstance(event, KeyUp) and event.t == 6.0 and generation is None
    assert rig.gate.generation == 1


def test_each_new_press_gets_a_new_generation() -> None:
    rig = _Rig()
    for _ in range(3):
        rig.keyboard.press([F9])
        rig.keyboard.release([F9])
    assert [g for _, g in rig.posted if g is not None] == [1, 2, 3]


def test_two_key_chord_and_left_right_modifier_normalisation() -> None:
    rig = _Rig((CTRL, F9))
    rig.keyboard.press([F9])
    assert rig.posted == []
    rig.keyboard.press([LCTRL])  # Raw Input may report the left variant; chord holds the generic code
    assert len(rig.posted) == 1
    rig.keyboard.release([F9])
    assert isinstance(rig.posted[1][0], KeyUp)


def test_set_chord_applies_on_next_key_and_reports_up_if_active() -> None:
    rig = _Rig()
    rig.keyboard.press([F9])
    rig.listener.set_chord([0x79])  # F10
    rig.listener.handle_key(0x30, True)  # unrelated key triggers application
    assert isinstance(rig.posted[-1][0], KeyUp)
    rig.keyboard.press([0x79])
    assert isinstance(rig.posted[-1][0], KeyDown)


def test_is_physically_down_is_false_for_an_unpressed_key() -> None:
    rig = _Rig()
    assert rig.listener.is_physically_down([0xFE]) is False


def test_hotkey_package_has_no_logging() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "trace_vc" / "hotkey"
    for source in root.glob("*.py"):
        text = source.read_text(encoding="utf-8")
        assert "import logging" not in text and "print(" not in text, source.name
