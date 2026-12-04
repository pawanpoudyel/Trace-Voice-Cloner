from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from trace_vc.core.settings import DEFAULTS
from trace_vc.core.types import Preset
from trace_vc.storage.settings import SettingsStore


def test_missing_file_gives_defaults_without_notice(tmp_path: Path) -> None:
    result = SettingsStore(tmp_path).load()
    assert result.settings == DEFAULTS and result.notice is None


def test_round_trip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path)
    changed = replace(DEFAULTS, preset=Preset.QUALITY, sounds=False)
    store.save(changed)
    result = SettingsStore(tmp_path).load()
    assert result.settings == changed and result.notice is None


def test_corrupt_file_kept_as_bak_with_one_notice(tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    store = SettingsStore(tmp_path)
    result = store.load()
    assert result.settings == DEFAULTS
    assert result.notice is not None and "\n" not in result.notice
    backups = list(tmp_path.glob("settings.json.bak-*"))
    assert len(backups) == 1 and backups[0].read_text() == "{not json"
    assert not (tmp_path / "settings.json").exists()
    assert store.load().notice is None  # second start: clean


def test_invalid_schema_version_treated_as_corrupt(tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text('{"schema_version": "x"}', encoding="utf-8")
    result = SettingsStore(tmp_path).load()
    assert result.notice is not None and list(tmp_path.glob("settings.json.bak-*"))


def test_newer_schema_defaults_and_never_overwritten(tmp_path: Path) -> None:
    original = '{"schema_version": 99, "future": true}'
    (tmp_path / "settings.json").write_text(original, encoding="utf-8")
    store = SettingsStore(tmp_path)
    result = store.load()
    assert result.settings == DEFAULTS and result.notice is not None
    store.save(replace(DEFAULTS, sounds=False))
    assert (tmp_path / "settings.json").read_text() == original
    assert not list(tmp_path.glob("settings.json.bak-*"))


def test_reset_moves_aside(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path)
    store.save(DEFAULTS)
    backup = store.reset()
    assert backup is not None and backup.is_file()
    assert store.load().settings == DEFAULTS
    assert store.reset() is None


def test_check_is_non_mutating(tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text("nope", encoding="utf-8")
    assert SettingsStore(tmp_path).check() is not None
    assert (tmp_path / "settings.json").exists()
