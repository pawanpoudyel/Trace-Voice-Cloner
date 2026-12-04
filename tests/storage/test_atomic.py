from __future__ import annotations

import os
from pathlib import Path

import pytest

from trace_vc.storage import atomic, migrations


def test_write_and_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "a.bin"
    atomic.write_bytes_atomic(target, b"one")
    atomic.write_bytes_atomic(target, b"two")
    assert target.read_bytes() == b"two"
    assert [p.name for p in target.parent.iterdir()] == ["a.bin"]


def test_crash_on_replace_keeps_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "settings.json"
    atomic.write_json_atomic(target, {"v": 1})

    def boom(src: object, dst: object) -> None:
        raise OSError("simulated crash")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic.write_json_atomic(target, {"v": 2})
    monkeypatch.undo()
    assert '"v": 1' in target.read_text()
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]


def test_json_cap(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        atomic.write_json_atomic(tmp_path / "big.json", {"x": "a" * 70_000})
    assert not (tmp_path / "big.json").exists()


def test_move_dir_and_sweep(tmp_path: Path) -> None:
    (tmp_path / ".tmp-x").mkdir()
    (tmp_path / ".tmp-y.1").write_bytes(b"")
    (tmp_path / "keep").mkdir()
    assert atomic.sweep_leftovers(tmp_path) == 2
    assert [p.name for p in tmp_path.iterdir()] == ["keep"]
    atomic.move_dir_atomic(tmp_path / "keep", tmp_path / "moved")
    assert (tmp_path / "moved").is_dir()
    (tmp_path / "other").mkdir()
    with pytest.raises(FileExistsError):
        atomic.move_dir_atomic(tmp_path / "other", tmp_path / "moved")


def test_remove_voice_dir_refuses_outside(tmp_path: Path) -> None:
    voices = tmp_path / "voices"
    inside = voices / "v_aaaaaaaaaaaa"
    inside.mkdir(parents=True)
    outside = tmp_path / "precious"
    outside.mkdir()
    with pytest.raises(ValueError):
        atomic.remove_voice_dir(outside, voices)
    with pytest.raises(ValueError):
        atomic.remove_voice_dir(voices, voices)
    with pytest.raises(ValueError):
        atomic.remove_voice_dir(inside / ".." / ".." / "precious", voices)
    assert outside.is_dir()
    atomic.remove_voice_dir(inside, voices)
    assert not inside.exists()


def test_backup_keeps_last_two(tmp_path: Path) -> None:
    data = tmp_path / "data"
    atomic.write_bytes_atomic(data / "settings.json", b"{}")
    for v in range(4):
        migrations.backup_data_dir(data, v)
    kept = sorted(p.name for p in (data / "_backup").iterdir())
    assert len(kept) == 2 and kept[-1].startswith("3-")
    assert (data / "_backup" / kept[-1] / "settings.json").is_file()


def test_migrate_chain() -> None:
    chain = {1: lambda d: {**d, "a": 1}, 2: lambda d: {**d, "b": 2}}
    out = migrations.migrate({"schema_version": 1}, chain, 3)
    assert out == {"schema_version": 3, "a": 1, "b": 2}
    with pytest.raises(ValueError):
        migrations.migrate({"schema_version": 1}, {}, 2)
