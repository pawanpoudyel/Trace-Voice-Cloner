"""Fail-fast GPU check. Imports torch lazily; never called by the fake or identity paths.

Model dtype comes from ``Policy.model_dtype`` ("float16", owner decision 2026-12-04); ``fp16_ok`` says the GPU
can run half-precision matmuls.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GpuReport:
    cuda_available: bool
    name: str = ""
    capability: tuple[int, int] = (0, 0)
    vram_gib: float = 0.0
    fp16_ok: bool = False
    error: str | None = None


def check_gpu() -> GpuReport:
    import torch  # lazy: only infer imports torch

    if not torch.cuda.is_available():
        return GpuReport(False, error="CUDA is not available")
    try:
        props = torch.cuda.get_device_properties(0)
        a = torch.ones((16, 16), dtype=torch.float16, device="cuda")
        fp16_ok = bool(torch.isfinite((a @ a).float()).all().item())
        del a
        return GpuReport(
            True,
            name=props.name,
            capability=(props.major, props.minor),
            vram_gib=round(props.total_memory / 2**30, 2),
            fp16_ok=fp16_ok,
        )
    except Exception as exc:  # CUDA errors surface as RuntimeError and friends
        return GpuReport(True, error=f"{type(exc).__name__}: {str(exc)[:150]}")
