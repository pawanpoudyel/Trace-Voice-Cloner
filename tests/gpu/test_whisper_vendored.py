"""Regression test for the vendored Whisper encoder with local weights on CUDA."""

from __future__ import annotations

import numpy as np
import pytest

from trace_vc.infer.engines.seed_vc import loader, whisper
from trace_vc.storage import paths

pytestmark = pytest.mark.gpu


def test_vendored_encoder_is_deterministic() -> None:
    import torch

    if not torch.cuda.is_available():
        pytest.skip("CUDA is not available")
    models = paths.models_dir()
    if loader.model_problems(models):
        pytest.skip(loader.MISSING_TEXT)
    loader._add_third_party()
    noise = (0.1 * np.random.default_rng(0).standard_normal(3 * 16_000)).astype(np.float32)
    wave = torch.from_numpy(noise).unsqueeze(0).cuda()
    semantic = whisper.load_semantic_encoder(
        models / loader.WHISPER_CONFIG,
        models / loader.WHISPER_PREPROCESSOR,
        models / loader.WHISPER,
        "cuda",
        torch.float16,
    )
    features = semantic(wave)
    assert features.shape == (1, 151, 768)
    assert torch.isfinite(features).all()
    assert features.std().item() > 0.0
    # The length regulator receives float32 features from the fp16 encoder.
    assert features.dtype == torch.float32
    assert torch.equal(features, features.half().float())
    assert torch.equal(features, semantic(wave))
