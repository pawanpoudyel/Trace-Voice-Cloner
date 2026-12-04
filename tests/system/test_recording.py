"""Optional: the owner's own recording through a full take (skips when .scratch/Recording.m4a is missing)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
import soxr
from rig import make_rig

from fakes.wav_mic import WavMic
from trace_vc.audio.backend import SAMPLE_RATE

RECORDING = Path(__file__).resolve().parents[2] / ".scratch" / "Recording.m4a"


def _decode(path: Path) -> npt.NDArray[np.float32]:
    import av

    chunks = []
    rate = SAMPLE_RATE
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            data = frame.to_ndarray().astype(np.float32)
            rate = frame.sample_rate
            chunks.append(data.mean(axis=0) if data.ndim == 2 and data.shape[0] > 1 else data.reshape(-1))
    signal = np.concatenate(chunks)
    if signal.dtype.kind != "f" or np.abs(signal).max() > 1.5:
        signal = signal / 32768.0
    return np.asarray(soxr.resample(signal, rate, SAMPLE_RATE), dtype=np.float32)


@pytest.mark.skipif(not RECORDING.is_file(), reason="optional owner recording .scratch/Recording.m4a missing")
def test_recording_through_identity_engine_reaches_virtual_mic(tmp_path: Path) -> None:
    signal = _decode(RECORDING)[: 10 * SAMPLE_RATE]
    signal = signal / max(float(np.abs(signal).max()), 1e-6) * 0.5
    rig = make_rig(tmp_path, source=WavMic(signal))  # block 0 is not consumed until the first step
    rig.press()
    rig.seconds(len(signal) / SAMPLE_RATE + 0.1)
    rig.release()
    rig.wait_status("Playing")
    rig.play_out()
    out = rig.virtual_mic()
    n = len(signal)
    spectrum = np.fft.rfft(out, n=2 * len(out)) * np.conj(np.fft.rfft(signal, n=2 * len(out)))
    corr = np.fft.irfft(spectrum)
    lag = int(np.argmax(corr[: len(out)]))
    segment = out[lag : lag + n]
    assert len(segment) == n
    denominator = float(np.linalg.norm(segment) * np.linalg.norm(signal))
    assert float(np.dot(segment, signal)) / denominator > 0.99
    rig.shutdown()
