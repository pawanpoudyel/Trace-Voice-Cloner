"""Pitch shift of the cloned clip, applied after conversion (only when the shift is not 0).

Method: STFT phase vocoder time-stretch by the pitch factor (`torchaudio.functional.phase_vocoder`), then a
soxr resample back to the original length, so the duration is unchanged. `torchaudio.functional.pitch_shift`
does the same but resamples with a rational ratio whose kernel is huge for many shifts (+6 semitones took
about 6 s for a 6 s take), so the resample is done with soxr instead. Runs on the GPU when CUDA is present.

Artifacts, honestly: a phase vocoder smears transients (plosives and consonant onsets get softer) and adds a
slight "phasiness" / chorus colour to voiced sounds; the further from 0 the stronger, and beyond about
+-7 semitones the formants move with the pitch (chipmunk / giant colour), as with any plain resampling. The
shift runs on the model's output, so nothing re-synthesises it afterwards. The result is peak-limited:
if it would exceed 0.99 it is scaled down (never clipped); a quieter result is left as it is.
"""

from __future__ import annotations

import math

import numpy as np
import soxr

from trace_vc.core.types import Hz, Mono

N_FFT = 1024
HOP = N_FFT // 4
PEAK_LIMIT = 0.99


def shift_pitch(wave: Mono, rate: Hz, semitones: float) -> Mono:
    """`wave` shifted by `semitones` (+ up, - down), same length and rate; 0 returns `wave` itself."""
    if semitones == 0.0 or wave.size == 0:
        return wave
    if not math.isfinite(semitones):
        raise ValueError("pitch shift must be a finite number of semitones")
    import torch
    import torchaudio

    factor = 2.0 ** (semitones / 12.0)
    target = "cuda" if torch.cuda.is_available() else "cpu"
    with torch.no_grad():
        x = torch.from_numpy(np.ascontiguousarray(wave, dtype=np.float32)).to(target)
        window = torch.hann_window(N_FFT).to(target)
        spec = torch.stft(x, N_FFT, HOP, window=window, return_complex=True)
        advance = torch.linspace(0, math.pi * HOP, spec.size(0)).to(target)[..., None]
        stretched = torchaudio.functional.phase_vocoder(spec, 1.0 / factor, advance)
        stretched_wave = torch.istft(stretched, N_FFT, HOP, window=window).cpu().numpy()
    shifted = np.asarray(soxr.resample(stretched_wave, float(rate) * factor, float(rate)), dtype=np.float32)
    if shifted.size < wave.size:
        shifted = np.pad(shifted, (0, wave.size - shifted.size))
    shifted = shifted[: wave.size]
    shifted = np.nan_to_num(shifted, nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(shifted)))
    if peak > PEAK_LIMIT:
        shifted = shifted * np.float32(PEAK_LIMIT / peak)
    return np.ascontiguousarray(shifted, dtype=np.float32)
