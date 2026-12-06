"""Per-voice tuning (settings schema v3): helpers, repair and clamping, JSON round trip."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from trace_vc.core.settings import (
    DEFAULT_SIMILARITY,
    DEFAULTS,
    NEUTRAL_TUNING,
    PRESET_STEPS,
    VoiceTuning,
    effective_values,
    to_dict,
    tuning_for,
    validate,
    with_tuning,
    without_voice,
)
from trace_vc.core.types import Preset, VoiceId

A = VoiceId("v_3f9a1c2e7b41")
B = VoiceId("v_0123456789ab")
TUNED = VoiceTuning(similarity=0.5, steps=20, pitch_semitones=-2.5, speed=1.1, effects_enabled=False)


def test_neutral_when_absent_and_default_has_no_tuning() -> None:
    assert DEFAULTS.tuning == () and tuning_for(DEFAULTS, A) == VoiceTuning() == NEUTRAL_TUNING


def test_with_tuning_sets_replaces_and_isolates_voices() -> None:
    s = with_tuning(with_tuning(DEFAULTS, A, TUNED), B, VoiceTuning(speed=0.9))
    assert tuning_for(s, A) == TUNED and tuning_for(s, B) == VoiceTuning(speed=0.9)
    s = with_tuning(s, A, VoiceTuning(steps=8))
    assert tuning_for(s, A) == VoiceTuning(steps=8) and tuning_for(s, B) == VoiceTuning(speed=0.9)


def test_reset_is_neutral_tuning_and_drops_only_that_entry() -> None:
    s = with_tuning(with_tuning(DEFAULTS, A, TUNED), B, TUNED)
    s = with_tuning(s, A, VoiceTuning())  # Explicit neutral tuning drops the entry
    assert tuning_for(s, A) == NEUTRAL_TUNING and tuning_for(s, B) == TUNED
    assert [k for k, _ in s.tuning] == [B]


def test_without_voice_forgets_only_that_voice() -> None:
    s = with_tuning(with_tuning(DEFAULTS, A, TUNED), B, TUNED)
    s = without_voice(s, A)
    assert tuning_for(s, A) == NEUTRAL_TUNING and tuning_for(s, B) == TUNED
    assert without_voice(DEFAULTS, A) == DEFAULTS


def test_with_tuning_clamps() -> None:
    t = VoiceTuning(similarity=9.0, steps=1, pitch_semitones=-99.0, speed=0.1)
    got = tuning_for(with_tuning(DEFAULTS, A, t), A)
    assert got == VoiceTuning(similarity=1.0, steps=5, pitch_semitones=-12.0, speed=0.7)
    assert tuning_for(with_tuning(DEFAULTS, A, VoiceTuning(steps=500, speed=5.0)), A) == VoiceTuning(
        steps=40, speed=1.3
    )


@pytest.mark.parametrize("preset", list(Preset))
def test_effective_values_defaults_per_preset(preset: Preset) -> None:
    assert effective_values(VoiceTuning(), preset) == (DEFAULT_SIMILARITY, PRESET_STEPS[preset], 0.0, 1.0)
    assert (DEFAULT_SIMILARITY, PRESET_STEPS[Preset.LIGHT], PRESET_STEPS[Preset.QUALITY]) == (0.7, 10, 30)


def test_effective_values_overrides_and_effects_switch() -> None:
    on = replace(TUNED, effects_enabled=True)
    assert effective_values(on, Preset.LIGHT) == (0.5, 20, -2.5, 1.1)
    # effects off: only pitch and speed go neutral; similarity and steps stay
    assert effective_values(TUNED, Preset.QUALITY) == (0.5, 20, 0.0, 1.0)


def test_json_round_trip_and_sorted_keys() -> None:
    s = with_tuning(with_tuning(DEFAULTS, B, VoiceTuning(speed=0.8)), A, TUNED)
    d = to_dict(s)
    assert list(d["tuning"]) == sorted([A, B])
    assert d["tuning"][A] == {
        "similarity": 0.5,
        "steps": 20,
        "pitch_semitones": -2.5,
        "speed": 1.1,
        "effects_enabled": False,
    }
    assert validate(json.loads(json.dumps(d))) == s


def test_stored_values_are_repaired() -> None:
    raw: dict[str, Any] = {
        "schema_version": 3,
        "tuning": {
            A: {
                "similarity": 5,
                "steps": 12.4,
                "pitch_semitones": "high",
                "speed": float("nan"),
                "effects_enabled": "no",
            },
            B: {"similarity": 0.4, "steps": True, "pitch_semitones": -50, "speed": 0.1},
            "../x": {"speed": 1.2},
            "v_aaaaaaaaaaaa": "junk",
            "v_bbbbbbbbbbbb": {"speed": None, "unknown": 1},
        },
    }
    s = validate(raw)
    assert tuning_for(s, A) == VoiceTuning(similarity=1.0, steps=12)
    assert tuning_for(s, B) == VoiceTuning(similarity=0.4, pitch_semitones=-12.0, speed=0.7)
    assert [k for k, _ in s.tuning] == sorted([A, B])  # neutral and junk entries are dropped
    assert validate({"schema_version": 3, "tuning": "x"}).tuning == ()
    assert validate({"schema_version": 3, "tuning": [1]}).tuning == ()
