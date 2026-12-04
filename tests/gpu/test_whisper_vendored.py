"""The vendored Whisper encoder (`third_party/whisper_enc`) reproduces the transformers 4.46.3 output.

The reference arrays under `.cache/ref/` were written from transformers before it was removed (fp16 encoder on
the GPU, same weights); the test skips when they are missing. Recorded in third_party/whisper_enc/VENDORED.md:
bit-identical (max abs diff 0.0) on every input below.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from gpu_audio import spike_clip

from trace_vc.infer.engines.seed_vc import loader, whisper
from trace_vc.storage import paths

pytestmark = pytest.mark.gpu

REF = Path(__file__).resolve().parents[2] / ".cache" / "ref"
FP16_NOISE = 1e-2  # allowed max abs difference (output peaks near 30, where fp16 spacing is 0.016)


def _wave(name: str) -> Any:
    rng = np.random.default_rng(0)  # the draw order matches the script that wrote the reference arrays
    noise_3s = (0.1 * rng.standard_normal(48000)).astype(np.float32)
    if name == "noise_3s":
        return noise_3s
    if name == "noise_30s":
        return (0.1 * rng.standard_normal(480000)).astype(np.float32)
    return spike_clip("source_10s" if name == "spike_source_10s" else "target_ref", 16000)


@pytest.mark.parametrize("name", ["noise_3s", "spike_source_10s", "spike_target_ref", "noise_30s"])
def test_vendored_encoder_matches_the_saved_transformers_output(name: str) -> None:
    import torch

    reference = REF / f"whisper_enc_{name}.npy"
    if not reference.is_file():
        pytest.skip("no saved transformers reference (.cache/ref)")
    if not torch.cuda.is_available():
        pytest.skip("CUDA is not available")
    models = paths.models_dir()
    if loader.model_problems(models):
        pytest.skip(loader.MISSING_TEXT)
    loader._add_third_party()
    wave = _wave(name)
    semantic = whisper.load_semantic_encoder(
        models / loader.WHISPER_CONFIG,
        models / loader.WHISPER_PREPROCESSOR,
        models / loader.WHISPER,
        "cuda",
        torch.float16,
    )
    # the engine slices to n // 320 + 1 frames; the saved array is the full 1500 frames
    got = semantic(torch.from_numpy(wave).unsqueeze(0).cuda()).cpu().numpy()
    expected = np.load(reference)[:, : got.shape[1]]
    diff = float(np.max(np.abs(got - expected)))
    print(f"\n{name}: max abs diff {diff:.3g} over {got.shape}")
    assert diff <= FP16_NOISE
