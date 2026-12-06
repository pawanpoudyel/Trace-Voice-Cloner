"""Loads the Seed-VC 22 kHz stack from `.models/` safetensors only (no hub, no pickle), onto the GPU.

The vendored code lives in `third_party/seed_vc` (top-level package `modules`) and `third_party/dac_nn`;
this module puts those folders on `sys.path` and imports them lazily, so `trace_vc.infer` never imports torch.
"""

from __future__ import annotations

import importlib
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trace_vc.infer.engines.seed_vc import whisper

DIT = "seedvc_dit_22k.safetensors"
DIT_CONFIG = "seedvc_dit_22k.yml"
CAMPPLUS = "campplus.safetensors"
BIGVGAN = "bigvgan_22k.safetensors"
BIGVGAN_CONFIG = "bigvgan_22k.json"
WHISPER = "whisper_small_encoder.safetensors"
WHISPER_CONFIG = "whisper_small_config.json"
WHISPER_PREPROCESSOR = "whisper_small_preprocessor.json"
MODEL_FILES = (
    DIT,
    DIT_CONFIG,
    CAMPPLUS,
    BIGVGAN,
    BIGVGAN_CONFIG,
    WHISPER,
    WHISPER_CONFIG,
    WHISPER_PREPROCESSOR,
)
MANIFEST = "manifest.toml"
MISSING_TEXT = "Model files missing — run scripts/fetch_assets.py"
MAX_SEQUENCE = 8192


class ModelFilesMissing(RuntimeError):
    """The models folder lacks files (or one has the wrong size); the app shows `MISSING_TEXT`."""

    user_facing = True  # the worker reports str(exc) as is


def model_problems(models_dir: Path) -> list[str]:
    """Missing files, and files whose size differs from models_dir/manifest.toml (cheap integrity check)."""
    problems = [f"{name} is missing" for name in MODEL_FILES if not (models_dir / name).is_file()]
    manifest = models_dir / MANIFEST
    if manifest.is_file() and not problems:
        for entry in tomllib.loads(manifest.read_text(encoding="utf-8")).get("file", []):
            path = models_dir / entry["path"]
            if path.is_file() and path.stat().st_size != entry["bytes"]:
                problems.append(f"{entry['path']} has the wrong size")
    return problems


def models_complete(models_dir: Path) -> bool:
    return not model_problems(models_dir)


def _add_third_party() -> None:
    for parent in Path(__file__).resolve().parents:
        folder = parent / (
            "trace_vc_third_party" if parent.name in ("site-packages", "packages") else "third_party"
        )
        if (folder / "seed_vc").is_dir():
            for path in (folder / "seed_vc", folder):
                if str(path) not in sys.path:
                    sys.path.insert(0, str(path))
            return
    raise ModelFilesMissing("third_party/seed_vc not found next to the package")


@dataclass
class LoadedModels:
    """Everything the engine needs from one load. `model` is a Munch of `cfm` and `length_regulator`."""

    model: Any
    campplus: Any
    vocoder: Any
    semantic: whisper.SemanticFn
    mel: Any  # callable: (1, n) waveform tensor -> (1, 80, frames) log-mel
    sample_rate: int
    hop_length: int
    dtype: Any  # dtype of the vocoder and Whisper encoder weights


def check_models(models_dir: Path) -> None:
    problems = model_problems(models_dir)
    if problems:
        raise ModelFilesMissing(f"{MISSING_TEXT} ({problems[0]})")


def load_models(models_dir: Path, gpu: str, dtype_name: str) -> LoadedModels:
    check_models(models_dir)
    import torch
    from safetensors.torch import load_file

    _add_third_party()
    yaml = importlib.import_module("yaml")
    commons = importlib.import_module("modules.commons")
    campplus_module = importlib.import_module("modules.campplus.DTDNN")
    bigvgan = importlib.import_module("modules.bigvgan.bigvgan")
    audio = importlib.import_module("modules.audio")
    dtype = getattr(torch, dtype_name)

    config = yaml.safe_load((models_dir / DIT_CONFIG).read_text(encoding="utf-8"))
    params = commons.recursive_munch(config["model_params"])
    params.dit_type = "DiT"
    model = commons.build_model(params, stage="DiT")
    state = load_file(str(models_dir / DIT))
    for key in model:
        part = {k[len(key) + 1 :]: v for k, v in state.items() if k.startswith(key + ".")}
        if part:
            result = model[key].load_state_dict(part, strict=False)
            if result.unexpected_keys:
                raise RuntimeError(f"{key}: unexpected weights {result.unexpected_keys[:3]}")
        model[key].eval().to(gpu)
    # An fp16 length regulator scored 0.993364 LIGHT, below the 0.995 correlation floor.
    model.cfm.estimator.to(dtype)  # true half-precision DiT weights (the engine still runs it in autocast)
    model.cfm.estimator.setup_caches(max_batch_size=1, max_seq_length=MAX_SEQUENCE)

    campplus = campplus_module.CAMPPlus(feat_dim=80, embedding_size=192)
    campplus.load_state_dict(load_file(str(models_dir / CAMPPLUS)))
    # An fp16 style encoder scored 0.991856 LIGHT / 0.992320 QUALITY against the fp32 result.
    campplus = campplus.eval().to(gpu)

    vocoder = bigvgan.BigVGAN(
        bigvgan.load_hparams_from_json(str(models_dir / BIGVGAN_CONFIG)), use_cuda_kernel=False
    )
    vocoder.remove_weight_norm()  # the stored weights are the fused ones
    vocoder.load_state_dict(load_file(str(models_dir / BIGVGAN)))
    vocoder = vocoder.eval().to(device=gpu, dtype=dtype)  # true half precision, no autocast needed

    semantic = whisper.load_semantic_encoder(
        models_dir / WHISPER_CONFIG, models_dir / WHISPER_PREPROCESSOR, models_dir / WHISPER, gpu, dtype
    )
    spect = config["preprocess_params"]["spect_params"]
    sample_rate = int(config["preprocess_params"]["sr"])
    mel_args = {
        "n_fft": spect["n_fft"],
        "win_size": spect["win_length"],
        "hop_size": spect["hop_length"],
        "num_mels": spect["n_mels"],
        "sampling_rate": sample_rate,
        "fmin": spect.get("fmin", 0),
        "fmax": None if spect.get("fmax", "None") == "None" else 8000,
        "center": False,
    }

    def to_mel(wave: Any) -> Any:
        return audio.mel_spectrogram(wave, **mel_args)

    return LoadedModels(
        model, campplus, vocoder, semantic, to_mel, sample_rate, int(spect["hop_length"]), dtype
    )
