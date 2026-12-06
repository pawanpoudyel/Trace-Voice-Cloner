"""Reference-clip preparation: automatic cleanup and plain-language notes (pure; no I/O).

A reference clip is the model's voice prompt, so whatever is in it (rumble, long silences, uneven level, a
stretch of noise) is copied. `prepare_reference` removes rumble, collapses long silences, keeps the most
speech-dense `policy.voice_target_s` seconds of a longer clip, levels it and fades the edges. It never
refuses a clip; it returns notes (the window shows them as one notice) about anything worth fixing.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.types import Hz, Mono

Mask = npt.NDArray[np.bool_]
Floats = npt.NDArray[np.float64]

_HIGHPASS_STOP_HZ = 40.0  # fully removed below this
_HIGHPASS_PASS_HZ = 80.0  # untouched above this
_LEVEL_DBFS = -20.0  # speech RMS after leveling
_PEAK_LIMIT = 0.89  # about -1 dBFS
_MAX_GAIN = 10.0
_MIN_GAIN = 0.1
_FADE_S = 0.01
_KEEP_SILENCE_S = 0.15  # kept on each side of a collapsed or trimmed silence
_COLLAPSE_AFTER_S = 0.5  # silences longer than this are shortened
_EDGE_SEARCH_S = 1.0  # how far a cut point may move to land in a pause
_NOISY_SNR_DB = 20.0
_CLIPPED_FRACTION = 0.001


@dataclass(frozen=True, eq=False)
class Prepared:
    samples: Mono
    speech_s: float
    notes: tuple[str, ...]


def speech_mask(samples: Mono, rate: Hz, policy: Policy = DEFAULT_POLICY) -> tuple[Mask, int]:
    """Per-frame speech flags (energy VAD, numbers in `Policy`) and the frame length in samples.

    A frame is speech when its RMS exceeds both `vad_floor_dbfs` and the 95th-percentile frame RMS minus
    `vad_relative_db`. It cannot tell steady noise from speech; it rejects silence and quiet room noise."""
    frame = max(1, round(policy.vad_frame_s * rate))
    count = len(samples) // frame
    if count == 0:
        return np.zeros(0, dtype=bool), frame
    blocks = samples[: count * frame].reshape(count, frame).astype(np.float64)
    rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    floor = 10.0 ** (policy.vad_floor_dbfs / 20.0)
    relative = float(np.percentile(rms, 95)) * 10.0 ** (-policy.vad_relative_db / 20.0)
    return rms > max(floor, relative), frame


def _frame_rms(samples: Mono, frame: int) -> Floats:
    count = len(samples) // frame
    blocks = samples[: count * frame].reshape(count, frame).astype(np.float64)
    return np.asarray(np.sqrt(np.mean(blocks * blocks, axis=1)), dtype=np.float64)


def _remove_rumble(samples: Mono, rate: Hz) -> Mono:
    """Zero-phase high-pass: no phase smear on the voice; DC and rumble removed."""
    spectrum = np.fft.rfft(samples.astype(np.float64))
    freqs = np.fft.rfftfreq(len(samples), 1.0 / rate)
    ramp = np.clip((freqs - _HIGHPASS_STOP_HZ) / (_HIGHPASS_PASS_HZ - _HIGHPASS_STOP_HZ), 0.0, 1.0)
    shaped = ramp * ramp * (3.0 - 2.0 * ramp)  # smoothstep
    return np.asarray(np.fft.irfft(spectrum * shaped, n=len(samples)), dtype=np.float32)


def _runs(flags: Mask, value: bool) -> list[tuple[int, int]]:
    """[start, end) index pairs of consecutive entries equal to `value`."""
    if len(flags) == 0:
        return []
    padded = np.concatenate(([False], flags == value, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def _collapse_silences(samples: Mono, mask: Mask, frame: int, rate: Hz) -> Mono:
    """Shorten silences longer than `_COLLAPSE_AFTER_S`; trim the clip's leading and trailing silence."""
    keep = max(1, round(_KEEP_SILENCE_S / (frame / rate)))
    limit = round(_COLLAPSE_AFTER_S / (frame / rate))
    pieces: list[Mono] = []
    cursor = 0
    count = len(mask)
    for start, end in _runs(mask, False):
        leading, trailing = start == 0, end == count
        if not (leading or trailing) and end - start <= limit:
            continue
        if leading:
            cut_from, cut_to = start, max(start, end - keep)
        elif trailing:
            cut_from, cut_to = min(end, start + keep), end
        else:
            cut_from, cut_to = start + keep, end - keep
        if cut_to > cut_from:
            pieces.append(samples[cursor * frame : cut_from * frame])
            cursor = cut_to
    pieces.append(samples[cursor * frame :])
    return np.concatenate(pieces) if pieces else samples


def _best_window(samples: Mono, rate: Hz, policy: Policy, target_s: float) -> Mono:
    """The `target_s` stretch holding the most speech, with its cut points moved into nearby pauses."""
    mask, frame = speech_mask(samples, rate, policy)
    want = round(target_s * rate / frame)
    if len(mask) <= want:
        return samples
    sums = np.concatenate(([0], np.cumsum(mask)))
    scores = sums[want:] - sums[:-want]
    start = int(np.argmax(scores))
    end = start + want
    search = round(_EDGE_SEARCH_S * rate / frame)
    for i in range(start, min(start + search, end)):
        if not mask[i]:
            start = i
            break
    for i in range(end - 1, max(end - search, start) - 1, -1):
        if not mask[i]:
            end = i + 1
            break
    return samples[start * frame : end * frame]


def _level_and_fade(samples: Mono, rate: Hz, policy: Policy) -> Mono:
    mask, frame = speech_mask(samples, rate, policy)
    body = samples[: len(mask) * frame].reshape(len(mask), frame)[mask] if mask.any() else samples
    rms = float(np.sqrt(np.mean(body.astype(np.float64) ** 2))) if body.size else 0.0
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if rms <= 0.0 or peak <= 0.0:
        return samples
    gain = float(np.clip(10.0 ** (_LEVEL_DBFS / 20.0) / rms, _MIN_GAIN, _MAX_GAIN))
    gain = min(gain, _PEAK_LIMIT / peak)
    out = (samples * np.float32(gain)).astype(np.float32)
    fade = min(len(out) // 2, round(_FADE_S * rate))
    if fade > 0:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        out[:fade] *= ramp
        out[-fade:] *= ramp[::-1]
    return out


def _notes(original: Mono, cleaned: Mono, rate: Hz, policy: Policy) -> tuple[str, ...]:
    notes: list[str] = []
    original_s = len(original) / rate
    speech_s = float(np.count_nonzero(speech_mask(cleaned, rate, policy)[0])) * policy.vad_frame_s
    if original_s > policy.voice_target_s + 1.0:
        notes.append(f"Used the best {len(cleaned) / rate:.0f} s of your {original_s:.0f} s clip.")
    if speech_s < policy.voice_good_speech_s:
        notes.append(
            f"Short clip: only {speech_s:.0f} s of speech. About {policy.voice_good_speech_s:.0f}-"
            f"{policy.voice_target_s:.0f} s gives the closest voice."
        )
    if original.size and float(np.mean(np.abs(original) >= 0.99)) > _CLIPPED_FRACTION:
        notes.append("The clip sounds distorted (too loud); a cleaner recording would sound better.")
    rms = _frame_rms(original, max(1, round(policy.vad_frame_s * rate)))
    if rms.size >= 50:  # loudest versus quietest frames: steady noise fills the pauses, so the gap shrinks
        high_db = 20.0 * np.log10(max(float(np.percentile(rms, 95)), 1e-9))
        low_db = 20.0 * np.log10(max(float(np.percentile(rms, 10)), 1e-9))
        if high_db - low_db < _NOISY_SNR_DB:
            notes.append("Background noise is noticeable; a quieter recording would sound better.")
    return tuple(notes)


def prepare_reference(samples: Mono, rate: Hz, policy: Policy = DEFAULT_POLICY) -> Prepared:
    """Clean `samples` (mono float32 at `rate`); the input is not modified."""
    if samples.size == 0:
        return Prepared(samples.copy(), 0.0, ())
    rumble_free = _remove_rumble(samples, rate)
    mask, frame = speech_mask(rumble_free, rate, policy)
    compact = _collapse_silences(rumble_free, mask, frame, rate) if mask.any() else rumble_free
    window = _best_window(compact, rate, policy, policy.voice_target_s)
    cleaned = _level_and_fade(window, rate, policy)
    speech_s = float(np.count_nonzero(speech_mask(cleaned, rate, policy)[0])) * policy.vad_frame_s
    return Prepared(cleaned, speech_s, _notes(samples, cleaned, rate, policy))
