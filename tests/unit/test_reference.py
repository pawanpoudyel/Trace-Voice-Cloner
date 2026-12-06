"""Reference-clip cleanup: rumble, silences, best stretch, level, fades and the owner-facing notes."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from trace_vc.core.policy import DEFAULT_POLICY
from trace_vc.core.reference import prepare_reference, speech_mask
from trace_vc.core.types import Hz

RATE = Hz(24000)
FloatArray = npt.NDArray[np.float32]


def voice(seconds: float, amp: float = 0.2) -> FloatArray:
    """Syllable-like bursts (4 Hz envelope on a harmonic stack) that the energy VAD counts as speech."""
    t = np.arange(round(seconds * RATE)) / RATE
    carrier = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 8))
    envelope = 0.5 + 0.5 * np.sin(2 * np.pi * 4 * t)
    return np.asarray(amp * carrier * envelope / 2.0, dtype=np.float32)


def silence(seconds: float, noise: float = 0.0) -> FloatArray:
    rng = np.random.default_rng(1)
    return np.asarray(noise * rng.standard_normal(round(seconds * RATE)), dtype=np.float32)


def duration(x: FloatArray) -> float:
    return len(x) / RATE


def speech_seconds(x: FloatArray) -> float:
    mask, frame = speech_mask(x, RATE, DEFAULT_POLICY)
    return float(np.count_nonzero(mask)) * frame / RATE


def test_long_silences_are_shortened_and_edges_trimmed() -> None:
    clip = np.concatenate([silence(3), voice(4), silence(6), voice(4), silence(3)])
    prepared = prepare_reference(clip, RATE)
    assert 8.0 < duration(prepared.samples) < 9.5  # 8 s of voice + short pauses, not 20 s
    assert speech_seconds(prepared.samples) > speech_seconds(clip) - 0.6  # no speech lost


def test_a_long_clip_keeps_the_most_speech_dense_stretch() -> None:
    clip = np.concatenate([voice(2), silence(0.4), voice(40) * 0.0, voice(14), silence(0.4), voice(2)])
    prepared = prepare_reference(clip, RATE)
    assert duration(prepared.samples) <= DEFAULT_POLICY.voice_target_s + 0.1
    assert speech_seconds(prepared.samples) > 12.0
    assert any(note.startswith("Used the best") for note in prepared.notes)


def test_rumble_is_removed_but_speech_band_is_kept() -> None:
    t = np.arange(round(8 * RATE)) / RATE
    rumble = (0.15 * np.sin(2 * np.pi * 20 * t)).astype(np.float32)
    clip = voice(8) + rumble
    out = prepare_reference(clip, RATE).samples
    low = np.abs(np.fft.rfft(out))[: int(30 * len(out) / RATE)].max()
    low_before = np.abs(np.fft.rfft(clip))[: int(30 * len(clip) / RATE)].max()
    assert low < 0.05 * low_before


def test_quiet_and_loud_clips_end_at_the_same_level_without_clipping() -> None:
    for amp in (0.03, 0.5):
        out = prepare_reference(voice(10, amp), RATE).samples
        mask, frame = speech_mask(out, RATE, DEFAULT_POLICY)
        body = out[: len(mask) * frame].reshape(len(mask), frame)[mask]
        assert abs(20 * np.log10(np.sqrt(np.mean(body**2))) - -20.0) < 2.0
        assert np.max(np.abs(out)) <= 0.9


def test_edges_fade_and_input_is_untouched() -> None:
    clip = voice(10)
    before = clip.copy()
    out = prepare_reference(clip, RATE).samples
    assert abs(out[0]) < 1e-6 and abs(out[-1]) < 1e-6
    assert np.array_equal(clip, before)


def test_short_clip_is_accepted_with_a_warning() -> None:
    prepared = prepare_reference(voice(4), RATE)
    assert prepared.samples.size > 0
    assert any(note.startswith("Short clip") for note in prepared.notes)
    assert not any(note.startswith("Short clip") for note in prepare_reference(voice(12), RATE).notes)


def test_noise_and_clipping_notes() -> None:
    noisy = voice(12) + silence(12, noise=0.05)
    assert any("noise" in note for note in prepare_reference(noisy, RATE).notes)
    clean = np.concatenate([voice(6), silence(2), voice(6)])
    assert not any("noise" in note for note in prepare_reference(clean, RATE).notes)
    loud = np.clip(voice(12, 3.0), -1.0, 1.0).astype(np.float32)
    assert any("distorted" in note for note in prepare_reference(loud, RATE).notes)


def test_silent_and_empty_input_do_not_crash() -> None:
    assert prepare_reference(np.zeros(0, np.float32), RATE).samples.size == 0
    assert prepare_reference(silence(3), RATE).samples.size > 0
