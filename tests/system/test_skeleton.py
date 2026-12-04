"""Walking skeleton tier A end to end on fakes: passthrough, press, convert, play on both outputs, resume."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import numpy.typing as npt
from rig import F9, MIC_VALUE, Rig, make_rig, remember_takes

from trace_vc.core.session import Effect
from trace_vc.core.types import Gain
from trace_vc.ui.bridge import SetHeadphonesGain, SetSounds, SetVirtualMicGain


def _near(samples: npt.NDArray[np.float32], value: float) -> npt.NDArray[np.bool_]:
    return np.asarray(np.abs(samples - np.float32(value)) < 1e-4)


def _run_take(rig: Rig, hold_s: float) -> None:
    rig.press()
    rig.seconds(hold_s)
    rig.release()


def test_idle_passthrough_reaches_virtual_mic(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.blocks(5)
    assert _near(rig.virtual_mic()[-480 * 3 :], MIC_VALUE).all()
    assert not rig.headphones().any()
    assert rig.shutdown() == []


def test_press_silences_virtual_mic_at_once_then_clip_on_both_outputs_then_passthrough(
    tmp_path: Path,
) -> None:
    rig = make_rig(tmp_path)
    rig.command(SetSounds(False))
    rig.command(SetVirtualMicGain(Gain(0.4)))  # acceptance 6
    rig.command(SetHeadphonesGain(Gain(0.8)))
    rig.blocks(5)
    before = len(rig.virtual_mic())
    rig.keyboard.press([F9])  # the listener closes the gate before the controller has seen anything
    rig.backend.step(1)
    assert not rig.virtual_mic()[before:].any()
    rig.app.pump()
    assert rig.ui.status == "Recording"
    assert rig.app.audio.stats().take_armed
    rig.seconds(1.0)
    rig.release()
    rig.wait_status("Converting")
    rig.wait_status("Playing")
    rig.play_out()
    virtual_mic, headphones = rig.virtual_mic()[before:], rig.headphones()
    assert not _near(virtual_mic, MIC_VALUE).any()  # never the real voice until passthrough reopens
    clip_vm = virtual_mic[_near(virtual_mic, MIC_VALUE * 0.4)]
    clip_hp = headphones[_near(headphones, MIC_VALUE * 0.8)]
    assert 0.9 * 48000 < len(clip_vm) < 1.2 * 48000
    assert len(clip_hp) == len(clip_vm)
    assert not headphones[~_near(headphones, MIC_VALUE * 0.8)].any()  # sounds off: only the clip
    rig.blocks(3)
    assert _near(rig.virtual_mic()[-480:], MIC_VALUE).all()  # passthrough resumed
    assert rig.shutdown() == []


def test_tap_of_0_2_s_plays_nothing_and_passthrough_continues(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.command(SetSounds(False))
    _run_take(rig, 0.2)
    rig.wait_status("Ready")
    rig.blocks(3)
    assert not rig.headphones().any()
    assert _near(rig.virtual_mic()[-480:], MIC_VALUE).all()
    assert not rig.app.audio.stats().take_armed
    rig.shutdown()


def test_press_while_playing_queues_second_clip_and_mic_never_leaks(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.command(SetSounds(False))
    rig.command(SetVirtualMicGain(Gain(0.5)))
    rig.blocks(2)
    start = len(rig.virtual_mic())
    _run_take(rig, 2.0)
    rig.wait_status("Playing")
    rig.seconds(0.5)
    _run_take(rig, 1.0)  # first clip still has about 0.5 s left
    rig.wait_status("Playing")
    rig.play_out()
    virtual_mic = rig.virtual_mic()[start:]
    played = _near(virtual_mic, MIC_VALUE * 0.5).sum()
    assert 2.7 * 48000 < played < 3.3 * 48000  # clip 1 (2 s) then clip 2 (1 s)
    assert not _near(virtual_mic, MIC_VALUE).any()
    rig.shutdown()


def test_busy_press_while_converting_is_ignored_with_busy_cue(tmp_path: Path) -> None:
    from rig import GatedEngine

    GatedEngine.RELEASE.clear()
    rig = make_rig(tmp_path, engine="gated", wait_ready=False)
    rig.app.controller.engines_without_voice = frozenset({"gated"})
    rig.wait_status("Ready")
    rig.blocks(2)
    _run_take(rig, 1.0)
    rig.wait_status("Converting")
    cues_before = float(np.abs(rig.headphones()).sum())
    rig.press()  # busy press
    rig.blocks(10)
    assert rig.ui.status == "Converting"
    assert not rig.app.audio.stats().take_armed
    assert np.abs(rig.headphones()).sum() > cues_before  # the busy tick
    rig.release()
    GatedEngine.RELEASE.set()
    rig.wait_status("Playing")
    rig.play_out()
    assert rig.shutdown() == []


def test_cap_at_30_s_plays_clip_during_hold_then_silence_until_release(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)  # acceptance 4
    rig.command(SetSounds(False))
    rig.command(SetVirtualMicGain(Gain(0.5)))
    rig.blocks(2)
    start = len(rig.virtual_mic())
    rig.press()
    rig.seconds(24.0)
    assert rig.ui.status == "Recording"
    quiet_until_warn = len(rig.headphones())
    assert not rig.headphones().any()  # sounds off, warning not started yet
    rig.seconds(6.5)  # 25 s: warning ticks (always on); 30 s: cap reached
    assert np.abs(rig.headphones()[quiet_until_warn:]).max() > 0.0
    rig.wait_status("Converting")
    rig.wait_status("Playing")
    assert rig.keyboard.held  # still held: the clip plays without waiting for release
    rig.seconds(31.0)
    rig.wait_status("Release the hotkey to resume")
    tail = rig.virtual_mic()[-480 * 10 :]
    assert not tail.any()  # silent after the clip while the key is still held
    rig.seconds(1.0)
    rig.release()
    rig.wait_status("Ready")
    rig.blocks(3)
    assert _near(rig.virtual_mic()[-480:], MIC_VALUE).all()
    played = _near(rig.virtual_mic()[start:], MIC_VALUE * 0.5).sum()
    assert 29.0 * 48000 < played < 30.5 * 48000
    assert not _near(rig.virtual_mic()[start : -480 * 5], MIC_VALUE).any()
    rig.shutdown()


def test_watchdog_releases_a_lost_key_up(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.press()
    rig.seconds(1.0)
    rig.keyboard.held.clear()  # the key went up but its KeyUp never arrived
    rig.seconds(0.5)
    rig.wait_status("Converting")
    rig.shutdown()


def test_every_effect_has_a_handler() -> None:
    from trace_vc.app.controller import EFFECT_HANDLERS

    def subclasses(cls: type[Effect]) -> set[type[Effect]]:
        found: set[type[Effect]] = set()
        for sub in cls.__subclasses__():
            found.add(sub)
            found |= subclasses(sub)
        return found

    assert set(EFFECT_HANDLERS) == subclasses(Effect)


def test_a_take_leaves_no_audio_on_disk_and_is_zero_filled(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    takes = remember_takes(rig)
    rig.command(SetVirtualMicGain(Gain(0.5)))
    _run_take(rig, 1.0)
    rig.wait_status("Playing")
    rig.play_out()
    assert len(takes) == 1
    rig.settle(lambda: not takes[0].samples.any())  # I3: the worker zero-fills the take after converting
    assert rig.app.controller.take is None
    files = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()}
    assert files <= {".devdata/settings.json"}, files
    rig.shutdown()
