"""Controller tuning commands through the real store and voice library."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from rig import GatedEngine, Rig, make_rig

from fakes.clips import speech_like, write_clip
from trace_vc.core.settings import NEUTRAL_TUNING, VoiceTuning, tuning_for
from trace_vc.core.tuning import TuningKnob
from trace_vc.core.types import ConversionParams, Preset, VoiceId
from trace_vc.infer.worker import ConversionJob
from trace_vc.ui.bridge import (
    AddVoice,
    RemoveVoice,
    ResetTuning,
    SelectVoice,
    SetEffectsEnabled,
    SetPreset,
    SetTuningValue,
    TuningUpdate,
    VoicesUpdate,
)


def _add(rig: Rig, root: Path, name: str) -> VoiceId:
    path = write_clip(root / f"{name}.wav", speech_like(8.0, 44100, 1.0), 44100)
    rig.command(AddVoice(name, path))
    rig.settle(lambda: not rig.app.controller.adding_voice)
    rig.ui.pump()
    voice_id = rig.app.controller.settings.voice_id
    assert voice_id is not None
    assert rig.ui.tuning == TuningUpdate(voice_id, NEUTRAL_TUNING, rig.app.controller.settings.preset)
    return voice_id


def _saved(root: Path) -> dict[str, Any]:
    saved: dict[str, Any] = json.loads((root / ".devdata" / "settings.json").read_text(encoding="utf-8"))
    return saved


def _capture(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> list[ConversionJob]:
    jobs: list[ConversionJob] = []
    submit = rig.app.worker.submit

    def record(job: ConversionJob) -> bool:
        jobs.append(job)
        return submit(job)

    monkeypatch.setattr(rig.app.worker, "submit", record)
    return jobs


def _take(rig: Rig) -> None:
    rig.press()
    rig.seconds(1.0)
    rig.release()


def test_slider_value_reaches_the_next_job_and_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = make_rig(tmp_path)
    try:
        ada = _add(rig, tmp_path, "Ada")
        jobs = _capture(rig, monkeypatch)
        rig.command(SetTuningValue(ada, TuningKnob.SIMILARITY, 0.85))
        rig.ui.pump()
        assert rig.ui.tuning == TuningUpdate(ada, VoiceTuning(similarity=0.85), Preset.LIGHT)
        assert _saved(tmp_path)["tuning"][ada]["similarity"] == 0.85
        _take(rig)
        assert jobs[0].params == ConversionParams(0.85, 10, 0.0, 1.0)
    finally:
        rig.shutdown()


def test_switch_reset_effects_and_preset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = make_rig(tmp_path)
    try:
        ada = _add(rig, tmp_path, "Ada")
        ben = _add(rig, tmp_path, "Ben")
        jobs = _capture(rig, monkeypatch)
        for knob, value in (
            (TuningKnob.PITCH, 3.0),
            (TuningKnob.SPEED, 1.2),
            (TuningKnob.SIMILARITY, 0.5),
            (TuningKnob.STEPS, 20),
        ):
            rig.command(SetTuningValue(ada, knob, value))
        rig.command(SetEffectsEnabled(ada, False))
        rig.command(SelectVoice(ada))
        rig.ui.pump()
        assert rig.ui.tuning == TuningUpdate(ada, VoiceTuning(0.5, 20, 3.0, 1.2, False), Preset.LIGHT)
        _take(rig)
        assert jobs[-1].params == ConversionParams(0.5, 20, 0.0, 1.0)
        rig.play_out()
        rig.command(SelectVoice(ben))
        rig.ui.pump()
        assert rig.ui.tuning == TuningUpdate(ben, NEUTRAL_TUNING, Preset.LIGHT)
        _take(rig)
        assert jobs[-1].params == ConversionParams(0.7, 10, 0.0, 1.0)
        rig.play_out()
        rig.command(SelectVoice(ada))
        rig.ui.pump()
        assert rig.ui.tuning == TuningUpdate(ada, VoiceTuning(0.5, 20, 3.0, 1.2, False), Preset.LIGHT)
        rig.command(SetPreset(Preset.QUALITY))
        rig.ui.pump()
        assert rig.ui.tuning == TuningUpdate(ada, VoiceTuning(0.5, 20, 3.0, 1.2, False), Preset.QUALITY)
        rig.command(SetTuningValue(ben, TuningKnob.PITCH, 2.0))
        rig.command(ResetTuning(ada))
        assert tuning_for(rig.app.controller.settings, ada) == VoiceTuning(effects_enabled=False)
        assert tuning_for(rig.app.controller.settings, ben) == VoiceTuning(pitch_semitones=2.0)
        assert _saved(tmp_path)["tuning"][ada]["effects_enabled"] is False
        rig.command(SelectVoice(ben))
        rig.ui.pump()
        assert rig.ui.tuning == TuningUpdate(ben, VoiceTuning(pitch_semitones=2.0), Preset.QUALITY)
        _take(rig)
        assert jobs[-1].params == ConversionParams(0.7, 30, 2.0, 1.0)
        rig.play_out()
        rig.command(ResetTuning(ben))
        assert ben not in _saved(tmp_path)["tuning"]
    finally:
        rig.shutdown()


def test_selection_acknowledges_voice_before_tuning(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    try:
        ada = _add(rig, tmp_path, "Ada")
        charlie = _add(rig, tmp_path, "Charlie")
        rig.app.bridge.drain()
        rig.command(SelectVoice(ada))
        rig.command(SelectVoice(charlie))
        updates = rig.app.bridge.drain()
        voices = tuple(rig.app.controller.voices.list_voices())
        assert (ada, "Ada") in voices and (charlie, "Charlie") in voices
        assert rig.app.controller.voices_update() == VoicesUpdate(voices, charlie, selection_ack=False)
        assert updates == [
            VoicesUpdate(voices, ada, selection_ack=True),
            TuningUpdate(ada, NEUTRAL_TUNING, Preset.LIGHT),
            VoicesUpdate(voices, charlie, selection_ack=True),
            TuningUpdate(charlie, NEUTRAL_TUNING, Preset.LIGHT),
        ]
    finally:
        rig.shutdown()


def test_change_during_conversion_applies_to_next_take(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    GatedEngine.RELEASE.clear()
    rig = make_rig(tmp_path, engine="gated")
    try:
        ada = _add(rig, tmp_path, "Ada")
        jobs = _capture(rig, monkeypatch)
        _take(rig)
        rig.command(SetTuningValue(ada, TuningKnob.STEPS, 20))
        assert jobs[0].params is not None and jobs[0].params.steps == 10
        GatedEngine.RELEASE.set()
        rig.settle(lambda: rig.app.controller.session.playing)
        rig.play_out()
        _take(rig)
        assert jobs[1].params is not None and jobs[1].params.steps == 20
    finally:
        GatedEngine.RELEASE.set()
        rig.shutdown()


def test_remove_failure_and_stale_commands_preserve_tuning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(tmp_path)
    try:
        ada = _add(rig, tmp_path, "Ada")
        rig.command(SetTuningValue(ada, TuningKnob.PITCH, 2.0))
        remove = rig.app.controller.voices.remove

        def fail(_voice_id: VoiceId) -> None:
            raise OSError("failed")

        monkeypatch.setattr(rig.app.controller.voices, "remove", fail)
        rig.command(RemoveVoice(ada))
        assert tuning_for(rig.app.controller.settings, ada) == VoiceTuning(pitch_semitones=2.0)
        assert ada in _saved(tmp_path)["tuning"]
        monkeypatch.setattr(rig.app.controller.voices, "remove", remove)
        rig.command(RemoveVoice(ada))
        rig.ui.pump()
        assert ada not in _saved(tmp_path)["tuning"]
        assert rig.ui.tuning == TuningUpdate(None, NEUTRAL_TUNING, Preset.LIGHT)
        rig.ui.voices = ((ada, "Ada"),)
        rig.ui.selected_voice = ada
        rig.command(SelectVoice(ada))
        rig.ui.pump()
        assert rig.ui.tuning == TuningUpdate(None, NEUTRAL_TUNING, Preset.LIGHT)
        assert not rig.ui.voices and rig.ui.selected_voice is None
        rig.command(SetTuningValue(ada, TuningKnob.PITCH, 3.0))
        rig.ui.pump()
        assert rig.app.controller.settings.tuning == ()
        assert rig.ui.tuning == TuningUpdate(None, NEUTRAL_TUNING, Preset.LIGHT)
    finally:
        rig.shutdown()


def test_tuning_persists_across_builds(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    try:
        ada = _add(rig, tmp_path, "Ada")
        rig.command(SetTuningValue(ada, TuningKnob.PITCH, 2.0))
    finally:
        rig.shutdown()
    again = make_rig(tmp_path)
    try:
        assert tuning_for(again.app.controller.settings, ada) == VoiceTuning(pitch_semitones=2.0)
    finally:
        again.shutdown()


def test_v2_settings_start_with_empty_tuning(tmp_path: Path) -> None:
    data = tmp_path / ".devdata"
    data.mkdir()
    fixture = Path("tests/fixtures/settings/settings_v2_full.json")
    # The fixture names real-machine devices; point them at the rig's fake backend so the app reaches Ready.
    text = (
        fixture.read_text(encoding="utf-8")
        .replace("Microphone (Fixture Mic)", "Microphone (Fake Real Mic)")
        .replace("Speakers (Fixture)", "Headphones (Fake)")
    )
    (data / "settings.json").write_text(text, encoding="utf-8")
    rig = make_rig(tmp_path)
    try:
        assert rig.app.controller.settings.tuning == ()
        rig.ui.pump()
        assert not any("tuning" in notice.lower() for notice in rig.ui.notices)
    finally:
        rig.shutdown()
