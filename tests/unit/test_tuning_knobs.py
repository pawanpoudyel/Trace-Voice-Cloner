"""Per-voice tuning control values and presentation."""

from dataclasses import replace

import pytest

from trace_vc.core.settings import (
    PITCH_RANGE,
    SIMILARITY_RANGE,
    SPEED_RANGE,
    STEPS_RANGE,
    VoiceTuning,
    effective_values,
)
from trace_vc.core.tuning import (
    KNOBS,
    TuningKnob,
    default_for,
    effective_of,
    format_value,
    override_of,
    reset_overrides,
    set_override,
)
from trace_vc.core.types import Preset


def test_knobs_match_settings_ranges() -> None:
    assert [(KNOBS[k].bounds, KNOBS[k].step) for k in TuningKnob] == [
        (SIMILARITY_RANGE, 0.05),
        (STEPS_RANGE, 1),
        (PITCH_RANGE, 0.5),
        (SPEED_RANGE, 0.05),
    ]


@pytest.mark.parametrize("preset, steps", [(Preset.LIGHT, 10), (Preset.QUALITY, 30)])
def test_default_for_each_preset(preset: Preset, steps: int) -> None:
    assert tuple(default_for(k, preset) for k in TuningKnob) == (0.7, steps, 0.0, 1.0)


@pytest.mark.parametrize("preset", list(Preset))
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("tuning", [VoiceTuning(), VoiceTuning(0.5, 20, -2.5, 1.1)])
def test_effective_of_agrees_with_effective_values(
    preset: Preset, enabled: bool, tuning: VoiceTuning
) -> None:
    tuning = replace(tuning, effects_enabled=enabled)
    assert tuple(effective_of(tuning, k, preset) for k in TuningKnob) == effective_values(tuning, preset)


def test_set_override_snaps_and_clamps() -> None:
    tuning = VoiceTuning()
    for knob, value in zip(TuningKnob, (0.83, 41.6, 2.26, 0.1), strict=True):
        tuning = set_override(tuning, knob, value, Preset.LIGHT)
    assert tuning == VoiceTuning(similarity=0.85, steps=40, pitch_semitones=2.5, speed=0.7)
    assert tuple(override_of(tuning, k) for k in TuningKnob) == (0.85, 40, 2.5, 0.7)


def test_set_override_equal_to_default_is_none() -> None:
    tuning = VoiceTuning(steps=20, similarity=0.5, speed=1.1)
    assert set_override(tuning, TuningKnob.STEPS, 10, Preset.LIGHT).steps is None
    assert set_override(tuning, TuningKnob.STEPS, 10, Preset.QUALITY).steps == 10
    assert set_override(tuning, TuningKnob.SIMILARITY, 0.7, Preset.LIGHT).similarity is None
    assert set_override(tuning, TuningKnob.SPEED, 1.0, Preset.LIGHT).speed is None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_override_is_ignored(value: float) -> None:
    tuning = VoiceTuning(similarity=0.5)
    assert set_override(tuning, TuningKnob.SIMILARITY, value, Preset.LIGHT) == tuning


def test_large_integer_override_is_clamped() -> None:
    assert set_override(VoiceTuning(), TuningKnob.PITCH, -(10**309), Preset.LIGHT).pitch_semitones == -12.0


def test_reset_overrides_keeps_switch() -> None:
    assert reset_overrides(VoiceTuning(0.5, 20, -2.5, 1.1, False)) == VoiceTuning(effects_enabled=False)


@pytest.mark.parametrize(
    "knob, value, expected",
    [
        (TuningKnob.SIMILARITY, 0.85, "0.85"),
        (TuningKnob.STEPS, 30, "30"),
        (TuningKnob.PITCH, 2.0, "+2.0 st"),
        (TuningKnob.PITCH, 0, "0 st"),
        (TuningKnob.PITCH, -12, "-12.0 st"),
        (TuningKnob.SPEED, 1.1, "1.10\u00d7"),
    ],
)
def test_format_value(knob: TuningKnob, value: float, expected: str) -> None:
    assert format_value(knob, value) == expected
