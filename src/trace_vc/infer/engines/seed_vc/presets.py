"""Seed-VC presets: one model; the quality knob is the number of diffusion steps (ADR 0002)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from trace_vc.core.settings import (
    DEFAULT_SIMILARITY,
    NEUTRAL_PITCH,
    NEUTRAL_SPEED,
    PITCH_RANGE,
    PRESET_STEPS,
    SIMILARITY_RANGE,
    SPEED_RANGE,
    STEPS_RANGE,
)
from trace_vc.core.types import ConversionParams, Preset


@dataclass(frozen=True)
class SeedVcPreset:
    diffusion_steps: int
    cfg_rate: float


PRESETS: dict[Preset, SeedVcPreset] = {  # numbers live in core.settings (single source)
    preset: SeedVcPreset(diffusion_steps=steps, cfg_rate=DEFAULT_SIMILARITY)
    for preset, steps in PRESET_STEPS.items()
}


@dataclass(frozen=True)
class SeedVcKnobs:
    """What one conversion runs with, after clamping."""

    diffusion_steps: int
    cfg_rate: float
    pitch_semitones: float
    speed: float


def _bounded(value: float, bounds: tuple[float, float], fallback: float) -> float:
    if not isinstance(value, int) and not math.isfinite(value):
        return fallback
    return float(min(bounds[1], max(bounds[0], value)))


def resolve(preset: Preset, params: ConversionParams | None) -> SeedVcKnobs:
    """`params=None` gives the preset defaults (no pitch shift, speed 1.0); otherwise each value is clamped
    into its allowed range at this boundary (a non-finite value falls back to the preset default)."""
    base = PRESETS[preset]
    if params is None:
        return SeedVcKnobs(base.diffusion_steps, base.cfg_rate, NEUTRAL_PITCH, NEUTRAL_SPEED)
    steps = _bounded(params.steps, STEPS_RANGE, float(base.diffusion_steps))
    return SeedVcKnobs(
        diffusion_steps=round(steps),
        cfg_rate=_bounded(params.similarity, SIMILARITY_RANGE, base.cfg_rate),
        pitch_semitones=_bounded(params.pitch_semitones, PITCH_RANGE, NEUTRAL_PITCH),
        speed=_bounded(params.speed, SPEED_RANGE, NEUTRAL_SPEED),
    )
