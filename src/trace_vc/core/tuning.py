"""Pure helpers for the per-voice tuning controls."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

from trace_vc.core.settings import (
    DEFAULT_SIMILARITY,
    NEUTRAL_PITCH,
    NEUTRAL_SPEED,
    PITCH_RANGE,
    PRESET_STEPS,
    SIMILARITY_RANGE,
    SPEED_RANGE,
    STEPS_RANGE,
    VoiceTuning,
    effective_values,
)
from trace_vc.core.types import Preset


class TuningKnob(Enum):
    SIMILARITY = "similarity"
    STEPS = "steps"
    PITCH = "pitch_semitones"
    SPEED = "speed"


@dataclass(frozen=True)
class KnobSpec:
    label: str
    bounds: tuple[float, float]
    step: float
    unit: str


KNOBS: dict[TuningKnob, KnobSpec] = {
    TuningKnob.SIMILARITY: KnobSpec("Similarity", SIMILARITY_RANGE, 0.05, ""),
    TuningKnob.STEPS: KnobSpec("Steps", STEPS_RANGE, 1, ""),
    TuningKnob.PITCH: KnobSpec("Pitch", PITCH_RANGE, 0.5, " st"),
    TuningKnob.SPEED: KnobSpec("Speed", SPEED_RANGE, 0.05, "\u00d7"),
}
PITCH_WARN_SEMITONES = 6.0
STEPS_WARN_ABOVE = PRESET_STEPS[Preset.QUALITY]


def default_for(knob: TuningKnob, preset: Preset) -> float:
    return {
        TuningKnob.SIMILARITY: DEFAULT_SIMILARITY,
        TuningKnob.STEPS: PRESET_STEPS[preset],
        TuningKnob.PITCH: NEUTRAL_PITCH,
        TuningKnob.SPEED: NEUTRAL_SPEED,
    }[knob]


def override_of(tuning: VoiceTuning, knob: TuningKnob) -> float | None:
    return {
        TuningKnob.SIMILARITY: tuning.similarity,
        TuningKnob.STEPS: tuning.steps,
        TuningKnob.PITCH: tuning.pitch_semitones,
        TuningKnob.SPEED: tuning.speed,
    }[knob]


def effective_of(tuning: VoiceTuning, knob: TuningKnob, preset: Preset) -> float:
    return effective_values(tuning, preset)[list(TuningKnob).index(knob)]


def set_override(tuning: VoiceTuning, knob: TuningKnob, value: float, preset: Preset) -> VoiceTuning:
    if not isinstance(value, int) and not math.isfinite(value):
        return tuning
    spec = KNOBS[knob]
    clamped = min(spec.bounds[1], max(spec.bounds[0], value))
    snapped = round(round(clamped / spec.step) * spec.step, 2)
    stored = None if snapped == default_for(knob, preset) else snapped
    if knob is TuningKnob.STEPS and stored is not None:
        stored = int(stored)
    fields: dict[str, Any] = {knob.value: stored}
    return replace(tuning, **fields)


def reset_overrides(tuning: VoiceTuning) -> VoiceTuning:
    return VoiceTuning(effects_enabled=tuning.effects_enabled)


def format_value(knob: TuningKnob, value: float) -> str:
    if knob is TuningKnob.STEPS:
        return f"{value:.0f}"
    if knob is TuningKnob.PITCH:
        return "0 st" if value == 0 else f"{value:+.1f} st"
    return f"{value:.2f}{KNOBS[knob].unit}"
