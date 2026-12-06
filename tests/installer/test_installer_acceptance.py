"""Real installer acceptance tests. Run only with the verified release toolchain."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import tomllib
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from trace_vc.core.settings import DEFAULTS
from trace_vc.core.types import Hz, Preset
from trace_vc.storage.settings import SettingsStore
from trace_vc.storage.voices import VoiceLibrary

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.installer


def _run(args: list[str], scratch: Path, timeout: int = 1200) -> subprocess.CompletedProcess[str]:
    assert scratch.is_absolute() and scratch.resolve().is_relative_to((ROOT / ".cache").resolve())
    scratch.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(TEMP=str(scratch), TMP=str(scratch))
    result = subprocess.run(
        args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout, check=False
    )
    assert result.returncode == 0, f"{args}: exit {result.returncode}\n{result.stdout}\n{result.stderr}"
    return result


@pytest.fixture(scope="session")
def setup_exe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    compiler = ROOT / ".cache/innosetup/ISCC.exe"
    assert compiler.is_file(), f"release compiler missing: {compiler}; installer has not been verified"
    scratch = tmp_path_factory.mktemp("installer-build")
    assert scratch.resolve().is_relative_to((ROOT / ".cache").resolve())
    _run([sys.executable, "scripts/build.py"], scratch, timeout=14400)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    setup = ROOT / "build" / f"TraceVoiceCloner-Setup-{version}.exe"
    assert setup.is_file() and setup.stat().st_size < 4_000_000_000
    with setup.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"Setup: {setup.stat().st_size} bytes; sha256 {digest}")
    return setup


def _install(setup: Path, root: Path, scratch: Path, *options: str) -> None:
    assert root.is_absolute() and root.resolve().is_relative_to(scratch.parent.resolve())
    assert scratch.parent.resolve().is_relative_to((ROOT / ".cache").resolve())
    _run(
        [
            str(setup),
            "/TESTMODE=1",
            "/NOICONS",
            f"/DIR={root}",
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            *options,
        ],
        scratch,
    )


def _uninstall(root: Path, scratch: Path, *options: str) -> None:
    assert root.resolve().is_relative_to(scratch.parent.resolve())
    _run(
        [
            str(root / "unins000.exe"),
            "/TESTMODE=1",
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            *options,
        ],
        scratch,
    )
    deadline = time.monotonic() + 120
    while (root / "unins000.exe").exists():
        if time.monotonic() > deadline:
            pytest.fail(f"uninstaller did not finish: {root / 'unins000.exe'} still present after 120 s")
        time.sleep(0.5)


def _wait_until_gone(path: Path, timeout_s: float = 120.0) -> None:
    """The Inno uninstaller removes the install folder shortly after unins000.exe vanishes."""
    deadline = time.monotonic() + timeout_s
    while path.exists():
        if time.monotonic() > deadline:
            left = sorted(p.name for p in path.iterdir()) if path.is_dir() else ["<not a directory>"]
            pytest.fail(f"{path} still present after {timeout_s:g} s; remaining: {left}")
        time.sleep(0.5)


def _python(root: Path, scratch: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return _run([str(root / "runtime/python.exe"), "-I", "-m", *args], scratch)


def _data(root: Path) -> dict[str, bytes]:
    data = root / "data"
    library = VoiceLibrary(data / "voices")
    tone = np.asarray(0.5 * np.sin(2 * np.pi * 220 * np.arange(6 * 24000) / 24000), dtype=np.float32)
    ids = [library.add_decoded(f"Voice {n}", tone, Hz(24000)) for n in range(3)]
    assert len(library.list_voices()) == 3
    for voice_id in ids:
        samples, rate = library.load_reference(voice_id)
        assert rate == 24000 and np.max(np.abs(samples - tone)) < 1e-3
    store = SettingsStore(data)
    choices = replace(DEFAULTS, voice_id=ids[0], preset=Preset.QUALITY)
    store.save(choices)
    assert store.check() is None
    assert store.load().settings == choices
    return {str(p.relative_to(data)): p.read_bytes() for p in data.rglob("*") if p.is_file()}


def _snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


_NOT_SHIPPED = {
    "data",
    "cache",
    "install-state.json",
    "install-complete.marker",
    "unins000.exe",
    "unins000.dat",
}


def _relative_files(base: Path) -> set[str]:
    return {
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file()
        and p.relative_to(base).parts[0] not in _NOT_SHIPPED
        and "__pycache__" not in p.parts  # written when Setup runs has_cable during install
    }


def test_installed_files_match_stage(setup_exe: Path, tmp_path: Path) -> None:
    root, scratch = tmp_path / "install", tmp_path / "temp"
    stage = ROOT / "build" / "stage"
    assert stage.is_dir()
    _install(setup_exe, root, scratch)
    expected, installed = _relative_files(stage), _relative_files(root)
    differences = [f"missing from install: {n}" for n in sorted(expected - installed)] + [
        f"unexpected in install: {n}" for n in sorted(installed - expected)
    ]
    assert expected == installed, (
        f"{len(differences)} differences between build/stage and the install:\n" + "\n".join(differences[:20])
    )
    _uninstall(root, scratch)
    _wait_until_gone(root)


def test_fresh_upgrade_and_uninstall(setup_exe: Path, tmp_path: Path) -> None:
    root, scratch = tmp_path / "install", tmp_path / "temp"
    _install(setup_exe, root, scratch)
    _python(root, scratch, "trace_vc", "--doctor", "--strict")
    # 20 s: cold model load (~8 s) must finish before the shutdown join timeout.
    _python(root, scratch, "trace_vc", "--headless-smoke", "20", "--fake-audio")
    _python(root, scratch, "trace_vc", "--doctor", "--strict", "--convert-fixture")
    expected = _data(root)
    _install(setup_exe, root, scratch)
    assert _snapshot(root / "data") == expected
    assert len(VoiceLibrary(root / "data/voices").list_voices()) == 3
    assert SettingsStore(root / "data").check() is None
    _uninstall(root, scratch)
    _wait_until_gone(root)
    assert not root.exists()


def test_uninstall_keep_data(setup_exe: Path, tmp_path: Path) -> None:
    root, scratch = tmp_path / "install", tmp_path / "temp"
    _install(setup_exe, root, scratch)
    expected = _data(root)
    _uninstall(root, scratch, "/KEEPDATA=1")
    assert {p.name for p in root.iterdir()} == {"data"}
    assert _snapshot(root / "data") == expected


def test_existing_vbcable_is_preserved(setup_exe: Path, tmp_path: Path) -> None:
    root, scratch = tmp_path / "install", tmp_path / "temp"
    _install(setup_exe, root, scratch)
    _python(root, scratch, "trace_vc.tools.has_cable")
    state = json.loads((root / "install-state.json").read_text(encoding="utf-8"))
    assert state["vbcable_installed_by_us"] is False
    assert state["setup_exit_code"] == -1
    _uninstall(root, scratch)
    _run([sys.executable, "-m", "trace_vc.tools.has_cable"], scratch)


def test_vbcable_dry_run_verified(setup_exe: Path, tmp_path: Path) -> None:
    root, scratch = tmp_path / "install", tmp_path / "temp"
    _install(setup_exe, root, scratch, "/VBCABLEDRYRUN=1")
    state = json.loads((root / "install-state.json").read_text(encoding="utf-8"))
    assert state["vbcable_dry_run_verified"] is True
    assert state["vbcable_installed_by_us"] is False
    assert state["setup_exit_code"] == -1
    _uninstall(root, scratch)
