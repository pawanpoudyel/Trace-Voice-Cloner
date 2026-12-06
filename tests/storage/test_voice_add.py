"""W5 / acceptance 8: adding a voice from a file (decode child process, speech check, atomic store)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fakes.clips import CODECS, silence, speech_like, write_clip
from trace_vc.core.errors import BadVoiceName, ClipTooLarge, ClipTooShort, ClipUnreadable
from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.types import Hz
from trace_vc.storage import decode
from trace_vc.storage.voices import VoiceLibrary

RECORDING = Path(__file__).resolve().parents[2] / ".scratch" / "Recording.m4a"


def _rate(ext: str) -> int:
    return 48000 if ext == ".ogg" else 44100


def _lib(tmp_path: Path, policy: Policy = DEFAULT_POLICY) -> VoiceLibrary:
    return VoiceLibrary(tmp_path / "voices", policy)


@pytest.mark.parametrize("ext", sorted(CODECS))
def test_add_each_accepted_format(tmp_path: Path, ext: str) -> None:
    clip = write_clip(tmp_path / f"narrator{ext}", speech_like(10, _rate(ext)), _rate(ext))
    lib = _lib(tmp_path)
    voice_id = lib.add("Narrator", clip)
    assert lib.list_voices() == [(voice_id, "Narrator")]
    samples, rate = lib.load_reference(voice_id)
    assert rate == DEFAULT_POLICY.voice_rate and 8.0 < len(samples) / rate <= 10.2  # silences are shortened
    assert np.abs(samples).max() > 0.05
    assert clip.exists()  # the source file is never touched


def test_stereo_is_mixed_to_mono(tmp_path: Path) -> None:
    clip = write_clip(tmp_path / "s.wav", speech_like(8, 44100, 1.0), 44100, channels=2)
    decoded = decode.decode_reference(clip)
    assert decoded.rate == DEFAULT_POLICY.voice_rate and decoded.samples.ndim == 1
    assert abs(decoded.duration_s - 8.0) < 0.1


def test_three_seconds_of_speech_is_accepted_with_a_short_clip_note(tmp_path: Path) -> None:
    clip = write_clip(tmp_path / "narrator.mp3", speech_like(3, 44100, 1.0))
    lib = _lib(tmp_path)
    voice_id, notes = lib.add_with_notes("Narrator", clip)
    assert lib.list_voices() == [(voice_id, "Narrator")]
    assert any(note.startswith("Short clip") for note in notes)


def test_half_a_second_of_speech_is_rejected_and_nothing_saved(tmp_path: Path) -> None:
    clip = write_clip(tmp_path / "narrator.mp3", speech_like(0.5, 44100, 1.0))
    lib = _lib(tmp_path)
    with pytest.raises(ClipTooShort, match=r"^Clip needs at least 1 second of speech$"):
        lib.add("Narrator", clip)
    assert lib.list() == []
    assert not (tmp_path / "voices").exists() or list((tmp_path / "voices").iterdir()) == []


def test_long_clip_with_little_speech_is_rejected(tmp_path: Path) -> None:
    samples = np.concatenate([speech_like(0.5, 44100, 1.0), silence(20)])
    clip = write_clip(tmp_path / "mostly_silence.wav", samples)
    with pytest.raises(ClipTooShort):
        _lib(tmp_path).add("X", clip)


def test_45_second_clip_is_cut_to_its_best_15_seconds(tmp_path: Path) -> None:
    clip = write_clip(tmp_path / "long.flac", speech_like(45, 44100, 1.0))
    lib = _lib(tmp_path)
    voice_id, notes = lib.add_with_notes("Long", clip)
    samples, rate = lib.load_reference(voice_id)
    assert 14.0 * rate < len(samples) <= int(DEFAULT_POLICY.voice_target_s * rate)
    assert any(note.startswith("Used the best") for note in notes)


def test_150_mb_file_is_rejected_as_too_large(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clip = write_clip(tmp_path / "big.wav", speech_like(8, 44100, 1.0))
    monkeypatch.setattr(decode, "_file_size", lambda path: 150_000_000)  # no 150 MB file is written
    lib = _lib(tmp_path)
    with pytest.raises(ClipTooLarge, match="too large"):
        lib.add("Big", clip)
    assert lib.list() == []


def test_unreadable_files_get_one_clean_message(tmp_path: Path) -> None:
    garbage = tmp_path / "noise.mp3"
    garbage.write_bytes(b"this is not audio at all" * 100)
    wrong_ext = tmp_path / "notes.txt"
    wrong_ext.write_text("hello")
    lib = _lib(tmp_path)
    for path in (garbage, wrong_ext, tmp_path / "missing.wav"):
        with pytest.raises(ClipUnreadable, match=r"^Could not read that audio file$"):
            lib.add("Bad", path)
    assert lib.list() == []


def test_decode_child_is_killed_on_timeout(tmp_path: Path) -> None:
    clip = write_clip(tmp_path / "a.wav", speech_like(6, 44100, 1.0))
    with pytest.raises(ClipUnreadable):
        decode.decode_reference(clip, Policy(decode_timeout_s=0.001))


@pytest.mark.parametrize("bad", ["", "   ", "x" * 41])
def test_bad_names_rejected(tmp_path: Path, bad: str) -> None:
    clip = write_clip(tmp_path / "a.wav", speech_like(8, 44100, 1.0))
    with pytest.raises(BadVoiceName, match="1 to 40"):
        _lib(tmp_path).add(bad, clip)


def test_name_unique_ignoring_case_and_max_length_accepted(tmp_path: Path) -> None:
    clip = write_clip(tmp_path / "a.wav", speech_like(8, 44100, 1.0))
    lib = _lib(tmp_path)
    lib.add("Ada", clip)
    with pytest.raises(BadVoiceName, match="already exists"):
        lib.add("ADA", clip)
    lib.add("n" * 40, clip)
    assert len(lib.list_voices()) == 2


def test_voice_metadata_and_layout(tmp_path: Path) -> None:
    import json

    clip = write_clip(tmp_path / "a.mp3", speech_like(8, 44100, 1.0))
    lib = _lib(tmp_path)
    voice_id = lib.add("Ada", clip)
    folder = tmp_path / "voices" / voice_id
    assert sorted(p.name for p in folder.iterdir()) == ["reference.wav", "voice.json"]
    meta = json.loads((folder / "voice.json").read_text(encoding="utf-8"))
    assert meta["id"] == voice_id and meta["name"] == "Ada" and meta["source_ext"] == ".mp3"
    assert meta["sample_rate"] == 24000 and abs(meta["duration_s"] - 8.0) < 0.1 and len(meta["sha256"]) == 64


# ---- the energy VAD


def test_vad_counts_speech_not_silence() -> None:
    rate = Hz(24000)
    assert decode.speech_seconds(silence(10, 24000), rate) == 0.0
    assert decode.speech_seconds(0.001 * speech_like(10, 24000, 1.0), rate) == 0.0  # below the -45 dBFS floor
    loud = decode.speech_seconds(speech_like(10, 24000, 1.0), rate)
    assert 7.0 < loud <= 10.0
    half = decode.speech_seconds(np.concatenate([speech_like(5, 24000, 1.0), silence(5, 24000)]), rate)
    assert 3.0 < half < 5.2


def test_vad_edge_cases() -> None:
    assert decode.speech_seconds(np.zeros(0, dtype=np.float32), Hz(24000)) == 0.0
    assert decode.speech_seconds(np.zeros(100, dtype=np.float32), Hz(24000)) == 0.0


@pytest.mark.skipif(not RECORDING.is_file(), reason="owner recording .scratch/Recording.m4a not present")
def test_owner_recording_gets_a_clean_decision(tmp_path: Path) -> None:
    """A short "Hi hows it going": either saved or rejected with the exact message, never a crash."""
    lib = _lib(tmp_path)
    try:
        lib.add("Owner", RECORDING)
    except ClipTooShort as exc:
        assert str(exc) == "Clip needs at least 1 second of speech"
