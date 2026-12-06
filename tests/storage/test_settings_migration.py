"""Settings schema v1 -> v2 (D40 headphones): every old value kept, new key defaulted, backup first."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

from trace_vc.core.settings import (
    DEFAULTS,
    SCHEMA_VERSION,
    HeadphonesRef,
    RealMicRef,
    VoiceTuning,
    tuning_for,
    validate,
    with_tuning,
)
from trace_vc.core.types import Chord, Gain, Preset, VoiceId
from trace_vc.storage.settings import SettingsStore

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "settings" / "settings_v1_full.json"


def test_v1_settings_migrate_to_v2_keeping_every_value(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "settings.json")
    voices = tmp_path / "voices" / "v_3f9a1c2e7b41"
    voices.mkdir(parents=True)
    (voices / "voice.json").write_text("{}", encoding="utf-8")
    result = SettingsStore(tmp_path).load()
    assert result.notice is None
    s = result.settings
    assert s.real_mic == RealMicRef("Microphone (Fixture Mic)", "Windows WASAPI")
    assert s.hotkey == Chord((16, 17, 86))
    assert s.preset is Preset.QUALITY
    assert (s.gain.virtual_mic, s.gain.headphones) == (Gain(0.4), Gain(0.65))
    assert s.voice_id == VoiceId("v_3f9a1c2e7b41") and s.sounds is False and s.engine == "identity"
    assert s.headphones is None  # new key defaults to "System default"
    backups = list((tmp_path / "_backup").glob("1-*"))
    assert len(backups) == 1  # data\ was copied before migrating
    assert (backups[0] / "settings.json").is_file() and (backups[0] / "voices" / "v_3f9a1c2e7b41").is_dir()


def test_saved_file_is_current_with_headphones(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "settings.json")
    store = SettingsStore(tmp_path)
    store.save(replace(store.load().settings, headphones=HeadphonesRef("Speakers (X)", "Windows WASAPI")))
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["schema_version"] == SCHEMA_VERSION == 3
    assert saved["headphones"] == {"name": "Speakers (X)", "host_api": "Windows WASAPI"}
    assert store.load().settings.headphones == HeadphonesRef("Speakers (X)", "Windows WASAPI")


def test_default_headphones_is_null_and_bad_values_repair_to_default() -> None:
    assert DEFAULTS.headphones is None
    base = {"schema_version": 3}
    assert validate({**base, "headphones": None}).headphones is None
    assert validate({**base, "headphones": {"name": "", "host_api": "x"}}).headphones is None
    assert validate({**base, "headphones": "Speakers"}).headphones is None


V2_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "settings" / "settings_v2_full.json"


def test_v2_settings_migrate_to_v3_with_empty_tuning(tmp_path: Path) -> None:
    shutil.copy(V2_FIXTURE, tmp_path / "settings.json")
    result = SettingsStore(tmp_path).load()
    assert result.notice is None
    s = result.settings
    assert s.tuning == () and tuning_for(s, VoiceId("v_3f9a1c2e7b41")) == VoiceTuning()
    assert s.preset is Preset.QUALITY and s.hotkey == Chord((16, 17, 86)) and s.engine == "identity"
    assert s.headphones == HeadphonesRef("Speakers (Fixture)", "Windows WASAPI")
    assert len(list((tmp_path / "_backup").glob("2-*"))) == 1


def test_v1_chain_reaches_v3_and_tuning_persists(tmp_path: Path) -> None:
    shutil.copy(FIXTURE, tmp_path / "settings.json")
    store = SettingsStore(tmp_path)
    vid = VoiceId("v_3f9a1c2e7b41")
    store.save(with_tuning(store.load().settings, vid, VoiceTuning(similarity=0.9, steps=25)))
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["schema_version"] == 3 and saved["tuning"][vid]["steps"] == 25
    assert tuning_for(SettingsStore(tmp_path).load().settings, vid) == VoiceTuning(similarity=0.9, steps=25)


def test_load_clamps_large_json_integers(tmp_path: Path) -> None:
    large = 10**309
    vid = VoiceId("v_3f9a1c2e7b41")
    raw = {
        "schema_version": 3,
        "gain": {"virtual_mic": large, "headphones": -large},
        "tuning": {vid: {"similarity": large, "steps": large, "pitch_semitones": -large, "speed": large}},
    }
    (tmp_path / "settings.json").write_text(json.dumps(raw), encoding="utf-8")
    store = SettingsStore(tmp_path)
    result = store.load()
    assert result.notice is None
    assert result.settings.gain.virtual_mic == 1.0 and result.settings.gain.headphones == 0.0
    assert tuning_for(result.settings, vid) == VoiceTuning(
        similarity=1.0, steps=40, pitch_semitones=-12.0, speed=1.3
    )
    assert store.check() is None
