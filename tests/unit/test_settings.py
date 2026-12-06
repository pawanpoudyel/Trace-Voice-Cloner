from __future__ import annotations

from typing import Any

import pytest

from trace_vc.core.errors import SchemaTooNew, SettingsError
from trace_vc.core.settings import DEFAULTS, RealMicRef, Settings, to_dict, validate
from trace_vc.core.types import Chord, Preset, VoiceId

FULL: dict[str, Any] = {
    "schema_version": 3,
    "real_mic": {"name": "Microphone (FDUCE SL40 Audio Device)", "host_api": "Windows WASAPI"},
    "hotkey": {"vks": [120]},
    "preset": "light",
    "gain": {"virtual_mic": 1.0, "headphones": 0.8},
    "voice_id": "v_3f9a1c2e7b41",
    "sounds": True,
    "engine": "seed_vc",
    "headphones": None,
    "tuning": {},
}


def test_defaults() -> None:
    s = validate({"schema_version": 3})
    assert s == DEFAULTS
    assert s.real_mic is None and s.hotkey.vks == (120,) and s.preset is Preset.LIGHT
    assert (s.gain.virtual_mic, s.gain.headphones) == (1.0, 0.8)
    assert s.voice_id is None and s.sounds is True and s.engine == "seed_vc"


def test_round_trip() -> None:
    s = validate(FULL)
    assert s.real_mic == RealMicRef("Microphone (FDUCE SL40 Audio Device)", "Windows WASAPI")
    assert s.voice_id == VoiceId("v_3f9a1c2e7b41")
    assert to_dict(s) == FULL
    assert validate(to_dict(DEFAULTS)) == DEFAULTS


def test_clamps_and_repairs() -> None:
    raw = dict(
        FULL,
        gain={"virtual_mic": 7, "headphones": -2},
        preset="ultra",
        voice_id="../x",
        hotkey={"vks": [1, 2, 3, 4, 5]},
        sounds="yes",
        engine="Bad Name!",
        unknown="ignored",
    )
    s = validate(raw)
    assert (s.gain.virtual_mic, s.gain.headphones) == (1.0, 0.0)
    assert s.preset is Preset.LIGHT and s.voice_id is None
    assert s.hotkey == DEFAULTS.hotkey and s.sounds is True and s.engine == "seed_vc"


def test_gain_garbage_uses_default() -> None:
    s = validate(dict(FULL, gain={"virtual_mic": "loud", "headphones": float("nan")}))
    assert (s.gain.virtual_mic, s.gain.headphones) == (1.0, 0.8)
    assert validate(dict(FULL, gain="x")).gain == DEFAULTS.gain


def test_hotkey_normalised_and_real_mic_partial() -> None:
    s = validate(dict(FULL, hotkey={"vks": [86, 17]}, real_mic={"name": "x"}))
    assert s.hotkey == Chord((17, 86)) and s.real_mic is None


def test_quality_preset_and_sounds_off() -> None:
    s = validate(dict(FULL, preset="quality", sounds=False))
    assert s.preset is Preset.QUALITY and s.sounds is False
    assert isinstance(s, Settings)


def test_schema_versions() -> None:
    with pytest.raises(SchemaTooNew):
        validate({"schema_version": 4})
    for bad in ({}, {"schema_version": "1"}, {"schema_version": True}, {"schema_version": 0}):
        with pytest.raises(SettingsError):
            validate(bad)
