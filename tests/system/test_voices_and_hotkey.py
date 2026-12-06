"""Slice 3 on the headless UI: voice add/remove (acceptance 8, 17), hotkey capture (W6), headphones (D40),
data folder (14), no audio on disk (15), no key codes in the log (16), cues (W2/W4/W6)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from subprocess import Popen

import numpy as np
import numpy.typing as npt
import pytest
from rig import F9, MIC_VALUE, Rig, make_rig, remember_takes

from fakes.backend import HOST_API
from fakes.clips import speech_like, write_clip
from trace_vc.core.roles import DeviceRole
from trace_vc.core.session import SessionState
from trace_vc.core.settings import HeadphonesRef
from trace_vc.core.types import Chord, VoiceId
from trace_vc.diag import log
from trace_vc.infer.worker import ConversionJob
from trace_vc.storage import decode
from trace_vc.ui.bridge import (
    AddVoice,
    CancelHotkeyCapture,
    CaptureHotkey,
    HotkeyUpdate,
    OpenDataFolder,
    RemoveVoice,
    SelectVoice,
    SetHeadphones,
    SetSounds,
)

CTRL, SHIFT, KEY_V, ESC = 0x11, 0x10, 0x56, 0x1B


def _clip(tmp_path: Path, name: str = "narrator.wav", seconds: float = 8.0, fraction: float = 1.0) -> Path:
    folder = tmp_path / "src"
    folder.mkdir(exist_ok=True)
    return write_clip(folder / name, speech_like(seconds, 44100, fraction), 44100)


def _add(rig: Rig, name: str, path: Path) -> None:
    """Add a voice and wait for the worker thread's result (the controller never blocks on the decode)."""
    rig.command(AddVoice(name, path))
    rig.settle(lambda: not rig.app.controller.adding_voice)
    rig.ui.pump()


def _last_hotkey(rig: Rig) -> HotkeyUpdate:
    rig.ui.pump()
    return rig.ui.hotkey_updates[-1]


def _only_voice(rig: Rig) -> VoiceId:
    voices = rig.app.controller.voices.list_voices()
    assert len(voices) == 1
    return voices[0][0]


# ---- W5 / acceptance 8 and 17


def test_add_voice_saves_selects_and_reports(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    _add(rig, "Narrator", _clip(tmp_path))
    rig.ui.pump()
    voice_id = _only_voice(rig)
    assert rig.ui.errors == []
    assert rig.ui.voices == ((voice_id, "Narrator"),) and rig.ui.selected_voice == voice_id
    assert rig.app.controller.settings.voice_id == voice_id
    saved = json.loads((tmp_path / ".devdata" / "settings.json").read_text(encoding="utf-8"))
    assert saved["voice_id"] == voice_id
    rig.shutdown()


def test_acceptance_8_clip_without_speech_rejected_with_exact_message(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    _add(rig, "Narrator", _clip(tmp_path, "narrator.mp3", 0.5))
    rig.ui.pump()
    assert rig.ui.errors == ["Clip needs at least 1 second of speech"]
    assert rig.ui.status == "Clip needs at least 1 second of speech"
    assert rig.app.controller.voices.list_voices() == []
    assert rig.app.controller.settings.voice_id is None
    rig.shutdown()


def test_bad_name_is_reported_and_nothing_saved(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    _add(rig, "", _clip(tmp_path))
    rig.ui.pump()
    assert rig.ui.errors == ["Name must be 1 to 40 characters"]
    assert rig.app.controller.voices.list_voices() == []
    rig.shutdown()


def test_acceptance_17_remove_clears_selection_and_files(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    _add(rig, "Narrator", _clip(tmp_path))
    voice_id = _only_voice(rig)
    folder = tmp_path / ".devdata" / "voices" / voice_id
    assert folder.is_dir()
    rig.command(RemoveVoice(voice_id))
    rig.ui.pump()
    assert not folder.exists()
    assert rig.ui.voices == () and rig.ui.selected_voice is None
    assert rig.app.controller.settings.voice_id is None
    saved = json.loads((tmp_path / ".devdata" / "settings.json").read_text(encoding="utf-8"))
    assert saved["voice_id"] is None
    assert saved["tuning"] == {}
    rig.shutdown()


def test_removing_another_voice_keeps_the_selection(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    _add(rig, "One", _clip(tmp_path, "a.wav"))
    first = _only_voice(rig)
    _add(rig, "Two", _clip(tmp_path, "b.wav"))
    second = rig.app.controller.settings.voice_id
    assert second is not None and second != first
    rig.command(RemoveVoice(first))
    assert rig.app.controller.settings.voice_id == second
    assert [v for v, _ in rig.app.controller.voices.list_voices()] == [second]
    rig.command(SelectVoice(None))
    assert rig.app.controller.settings.voice_id is None
    rig.shutdown()


def test_selection_of_a_missing_voice_is_dropped_at_start(tmp_path: Path) -> None:
    data = tmp_path / ".devdata"
    data.mkdir()
    (data / "settings.json").write_text(
        json.dumps({"schema_version": 3, "voice_id": "v_0123456789ab"}), encoding="utf-8"
    )
    rig = make_rig(tmp_path, start=False)
    assert rig.app.controller.settings.voice_id is None


def test_take_converts_with_a_selected_voice(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    _add(rig, "Narrator", _clip(tmp_path))
    rig.command(SetSounds(False))
    rig.press()
    rig.seconds(1.0)
    rig.release()
    rig.play_out()
    assert rig.ui.errors == [] and rig.ui.status == "Ready"
    rig.shutdown()


def test_adding_a_voice_shows_progress_then_the_result_without_blocking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(tmp_path)
    started = threading.Event()
    release_add = threading.Event()
    real_add = rig.app.controller.voices.add_with_notes

    def slow_add(name: str, path: Path) -> tuple[VoiceId, tuple[str, ...]]:
        started.set()
        assert release_add.wait(5.0)
        return real_add(name, path)

    monkeypatch.setattr(rig.app.controller.voices, "add_with_notes", slow_add)
    try:
        rig.command(AddVoice(" Narrator ", _clip(tmp_path)))
        assert started.wait(5.0)
        assert rig.app.controller.adding_voice and rig.ui.status == "Adding voice…"
        rig.press()
        assert rig.app.audio.stats().take_armed and rig.ui.status == "Recording"
        assert not rig.app.audio.gate.passing_through
        rig.seconds(0.1)
        assert not rig.virtual_mic().any()
        assert rig.headphones().any()  # the record-start cue still plays
        rig.release()
        release_add.set()
        rig.settle(lambda: not rig.app.controller.adding_voice)
        voice_id = _only_voice(rig)
        assert rig.ui.status == "Ready"
        assert rig.ui.errors == []
        assert rig.ui.voices == ((voice_id, "Narrator"),) and rig.ui.selected_voice == voice_id
    finally:
        release_add.set()
        rig.shutdown()


def test_a_take_without_a_voice_and_a_real_engine_says_add_a_voice_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(tmp_path, engine="gated")  # registered stub that requires a target voice
    submitted: list[ConversionJob] = []
    takes = remember_takes(rig)

    def record_submission(job: ConversionJob) -> bool:
        submitted.append(job)
        return False

    monkeypatch.setattr(rig.app.worker, "submit", record_submission)
    try:
        rig.command(SetSounds(False))
        rig.press()
        rig.seconds(2.0)
        assert not rig.app.audio.gate.passing_through
        assert not rig.virtual_mic().any()
        rig.release()
        assert rig.ui.status == "Add a voice first"
        assert rig.app.controller.session.state is SessionState.IDLE
        assert submitted == [] and rig.app.audio.clips_idle()
        assert len(takes) == 1 and len(takes[0].samples) == 96_000 and not takes[0].samples.any()
        assert rig.app.audio.gate.passing_through
        rig.seconds(0.5)
        assert (rig.virtual_mic()[-480:] == np.float32(MIC_VALUE)).all()
        assert not rig.headphones().any()
        assert rig.ui.status == "Add a voice first"
    finally:
        rig.shutdown()


@pytest.mark.parametrize("shutdown_before_child_start", [False, True], ids=["running", "starting"])
def test_shutdown_reaps_the_decode_child_and_joins_voice_add(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shutdown_before_child_start: bool
) -> None:
    rig = make_rig(tmp_path)
    starting = threading.Event()
    allow_child_start = threading.Event()
    children: list[Popen[bytes]] = []
    cancel_adds = rig.app.controller.voices.cancel_adds

    def start_blocked_child(command: list[str], *, stdout: int, stderr: int) -> Popen[bytes]:
        if shutdown_before_child_start:
            starting.set()
            assert allow_child_start.wait(5.0)
        child = Popen(
            [command[0], "-I", "-c", "import threading; threading.Event().wait()"],
            stdout=stdout,
            stderr=stderr,
        )
        children.append(child)
        if not shutdown_before_child_start:
            communicate = child.communicate

            def signal_communication(*, timeout: float | None = None) -> tuple[bytes, bytes]:
                starting.set()
                return communicate(timeout=timeout)

            monkeypatch.setattr(child, "communicate", signal_communication)
        return child

    def cancel_then_release_start() -> None:
        cancel_adds()
        allow_child_start.set()

    monkeypatch.setattr(decode, "Popen", start_blocked_child)
    monkeypatch.setattr(rig.app.controller.voices, "cancel_adds", cancel_then_release_start)
    try:
        rig.command(AddVoice("Narrator", _clip(tmp_path)))
        assert starting.wait(5.0)
        started_at = time.monotonic()
        assert rig.shutdown() == []
        assert time.monotonic() - started_at < 5.0
        assert len(children) == 1 and children[0].returncode not in (None, 0)
        voices_dir = rig.app.data_dir / "voices"
        assert not voices_dir.exists() or not any(voices_dir.iterdir())
    finally:
        allow_child_start.set()
        rig.shutdown()
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5.0)
        rig.app.threads.join_all(5.0)


# ---- acceptance 14, 15


def test_acceptance_14_open_data_folder_holds_voices_and_settings(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    opened: list[Path] = []
    rig.app.controller.open_folder = opened.append
    _add(rig, "Narrator", _clip(tmp_path))
    rig.command(OpenDataFolder())
    assert opened == [tmp_path / ".devdata"]
    assert (opened[0] / "voices").is_dir() and (opened[0] / "settings.json").is_file()
    rig.shutdown()


AUDIO_SUFFIXES = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".npy", ".npz", ".pt", ".pth", ".raw", ".pcm"}


def test_acceptance_15_no_audio_on_disk_except_voice_clips(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    takes = remember_takes(rig)
    source = _clip(tmp_path)
    _add(rig, "Narrator", source)
    rig.press()
    rig.seconds(1.0)
    rig.release()
    rig.play_out()
    rig.shutdown()
    audio_files = {
        p.relative_to(tmp_path).as_posix()
        for p in tmp_path.rglob("*")
        if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES and source.parent not in p.parents
    }
    voice_id = rig.app.controller.settings.voice_id
    assert audio_files == {f".devdata/voices/{voice_id}/reference.wav"}
    assert len(takes) == 1 and not takes[0].samples.any()  # zero-filled after use (I3)


# ---- W6 hotkey capture / acceptance 16


def test_set_hotkey_captures_a_combination_and_uses_it(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.command(CaptureHotkey())
    rig.keyboard.press([CTRL, SHIFT, KEY_V])
    rig.keyboard.release([CTRL, SHIFT, KEY_V])
    rig.app.pump()
    assert rig.app.controller.settings.hotkey == Chord((SHIFT, CTRL, KEY_V))
    update = _last_hotkey(rig)
    assert (update.name, update.captured) == ("Ctrl+Shift+V", True)
    saved = json.loads((tmp_path / ".devdata" / "settings.json").read_text(encoding="utf-8"))
    assert saved["hotkey"]["vks"] == [SHIFT, CTRL, KEY_V]
    rig.press()  # the old key F9 no longer records
    assert rig.ui.status == "Ready"
    rig.release()
    rig.keyboard.press([CTRL, SHIFT, KEY_V])
    rig.app.pump()
    assert rig.ui.status == "Recording"
    rig.keyboard.release([CTRL, SHIFT, KEY_V])
    rig.shutdown()


def test_hotkey_does_not_fire_while_capturing(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.command(CaptureHotkey())
    rig.press()  # F9 is just a key to capture now
    assert rig.ui.status == "Ready"
    rig.release()
    rig.app.pump()
    assert rig.app.controller.settings.hotkey == Chord((F9,))  # F9 captured again: same hotkey
    assert _last_hotkey(rig).name == "F9"
    rig.shutdown()


def test_escape_cancels_capture(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.command(CaptureHotkey())
    rig.keyboard.press([ESC])
    rig.keyboard.release([ESC])
    rig.app.pump()
    update = _last_hotkey(rig)
    assert (update.name, update.captured) == ("F9", False)
    assert rig.app.controller.settings.hotkey == Chord((F9,))
    rig.shutdown()


def test_cancel_button_ends_capture(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.command(CaptureHotkey())
    rig.command(CancelHotkeyCapture())
    assert _last_hotkey(rig).captured is False
    rig.keyboard.press([KEY_V])  # no capture running any more
    rig.keyboard.release([KEY_V])
    rig.app.pump()
    assert rig.app.controller.settings.hotkey == Chord((F9,))
    rig.shutdown()


def test_capture_refused_while_a_take_is_running(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.press()
    rig.command(CaptureHotkey())
    assert _last_hotkey(rig).captured is False
    assert any("Finish the current take" in n for n in rig.ui.notices)
    rig.release()
    rig.shutdown()


@pytest.fixture
def app_log(tmp_path: Path) -> Iterator[Path]:
    logs = tmp_path / "logs"
    log.configure(logs, strict=True)
    yield logs / "app.log"
    log.shutdown()


def test_acceptance_16_random_keys_leave_no_key_codes_in_the_log(tmp_path: Path, app_log: Path) -> None:
    rig = make_rig(tmp_path)
    rng = np.random.default_rng(7)
    typed = [int(v) for v in rng.integers(0x30, 0x5B, size=60) if int(v) != F9]
    for vk in typed:
        rig.keyboard.press([vk])
        rig.keyboard.release([vk])
    rig.app.pump()
    records = [json.loads(line) for line in app_log.read_text(encoding="utf-8").splitlines()]
    assert not any(r["event"] == "hotkey_set" for r in records)  # nothing logged until a hotkey is set
    rig.command(CaptureHotkey())
    rig.keyboard.press([CTRL, KEY_V])
    rig.keyboard.release([CTRL, KEY_V])
    rig.app.pump()
    rig.shutdown()
    records = [json.loads(line) for line in app_log.read_text(encoding="utf-8").splitlines()]
    assert [r for r in records if r["event"] == "hotkey_set"] == [
        {
            "t": records[[r["event"] for r in records].index("hotkey_set")]["t"],
            "event": "hotkey_set",
            "name": "Ctrl+V",
        }
    ]
    for record in records:
        for key, value in record.items():
            if key != "t":
                assert "vk" not in key and "key" not in key
                assert not (isinstance(value, int) and value in set(typed) | {CTRL, KEY_V})
    text = app_log.read_text(encoding="utf-8")
    assert "Key0x" not in text


# ---- D40 headphones device


def test_headphones_default_then_named_then_back(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.backend.headphones_names = ["Headphones (Fake)", "Speakers (Fake B)"]
    assert rig.backend.opened[DeviceRole.HEADPHONES].name == "Headphones (Fake)"
    rig.command(SetHeadphones(HeadphonesRef("Speakers (Fake B)", HOST_API)))
    assert rig.backend.opened[DeviceRole.HEADPHONES].name == "Speakers (Fake B)"
    saved = json.loads((tmp_path / ".devdata" / "settings.json").read_text(encoding="utf-8"))
    assert saved["headphones"] == {"name": "Speakers (Fake B)", "host_api": HOST_API}
    rig.command(SetHeadphones(None))
    assert rig.backend.opened[DeviceRole.HEADPHONES].name == "Headphones (Fake)"
    assert (
        json.loads((tmp_path / ".devdata" / "settings.json").read_text(encoding="utf-8"))["headphones"]
        is None
    )
    rig.shutdown()


def test_missing_named_headphones_fall_back_to_system_default_with_a_notice(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.backend.headphones_names = ["Headphones (Fake)", "Speakers (Fake B)"]
    rig.command(SetHeadphones(HeadphonesRef("Speakers (Fake B)", HOST_API)))
    rig.backend.headphones_names = ["Headphones (Fake)"]  # the named output is unplugged
    rig.command(SetHeadphones(HeadphonesRef("Speakers (Fake B)", HOST_API)))
    rig.ui.pump()
    assert rig.backend.opened[DeviceRole.HEADPHONES].name == "Headphones (Fake)"
    assert any("Speakers (Fake B)" in n and "System default" in n for n in rig.ui.notices)
    assert rig.app.audio.stats().headphones_open
    rig.shutdown()


def test_saved_headphones_are_used_at_start(tmp_path: Path) -> None:
    data = tmp_path / ".devdata"
    data.mkdir()
    ref = {"name": "Speakers (Fake B)", "host_api": HOST_API}
    (data / "settings.json").write_text(
        json.dumps({"schema_version": 3, "headphones": ref}), encoding="utf-8"
    )
    rig = make_rig(tmp_path, start=False)
    rig.backend.headphones_names = ["Headphones (Fake)", "Speakers (Fake B)"]
    rig.app.start(drive_controller=False)
    assert rig.backend.opened[DeviceRole.HEADPHONES].name == "Speakers (Fake B)"
    rig.shutdown()


# ---- cues (W2, W4, W6)


def _onsets(samples: npt.NDArray[np.float32], block: int = 480) -> list[int]:
    loud = np.abs(samples[: len(samples) // block * block]).reshape(-1, block).max(axis=1) > 1e-6
    return [i for i in range(len(loud)) if loud[i] and (i == 0 or not loud[i - 1])]


def test_sounds_off_silences_tick_and_busy_but_not_the_warning(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.command(SetSounds(False))
    rig.press()
    rig.seconds(24.0)
    assert not rig.headphones().any()  # no tick, nothing before 25 s
    rig.seconds(5.4)
    onsets = _onsets(rig.headphones())
    assert len(onsets) >= 5 and onsets[0] >= 24.9 * 100  # the warning starts at 25 s, even with Sounds off
    gaps = np.diff(onsets)
    assert (
        gaps[0] >= 45 and gaps[-1] <= gaps[0] / 3 and list(gaps) == sorted(gaps, reverse=True)
    )  # accelerates
    assert not (rig.virtual_mic() > 0.25).any()  # cues never reach the virtual mic (I2)
    rig.release()
    rig.shutdown()


def test_tick_on_press_when_sounds_on_and_only_in_headphones(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.press()
    rig.seconds(0.5)
    assert len(_onsets(rig.headphones())) == 1
    assert np.abs(rig.virtual_mic()).max() <= 0.2 + 1e-4  # mic value only: no cue in the virtual mic
    rig.release()
    rig.shutdown()
