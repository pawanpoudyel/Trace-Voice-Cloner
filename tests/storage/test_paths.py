from __future__ import annotations

from pathlib import Path

from trace_vc.storage import paths


def test_dev_mode_layout_under_given_root(tmp_path: Path) -> None:
    assert not paths.is_installed(tmp_path)
    assert paths.data_dir(tmp_path) == tmp_path / ".devdata"
    assert paths.voices_dir(tmp_path) == tmp_path / ".devdata" / "voices"
    assert paths.logs_dir(tmp_path) == tmp_path / ".devdata" / "logs"
    assert paths.models_dir(tmp_path) == tmp_path / ".models"
    assert paths.cache_dir(tmp_path) == tmp_path / ".cache"


def test_installed_layout_when_marker_present(tmp_path: Path) -> None:
    (tmp_path / paths.MARKER).write_text("")
    assert paths.is_installed(tmp_path)
    assert paths.data_dir(tmp_path) == tmp_path / "data"
    assert paths.models_dir(tmp_path) == tmp_path / "models"
    assert paths.cache_dir(tmp_path) == tmp_path / "cache"


def test_default_root_is_repo_in_dev() -> None:
    assert (paths.install_root() / "pyproject.toml").is_file()
    assert paths.data_dir() == paths.install_root() / ".devdata"


def test_runtime_env_points_inside_cache_and_offline(tmp_path: Path) -> None:
    env = paths.runtime_env(tmp_path)
    cache = paths.cache_dir(tmp_path)
    for key in ("HF_HOME", "TORCH_HOME", "CUDA_CACHE_PATH", "XDG_CACHE_HOME"):
        assert Path(env[key]).is_relative_to(cache)
    assert env["HF_HUB_OFFLINE"] == "1" and env["TRANSFORMERS_OFFLINE"] == "1"


def test_dev_python_ok_true_in_test_env_false_for_other_root(tmp_path: Path) -> None:
    assert paths.dev_python_ok()  # conftest enforces ENV001
    assert not paths.dev_python_ok(tmp_path)
