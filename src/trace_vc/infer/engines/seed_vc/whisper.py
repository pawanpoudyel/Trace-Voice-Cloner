"""Whisper-small encoder and log-mel extractor for Seed-VC, from the vendored `third_party/whisper_enc`.

Local safetensors only; no transformers. `load_semantic_encoder` is the one entry point; torch and the
vendored modules are imported inside it, so `trace_vc.infer` never imports torch at import time.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

SemanticFn = Callable[[Any], Any]  # (1, n) float32 tensor at 16 kHz -> (1, n // 320 + 1, 768) float32 tensor


def load_semantic_encoder(
    config: Path, preprocessor: Path, weights: Path, gpu: str, dtype: Any
) -> SemanticFn:
    import torch
    from safetensors.torch import load_file

    modeling = importlib.import_module("whisper_enc.modeling_whisper")
    extraction = importlib.import_module("whisper_enc.feature_extraction_whisper")
    encoder = modeling.WhisperEncoder(modeling.WhisperEncoderConfig.from_json_file(config))
    state = {
        key.removeprefix("model.").removeprefix("encoder."): tensor
        for key, tensor in load_file(str(weights)).items()
        if key.startswith(("model.encoder.", "encoder."))
    }
    encoder.load_state_dict(state, strict=True)
    encoder = encoder.to(device=gpu, dtype=dtype).eval()
    extractor = extraction.WhisperFeatureExtractor.from_json_file(preprocessor)

    def semantic(waves_16k: Any) -> Any:
        features = extractor(waves_16k.squeeze(0).cpu()).to(gpu)  # CPU STFT: same bits as transformers
        with torch.no_grad():
            out = encoder(features.to(dtype))
        return out.to(torch.float32)[:, : waves_16k.size(-1) // 320 + 1]

    return semantic
