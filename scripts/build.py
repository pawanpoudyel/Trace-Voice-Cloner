"""Build and verify the offline Windows release stage and installer."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.gen_third_party import from_repo

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
STAGE = BUILD / "stage"
LIMIT = 4_000_000_000


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def matches(path: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(path, pattern) or (
        pattern.startswith("**/") and fnmatch.fnmatchcase(path, pattern[3:])
    )


def prune(runtime: Path, rules: list[dict[str, str]]) -> None:
    for path in sorted(runtime.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if any(matches(path.relative_to(runtime).as_posix(), rule["pattern"]) for rule in rules):
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()


def run(*args: str) -> None:
    env = os.environ.copy()
    temp = ROOT / ".cache" / "build-temp"
    temp.mkdir(parents=True, exist_ok=True)
    env.update(TEMP=str(temp), TMP=str(temp), UV_OFFLINE="1")
    subprocess.run(args, cwd=ROOT, env=env, check=True)


def step(name: str, action: Callable[[], None]) -> None:
    print(f"== {name}", flush=True)
    started = time.monotonic()
    try:
        action()
    finally:
        print(f"== {name}: {time.monotonic() - started:.1f}s", flush=True)


def verify_models() -> None:
    manifest = tomllib.loads((ROOT / "models/manifest.toml").read_text(encoding="utf-8"))
    for entry in manifest["file"]:
        path = ROOT / ".models" / entry["path"]
        if path.stat().st_size != entry["bytes"] or digest(path) != entry["sha256"]:
            raise ValueError(f"model hash or size mismatch: {path}")


def prepare_runtime(stage_only: bool) -> None:
    saved_cache = BUILD / f"{STAGE.name}-cache"
    if saved_cache.exists():
        raise RuntimeError(f"preserved cache already exists: {saved_cache}")
    if STAGE.exists():
        if STAGE.is_symlink() or not STAGE.resolve().is_relative_to(BUILD.resolve()):
            raise RuntimeError("stage is outside the build directory")
        for child in STAGE.rglob("*"):
            if child.is_symlink() or not child.resolve().is_relative_to(STAGE.resolve()):
                raise RuntimeError(f"stage contains a link outside its boundary: {child}")
        data = STAGE / "data"
        if data.exists():
            if any(data.iterdir()):
                raise RuntimeError(f"refusing to replace stage containing user data: {data}")
            data.rmdir()
        if (STAGE / "cache").exists():
            (STAGE / "cache").rename(saved_cache)
        shutil.rmtree(STAGE)
    runtime = STAGE / "runtime"
    runtime.mkdir(parents=True)
    locked = tomllib.loads((ROOT / "assets.lock.toml").read_text(encoding="utf-8"))["runtime"]
    archive = ROOT / ".cache/pbs" / unquote(Path(urlparse(locked["url"]).path).name)
    if archive.is_file():
        if digest(archive) != locked["sha256"]:
            raise ValueError(f"runtime archive hash mismatch: {archive}")
        extraction = BUILD / "pbs-extract"
        extraction.mkdir()
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(extraction, filter="data")
        shutil.copytree(extraction / "python", runtime, dirs_exist_ok=True)
        shutil.rmtree(extraction)
    elif stage_only:
        source = Path(sys.base_prefix).resolve()
        if not source.is_relative_to((ROOT / ".cache/python").resolve()) or sys.version_info[:3] != (
            3,
            12,
            13,
        ):
            raise RuntimeError("fallback requires repo-local managed CPython 3.12.13")
        if (source / "BUILD").read_text(encoding="utf-8").strip() != locked["version"].split("+")[1]:
            raise RuntimeError("managed runtime build does not match the runtime lock")
        print(
            f"Pinned runtime archive missing; stage-only uses repo-local managed CPython: {source}",
            flush=True,
        )
        shutil.copytree(source, runtime, dirs_exist_ok=True)
    else:
        raise FileNotFoundError(f"pinned runtime archive missing: {archive}")
    if saved_cache.exists():
        saved_cache.rename(STAGE / "cache")
    if stage_only:
        (runtime / "python312._pth").write_text(
            "python312.zip\n.\nLib\nDLLs\npackages\nimport site\n", encoding="utf-8"
        )


def packages(stage_only: bool) -> None:
    requirements = BUILD / "requirements.txt"
    run(
        "uv",
        "export",
        "--frozen",
        "--offline",
        "--no-dev",
        "--no-emit-project",
        "--format",
        "requirements-txt",
        "-o",
        str(requirements),
    )
    python = str(STAGE / "runtime/python.exe")
    target = ["--target", str(STAGE / "runtime/packages")] if stage_only else []
    lines = requirements.read_text(encoding="utf-8").splitlines(keepends=True)
    groups: dict[str, list[str]] = {"pypi": [], "pytorch": []}
    group = "pypi"
    for line in lines:
        if line and not line[0].isspace() and not line.startswith("#"):
            group = "pytorch" if line.startswith(("torch==", "torchaudio==")) else "pypi"
        groups[group].append(line)
    for name, group_lines in groups.items():
        group_file = BUILD / f"requirements-{name}.txt"
        group_file.write_text("".join(group_lines), encoding="utf-8")
        index = ["--default-index", "https://download.pytorch.org/whl/cu128"] if name == "pytorch" else []
        run(
            "uv",
            "pip",
            "install",
            "--no-config",
            "--offline",
            *index,
            "--python",
            python,
            *target,
            "--require-hashes",
            "--no-deps",
            "-r",
            str(group_file),
        )
    wheels = BUILD / "wheels"
    wheels.mkdir(exist_ok=True)
    run("uv", "build", "--wheel", "--offline", "--out-dir", str(wheels))
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    wheel = wheels / f"trace_vc-{version}-py3-none-any.whl"
    run(
        "uv",
        "pip",
        "install",
        "--no-config",
        "--offline",
        "--python",
        python,
        *target,
        "--no-deps",
        str(wheel),
    )


def assets(stage_only: bool) -> None:
    site = STAGE / (
        "runtime/packages/trace_vc_third_party"
        if stage_only
        else "runtime/Lib/site-packages/trace_vc_third_party"
    )
    for name in ("seed_vc", "dac_nn", "whisper_enc"):
        shutil.copytree(ROOT / "third_party" / name, site / name, dirs_exist_ok=True)
    rules = tomllib.loads((ROOT / "packaging/prune.toml").read_text(encoding="utf-8"))["rule"]
    prune(STAGE / "runtime", rules)
    shutil.copytree(ROOT / ".models", STAGE / "models")
    shutil.copy2(ROOT / "models/manifest.toml", STAGE / "models/manifest.toml")
    (STAGE / "THIRD_PARTY.md").write_text(from_repo(ROOT), encoding="utf-8")
    shutil.copy2(ROOT / "LICENSE", STAGE / "LICENSE.txt")
    (STAGE / "README.txt").write_text(
        "Trace Voice Cloner\nSee THIRD_PARTY.md and LICENSE.txt for notices.\n", encoding="utf-8"
    )


def smoke() -> None:
    marker = STAGE / "install-complete.marker"
    marker.touch()
    try:
        run(
            str(STAGE / "runtime/python.exe"),
            "-I",
            "-m",
            "trace_vc",
            "--doctor",
            "--strict",
            "--convert-fixture",
        )
    except BaseException:
        marker.unlink(missing_ok=True)
        raise


RELEASE_FORBIDDEN = ("data", "cache", "install-state.json", "install-complete.marker")


def clean_release_stage() -> None:
    """Remove smoke-run leftovers so the installer never ships or drops local state."""
    stage = STAGE.resolve()
    if STAGE.is_symlink() or stage != (BUILD.resolve() / "stage"):
        raise RuntimeError(f"release stage must be {BUILD / 'stage'}: {stage}")
    data = STAGE / "data"
    if data.is_symlink() or (data.exists() and (not data.is_dir() or any(data.iterdir()))):
        raise RuntimeError(f"refusing to clean release stage containing user data: {data}")
    for name in ("cache", "install-complete.marker", "install-state.json"):
        path = STAGE / name
        if not (path.exists() or path.is_symlink()):
            continue
        if not path.resolve().is_relative_to(stage) or path.resolve() == stage:
            raise RuntimeError(f"refusing to delete outside the release stage: {path}")
        if path.is_symlink() or path.is_file():
            path.unlink()
        else:
            shutil.rmtree(path)
    if data.exists():
        data.rmdir()
    left = [name for name in RELEASE_FORBIDDEN if (STAGE / name).exists() or (STAGE / name).is_symlink()]
    if left:
        raise RuntimeError(f"release stage still contains runtime state: {left}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args()
    global STAGE
    if args.stage_only:
        STAGE = BUILD / "portable"
    if BUILD.is_symlink() or (BUILD.exists() and BUILD.resolve() != ROOT / "build"):
        raise RuntimeError("build directory must be inside the repository")
    BUILD.mkdir(exist_ok=True)
    if not args.stage_only:
        locked = tomllib.loads((ROOT / "assets.lock.toml").read_text(encoding="utf-8"))["runtime"]
        archive = ROOT / ".cache/pbs" / unquote(Path(urlparse(locked["url"]).path).name)
        for required in (archive, ROOT / ".cache/innosetup/ISCC.exe"):
            if not required.is_file():
                raise FileNotFoundError(f"release build input missing: {required}")
    step(
        "check" if args.stage_only else "strict verify",
        lambda: run(sys.executable, "scripts/check.py", *([] if args.stage_only else ["--verify"])),
    )
    if not args.stage_only:
        step("lock check", lambda: run("uv", "lock", "--check", "--offline"))
    step("verify model hashes", verify_models)
    step("prepare runtime", lambda: prepare_runtime(args.stage_only))
    step("install locked packages and project", lambda: packages(args.stage_only))
    step("copy and prune assets", lambda: assets(args.stage_only))
    step("installed offline conversion smoke", smoke)
    if not args.stage_only:
        step("clean release stage", clean_release_stage)
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        installer = BUILD / f"TraceVoiceCloner-Setup-{version}.exe"
        step(
            "compile installer",
            lambda: run(
                str(ROOT / ".cache/innosetup/ISCC.exe"),
                f"/DVersion={version}",
                f"/DStageDir={STAGE}",
                str(ROOT / "packaging/installer.iss"),
            ),
        )
        if installer.stat().st_size > LIMIT:
            raise ValueError(f"installer exceeds {LIMIT} bytes")
        print(f"Installer: {installer.stat().st_size} bytes; sha256 {digest(installer)}")


if __name__ == "__main__":
    main()
