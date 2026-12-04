"""Seed-VC presets: one model; the quality knob is the number of diffusion steps (ADR 0002)."""

from __future__ import annotations

from dataclasses import dataclass

from trace_vc.core.types import Preset


@dataclass(frozen=True)
class SeedVcPreset:
    diffusion_steps: int
    cfg_rate: float


PRESETS: dict[Preset, SeedVcPreset] = {
    Preset.LIGHT: SeedVcPreset(diffusion_steps=10, cfg_rate=0.7),
    Preset.QUALITY: SeedVcPreset(diffusion_steps=30, cfg_rate=0.7),
}
