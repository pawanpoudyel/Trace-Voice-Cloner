"""The only source of install, data, model and cache paths (PATH001). Dev mode lives inside the repo.

Installed layout (design 3.4): ``<root>\\runtime``, ``models``, ``data``. Caches (HF, torch, CUDA) go to
``<root>\\cache`` (a sibling of ``data``, so pre-migration backups of ``data`` stay small and an upgrade
never touches it; uninstall removes the whole folder). Dev layout: ``.devdata``, ``.models``, ``.cache``
under the repo root (found by walking up to ``pyproject.toml``).

Every function takes an optional ``root`` override for tests (a folder; installed iff it holds
``install-complete.marker``).
"""

from __future__ import annotations

import sys
from pathlib import Path

MARKER = "install-complete.marker"


def _repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    raise RuntimeError("repo root (pyproject.toml) not found; not installed and not a dev checkout")


def _detect_installed_root() -> Path | None:
    runtime = Path(sys.executable).resolve().parent
    if runtime.name.lower() == "runtime" and (runtime.parent / MARKER).is_file():
        return runtime.parent
    return None


def _resolve(root: Path | None) -> tuple[Path, bool]:
    """(root, installed)."""
    if root is not None:
        return root, (root / MARKER).is_file()
    found = _detect_installed_root()
    if found is not None:
        return found, True
    return _repo_root(), False


def is_installed(root: Path | None = None) -> bool:
    return _resolve(root)[1]


def install_root(root: Path | None = None) -> Path:
    """Install folder, or the repo root in dev mode."""
    return _resolve(root)[0]


def data_dir(root: Path | None = None) -> Path:
    base, installed = _resolve(root)
    return base / ("data" if installed else ".devdata")


def voices_dir(root: Path | None = None) -> Path:
    return data_dir(root) / "voices"


def logs_dir(root: Path | None = None) -> Path:
    return data_dir(root) / "logs"


def models_dir(root: Path | None = None) -> Path:
    base, installed = _resolve(root)
    return base / ("models" if installed else ".models")


def cache_dir(root: Path | None = None) -> Path:
    base, installed = _resolve(root)
    return base / ("cache" if installed else ".cache")


def runtime_env(root: Path | None = None) -> dict[str, str]:
    """Environment the app must set before torch/transformers are imported (I4, owner rule 1)."""
    cache = cache_dir(root)
    return {
        "HF_HOME": str(cache / "hf"),
        "TORCH_HOME": str(cache / "torch"),
        "CUDA_CACHE_PATH": str(cache / "cuda"),
        "XDG_CACHE_HOME": str(cache / "xdg"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }


def dev_python_ok(root: Path | None = None) -> bool:
    """ENV001: in dev mode the interpreter must be a repo-local Python (``.cache/python``)."""
    base, installed = _resolve(root)
    if installed:
        return True
    allowed = (base / ".cache" / "python").resolve()
    return Path(sys.base_prefix).resolve().is_relative_to(allowed)
