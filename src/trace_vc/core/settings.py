"""Settings (schema v2): frozen dataclass, validation with clamps, dict conversion."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from trace_vc.core.errors import InvalidChord, InvalidVoiceId, SchemaTooNew, SettingsError
from trace_vc.core.types import Chord, Gain, Preset, VoiceId, parse_voice_id

SCHEMA_VERSION = 2
DEFAULT_ENGINE = "seed_vc"
_ENGINE_RE = re.compile(r"^[a-z0-9_]{1,40}$")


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
class Settings:
    real_mic: RealMicRef | None = None
    hotkey: Chord = field(default_factory=lambda: Chord((120,)))  # F9
    preset: Preset = Preset.LIGHT
    gain: Gains = field(default_factory=Gains)
    voice_id: VoiceId | None = None
    sounds: bool = True
    engine: str = DEFAULT_ENGINE
    headphones: HeadphonesRef | None = None  # None = "System default" (follows the Windows default output)


DEFAULTS = Settings()


@dataclass(frozen=True)
class LoadResult:
    """What a SettingsStore returns: the settings plus one human notice line (or None when all is well)."""

    settings: Settings
    notice: str | None = None


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _clamp_gain(value: object, default: Gain) -> Gain:
    if not _is_number(value):
        return default
    assert isinstance(value, int | float)
    return Gain(min(1.0, max(0.0, float(value))))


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
    )


def to_dict(settings: Settings) -> dict[str, Any]:
    """The schema-v2 JSON shape."""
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
    }
