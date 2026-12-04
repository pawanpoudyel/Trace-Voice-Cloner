from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from trace_vc.core.errors import InvalidVoiceId
from trace_vc.core.types import Hz, Mono, VoiceId
from trace_vc.storage import atomic
from trace_vc.storage.voices import VoiceLibrary


def _tone() -> Mono:
    t = np.arange(24000) / 24000
    return np.asarray(0.5 * np.sin(2 * np.pi * 220 * t), dtype=np.float32)


def test_add_list_load_remove(tmp_path: Path) -> None:
    lib = VoiceLibrary(tmp_path / "voices")
    assert lib.list() == []
    voice_id = lib.add_decoded("Ada", _tone(), Hz(24000))
    assert lib.list_voices() == [(voice_id, "Ada")]
    samples, rate = lib.load_reference(voice_id)
    assert rate == 24000 and samples.dtype == np.float32
    assert np.max(np.abs(samples - _tone())) < 1e-3
    lib.remove(voice_id)
    assert lib.list() == []


def test_broken_voice_listed_not_deleted(tmp_path: Path) -> None:
    root = tmp_path / "voices"
    (root / "v_0123456789ab").mkdir(parents=True)
    (root / ".tmp-v_aaaaaaaaaaaa").mkdir()
    entries = VoiceLibrary(root).list()
    assert len(entries) == 1 and entries[0].broken
    assert (root / "v_0123456789ab").is_dir()
    assert VoiceLibrary(root).list_voices() == []
    atomic.sweep_leftovers(root)
    assert not (root / ".tmp-v_aaaaaaaaaaaa").exists()


def test_path_traversal_refused(tmp_path: Path) -> None:
    root = tmp_path / "voices"
    root.mkdir()
    victim = tmp_path / "victim"
    victim.mkdir()
    lib = VoiceLibrary(root)
    with pytest.raises(InvalidVoiceId):
        lib.remove(VoiceId("../victim"))
    with pytest.raises(InvalidVoiceId):
        lib.load_reference(VoiceId("..\\victim"))
    assert victim.is_dir()


def test_failed_add_leaves_no_partial_voice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "voices"
    lib = VoiceLibrary(root)

    def boom(src: Path, dst: Path) -> None:
        raise OSError("crash")

    monkeypatch.setattr(atomic, "move_dir_atomic", boom)
    with pytest.raises(OSError):
        lib.add_decoded("X", _tone(), Hz(24000))
    assert list(root.iterdir()) == []
