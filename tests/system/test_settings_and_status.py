"""Settings persistence, corrupt-settings repair (acceptance 10), engine fallback, cable notice."""

from __future__ import annotations

import json
from pathlib import Path

from rig import make_rig

from trace_vc.core.types import Gain, Preset
from trace_vc.ui.bridge import SetHeadphonesGain, SetPreset, SetSounds


def test_settings_persist_across_two_builds(tmp_path: Path) -> None:
    first = make_rig(tmp_path)
    first.command(SetHeadphonesGain(Gain(0.3)))
    first.command(SetPreset(Preset.QUALITY))
    first.command(SetSounds(False))
    assert first.shutdown() == []
    saved = json.loads((tmp_path / ".devdata" / "settings.json").read_text(encoding="utf-8"))
    assert saved["gain"]["headphones"] == 0.3
    second = make_rig(tmp_path, start=False)
    settings = second.app.controller.settings
    assert settings.gain.headphones == 0.3
    assert settings.preset is Preset.QUALITY
    assert settings.sounds is False


def test_corrupt_settings_are_kept_as_bak_and_one_notice_shown(tmp_path: Path) -> None:
    data = tmp_path / ".devdata"
    data.mkdir()
    (data / "settings.json").write_text("{ not json", encoding="utf-8")
    rig = make_rig(tmp_path)
    rig.ui.pump()
    assert [p.name for p in data.glob("settings.json.bak-*")] != []
    assert not (data / "settings.json").exists()
    assert len([n for n in rig.ui.notices if "settings.json" in n]) == 1
    assert rig.app.controller.settings.gain.virtual_mic == 1.0
    rig.shutdown()


def test_seed_vc_without_model_files_says_so_and_does_not_fall_back(tmp_path: Path) -> None:
    rig = make_rig(
        tmp_path, engine="", wait_ready=False
    )  # falsy: use settings.engine, which defaults to seed_vc
    assert rig.app.engine_name == "seed_vc"
    rig.settle(
        lambda: rig.ui.status.startswith("Engine failed: Model files missing — run scripts/fetch_assets.py")
    )
    rig.shutdown()


def test_missing_cable_is_reported_and_virtual_mic_stays_silent(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, with_cable=False)
    rig.blocks(3)
    assert any("VB-Cable not installed" in n for n in rig.ui.notices)
    assert not rig.virtual_mic().any()
    rig.shutdown()


def test_open_data_folder_creates_and_opens(tmp_path: Path) -> None:
    from trace_vc.ui.bridge import OpenDataFolder

    rig = make_rig(tmp_path)
    opened: list[Path] = []
    rig.app.controller.open_folder = opened.append
    rig.command(OpenDataFolder())
    assert opened == [tmp_path / ".devdata"]
    assert (tmp_path / ".devdata").is_dir()
    rig.shutdown()
