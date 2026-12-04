"""Test environment: keep every cache inside the repo and stay offline, before anything imports torch."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_CACHE = _ROOT / ".cache"

# Owner rule: dev installs stay in the repo. Without UV_PYTHON_INSTALL_DIR, uv silently builds .venv on a
# Python outside the repo. Refuse to run rather than test against the wrong interpreter.
if not Path(sys.base_prefix).resolve().is_relative_to((_CACHE / "python").resolve()):
    pytest.exit(
        f"ENV001: .venv uses a Python outside the repo ({sys.base_prefix}). "
        "Run `. scripts/env.ps1` (PowerShell) or `source scripts/env.sh` (bash), then `uv sync --frozen`. "
        "See docs/RULES.md#ENV001",
        returncode=4,
    )

for _name, _sub in (
    ("HF_HOME", "hf"),
    ("TORCH_HOME", "torch"),
    ("CUDA_CACHE_PATH", "cuda"),
    ("XDG_CACHE_HOME", "xdg"),
):
    os.environ[_name] = str(_CACHE / _sub)
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

from hypothesis import settings  # noqa: E402
from hypothesis.database import DirectoryBasedExampleDatabase  # noqa: E402

settings.register_profile(
    "repo", database=DirectoryBasedExampleDatabase(str(_CACHE / "hypothesis")), deadline=None
)
settings.load_profile("repo")
