"""The controller builds each ConversionJob from the selected voice's effective values."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from rig import make_rig

from trace_vc.app.controller import PLACEHOLDER_VOICE_ID
from trace_vc.core.settings import VoiceTuning, effective_values, with_tuning
from trace_vc.core.types import ConversionParams, Hz, Preset, Take, VoiceId
from trace_vc.infer.worker import ConversionJob

VOICE = VoiceId("v_0123456789ab")
OTHER = VoiceId("v_ba9876543210")


@pytest.mark.parametrize("preset", list(Preset))
def test_job_carries_effective_values_of_the_selected_voice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preset: Preset
) -> None:
    rig = make_rig(tmp_path)
    controller = rig.app.controller
    submitted: list[ConversionJob] = []

    def record(job: ConversionJob) -> bool:
        submitted.append(job)
        return True

    monkeypatch.setattr(rig.app.worker, "submit", record)
    monkeypatch.setattr(
        controller.voices, "load_reference", lambda _v: (np.zeros(100, np.float32), Hz(22050))
    )
    try:
        tuned = VoiceTuning(0.45, 22, 4.0, 1.25)
        settings = with_tuning(with_tuning(controller.settings, VOICE, tuned), OTHER, VoiceTuning(steps=7))
        controller.session.update_settings(replace(settings, voice_id=VOICE))
        controller.take = Take(np.zeros(4800, np.float32), Hz(48000))
        controller.submit_conversion(preset)
        controller.take = Take(np.zeros(4800, np.float32), Hz(48000))
        controller.session.update_settings(replace(controller.settings, voice_id=OTHER))
        controller.submit_conversion(preset)
        first, second = submitted
        assert (
            first.params
            == ConversionParams(*effective_values(tuned, preset))
            == ConversionParams(0.45, 22, 4.0, 1.25)
        )
        assert second.params is not None and second.params.steps == 7 and second.params.pitch_semitones == 0.0
        assert second.params.speed == 1.0
    finally:
        rig.shutdown()


def test_placeholder_ignores_stored_tuning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = make_rig(tmp_path)
    controller = rig.app.controller
    submitted: list[ConversionJob] = []

    def submit(job: ConversionJob) -> bool:
        submitted.append(job)
        return True

    monkeypatch.setattr(rig.app.worker, "submit", submit)
    try:
        settings = with_tuning(controller.settings, PLACEHOLDER_VOICE_ID, VoiceTuning(0.4, 20, 6.0, 1.2))
        controller.session.update_settings(replace(settings, voice_id=None))
        controller.take = Take(np.zeros(4800, np.float32), Hz(48000))
        controller.submit_conversion(Preset.LIGHT)
        assert submitted[0].params == ConversionParams(0.7, 10, 0.0, 1.0)
    finally:
        rig.shutdown()
