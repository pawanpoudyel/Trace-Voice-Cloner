"""Settings (schema v3): frozen dataclass, validation with clamps, dict conversion, per-voice tuning."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from trace_vc.core.errors import InvalidChord, InvalidVoiceId, SchemaTooNew, SettingsError
from trace_vc.core.types import Chord, Gain, Preset, VoiceId, parse_voice_id

SCHEMA_VERSION = 3
DEFAULT_ENGINE = "seed_vc"
_ENGINE_RE = re.compile(r"^[a-z0-9_]{1,40}$")

# Per-voice tuning: the single source of the preset defaults and the allowed ranges.
DEFAULT_SIMILARITY = 0.7  # guidance / cfg_rate for every preset
PRESET_STEPS: dict[Preset, int] = {Preset.LIGHT: 10, Preset.QUALITY: 30}  # diffusion steps per preset
SIMILARITY_RANGE = (0.3, 1.0)
STEPS_RANGE = (5, 40)
PITCH_RANGE = (-12.0, 12.0)  # semitones
SPEED_RANGE = (0.7, 1.3)  # length-adjust factor
NEUTRAL_PITCH = 0.0
NEUTRAL_SPEED = 1.0


@dataclass(frozen=True)
class RealMicRef:
    """A real mic identified by name plus host API (PortAudio indices are not stable)."""

    name: str
    host_api: str


@dataclass(frozen=True)
class HeadphonesRef:
    """A named headphones output (name plus host API). `Settings.headphones = None` means "System default"."""

    name: str
    host_api: str


@dataclass(frozen=True)
class Gains:
    virtual_mic: Gain = Gain(1.0)  # noqa: RUF009
    headphones: Gain = Gain(0.8)  # noqa: RUF009


@dataclass(frozen=True)
class VoiceTuning:
    """One voice's remembered tuning. `None` means "use the preset default" (pitch/speed: neutral).

    `effects_enabled=False` switches only pitch and speed off (see `effective_values`).
    """

    similarity: float | None = None
    steps: int | None = None
    pitch_semitones: float | None = None
    speed: float | None = None
    effects_enabled: bool = True


NEUTRAL_TUNING = VoiceTuning()


@dataclass(frozen=True)
class Settings:
    real_mic: RealMicRef | None = None
    hotkey: Chord = field(default_factory=lambda: Chord((120,)))  # F9
    preset: Preset = Preset.LIGHT
    gain: Gains = field(default_factory=Gains)
    voice_id: VoiceId | None = None
    sounds: bool = True
    engine: str = DEFAULT_ENGINE
    headphones: HeadphonesRef | None = None  # None = "System default" (follows the Windows default output)
    tuning: tuple[tuple[VoiceId, VoiceTuning], ...] = ()  # sorted by voice id; neutral entries are omitted


DEFAULTS = Settings()


@dataclass(frozen=True)
class LoadResult:
    """What a SettingsStore returns: the settings plus one human notice line (or None when all is well)."""

    settings: Settings
    notice: str | None = None


def _is_number(value: object) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)) or (
        isinstance(value, float) and math.isfinite(value)
    )


def _clamp_gain(value: object, default: Gain) -> Gain:
    if not _is_number(value):
        return default
    assert isinstance(value, int | float)
    return Gain(float(min(1.0, max(0.0, value))))


def _real_mic(raw: object) -> RealMicRef | None:
    if not isinstance(raw, Mapping):
        return None
    name, host_api = raw.get("name"), raw.get("host_api")
    if isinstance(name, str) and isinstance(host_api, str) and name and host_api:
        return RealMicRef(name, host_api)
    return None


def _headphones(raw: object) -> HeadphonesRef | None:
    ref = _real_mic(raw)  # same {name, host_api} shape
    return None if ref is None else HeadphonesRef(ref.name, ref.host_api)


def _hotkey(raw: object) -> Chord:
    if isinstance(raw, Mapping):
        vks = raw.get("vks")
        if isinstance(vks, list) and all(isinstance(v, int) and not isinstance(v, bool) for v in vks):
            try:
                return Chord.from_vks(vks)
            except InvalidChord:
                pass
    return DEFAULTS.hotkey


def _preset(raw: object) -> Preset:
    try:
        return Preset(raw)
    except ValueError:
        return DEFAULTS.preset


def _voice_id(raw: object) -> VoiceId | None:
    if not isinstance(raw, str):
        return None
    try:
        return parse_voice_id(raw)
    except InvalidVoiceId:
        return None


def _clamp(value: float, bounds: tuple[float, float]) -> float:
    return min(bounds[1], max(bounds[0], value))


def _opt_float(raw: object, bounds: tuple[float, float]) -> float | None:
    if not _is_number(raw):
        return None
    assert isinstance(raw, int | float)
    return float(_clamp(raw, bounds))


def _opt_steps(raw: object) -> int | None:
    if not _is_number(raw):
        return None
    assert isinstance(raw, int | float)
    return int(_clamp(round(raw), (float(STEPS_RANGE[0]), float(STEPS_RANGE[1]))))


def clamp_tuning(tuning: VoiceTuning) -> VoiceTuning:
    """Clamp every override into its allowed range; a non-finite override becomes `None`."""
    enabled = tuning.effects_enabled if isinstance(tuning.effects_enabled, bool) else True
    return VoiceTuning(
        similarity=_opt_float(tuning.similarity, SIMILARITY_RANGE),
        steps=_opt_steps(tuning.steps),
        pitch_semitones=_opt_float(tuning.pitch_semitones, PITCH_RANGE),
        speed=_opt_float(tuning.speed, SPEED_RANGE),
        effects_enabled=enabled,
    )


def _tuning_entry(raw: object) -> VoiceTuning:
    if not isinstance(raw, Mapping):
        return NEUTRAL_TUNING
    enabled = raw.get("effects_enabled")
    return VoiceTuning(
        similarity=_opt_float(raw.get("similarity"), SIMILARITY_RANGE),
        steps=_opt_steps(raw.get("steps")),
        pitch_semitones=_opt_float(raw.get("pitch_semitones"), PITCH_RANGE),
        speed=_opt_float(raw.get("speed"), SPEED_RANGE),
        effects_enabled=enabled if isinstance(enabled, bool) else True,
    )


def _tuning_map(raw: object) -> tuple[tuple[VoiceId, VoiceTuning], ...]:
    """Repair the stored mapping: bad ids dropped, bad or out-of-range values repaired, neutral omitted."""
    if not isinstance(raw, Mapping):
        return ()
    entries: dict[VoiceId, VoiceTuning] = {}
    for key, value in raw.items():
        voice_id = _voice_id(key)
        if voice_id is None:
            continue
        tuning = _tuning_entry(value)
        if tuning != NEUTRAL_TUNING:
            entries[voice_id] = tuning
    return tuple(sorted(entries.items()))


def tuning_for(settings: Settings, voice_id: VoiceId) -> VoiceTuning:
    """The voice's tuning, or the neutral `VoiceTuning()` when none is stored."""
    for stored_id, tuning in settings.tuning:
        if stored_id == voice_id:
            return tuning
    return NEUTRAL_TUNING


def with_tuning(settings: Settings, voice_id: VoiceId, tuning: VoiceTuning) -> Settings:
    """Settings with this voice's tuning replaced (clamped; neutral tuning removes the entry)."""
    entries = {k: v for k, v in settings.tuning if k != voice_id}
    clamped = clamp_tuning(tuning)
    if clamped != NEUTRAL_TUNING:
        entries[voice_id] = clamped
    return replace(settings, tuning=tuple(sorted(entries.items())))


def without_voice(settings: Settings, voice_id: VoiceId) -> Settings:
    """Settings with this voice's tuning forgotten (call after a confirmed Remove, I5)."""
    return replace(settings, tuning=tuple((k, v) for k, v in settings.tuning if k != voice_id))


def effective_values(tuning: VoiceTuning, preset: Preset) -> tuple[float, int, float, float]:
    """(similarity, steps, pitch_semitones, speed) to convert with.

    `None` overrides take the preset defaults (pitch 0.0, speed 1.0); `effects_enabled=False`
    forces pitch 0.0 and speed 1.0 whatever is stored. Similarity and steps are never affected by it.
    """
    similarity = DEFAULT_SIMILARITY if tuning.similarity is None else tuning.similarity
    steps = PRESET_STEPS[preset] if tuning.steps is None else tuning.steps
    if not tuning.effects_enabled:
        return similarity, steps, NEUTRAL_PITCH, NEUTRAL_SPEED
    pitch = NEUTRAL_PITCH if tuning.pitch_semitones is None else tuning.pitch_semitones
    speed = NEUTRAL_SPEED if tuning.speed is None else tuning.speed
    return similarity, steps, pitch, speed


def validate(raw: Mapping[str, Any]) -> Settings:
    """Build Settings from a parsed JSON dict; repair bad fields, reject bad schema versions."""
    version = raw.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise SettingsError("schema_version missing or not an integer")
    if version > SCHEMA_VERSION:
        raise SchemaTooNew(f"settings schema {version} is newer than {SCHEMA_VERSION}")
    if version < SCHEMA_VERSION:
        raise SettingsError(f"settings schema {version} needs migration")
    gain_raw = raw.get("gain")
    gain_map: Mapping[str, Any] = gain_raw if isinstance(gain_raw, Mapping) else {}
    engine = raw.get("engine")
    sounds = raw.get("sounds")
    return Settings(
        real_mic=_real_mic(raw.get("real_mic")),
        hotkey=_hotkey(raw.get("hotkey")),
        preset=_preset(raw.get("preset")),
        gain=Gains(
            virtual_mic=_clamp_gain(gain_map.get("virtual_mic"), DEFAULTS.gain.virtual_mic),
            headphones=_clamp_gain(gain_map.get("headphones"), DEFAULTS.gain.headphones),
        ),
        voice_id=_voice_id(raw.get("voice_id")),
        sounds=sounds if isinstance(sounds, bool) else DEFAULTS.sounds,
        engine=engine if isinstance(engine, str) and _ENGINE_RE.fullmatch(engine) else DEFAULT_ENGINE,
        headphones=_headphones(raw.get("headphones")),
        tuning=_tuning_map(raw.get("tuning")),
    )


def to_dict(settings: Settings) -> dict[str, Any]:
    """The schema-v3 JSON shape."""
    real_mic = settings.real_mic
    headphones = settings.headphones
    return {
        "schema_version": SCHEMA_VERSION,
        "real_mic": None if real_mic is None else {"name": real_mic.name, "host_api": real_mic.host_api},
        "hotkey": {"vks": list(settings.hotkey.vks)},
        "preset": settings.preset.value,
        "gain": {
            "virtual_mic": float(settings.gain.virtual_mic),
            "headphones": float(settings.gain.headphones),
        },
        "voice_id": settings.voice_id,
        "sounds": settings.sounds,
        "engine": settings.engine,
        "headphones": None
        if headphones is None
        else {"name": headphones.name, "host_api": headphones.host_api},
        "tuning": {
            voice_id: {
                "similarity": t.similarity,
                "steps": t.steps,
                "pitch_semitones": t.pitch_semitones,
                "speed": t.speed,
                "effects_enabled": t.effects_enabled,
            }
            for voice_id, t in settings.tuning
        },
    }
