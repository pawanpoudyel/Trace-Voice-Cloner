"""Fetch the pinned model sources, verify them, convert to fp16 safetensors and write the manifest.

The only networked script of the repo (no code under `src/` may touch the network, NET001). Sources and their
sha256 are pinned in `assets.lock.toml`. Torch pickles are loaded with `torch.load(weights_only=True)` here,
at build time; the app only ever loads safetensors (PICKLE001).

    fetch_assets.py                    # download the pinned files (HF), convert
    fetch_assets.py --from-dir DIR     # take the sources from DIR (e.g. an HF cache), no network
    fetch_assets.py --write-manifest   # rewrite models/manifest.toml
    fetch_assets.py --runtime          # fetch the pinned build runtime
    fetch_assets.py --innosetup        # fetch and install the portable compiler

Outputs go to `.models/` (dev) or `--out`. Downloads are cached in `.cache/assets/`. Converted files are
checked against `models/manifest.toml`; a mismatch fails unless `--write-manifest` is given.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "assets.lock.toml"
MANIFEST = ROOT / "models" / "manifest.toml"
DEFAULT_OUT = ROOT / ".models"
DOWNLOADS = ROOT / ".cache" / "assets"
CHUNK = 1 << 20


@dataclass(frozen=True)
class Source:
    name: str
    repo: str
    revision: str
    filename: str
    sha256: str
    bytes: int
    license: str

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.filename}"


def load_lock() -> dict[str, Source]:
    data = tomllib.loads(LOCK.read_text(encoding="utf-8"))
    return {s["name"]: Source(**s) for s in data["source"]}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _matches(source: Source, path: Path) -> bool:
    return path.is_file() and path.stat().st_size == source.bytes and sha256_of(path) == source.sha256


def find_in_dir(source: Source, folder: Path) -> Path | None:
    """A file named like the source anywhere under `folder` (flat or HF cache layout) whose sha256 matches."""
    for candidate in sorted(folder.rglob(source.filename)):
        if _matches(source, candidate):
            return candidate
    return None


def download(source: Source) -> Path:
    """Download one pinned file into .cache/assets (this is the network use)."""
    import urllib.request  # networked script: the only importer of urllib in the repo

    target = DOWNLOADS / source.repo.replace("/", "--") / source.revision / source.filename
    if _matches(source, target):
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    print(f"  downloading {source.url}")
    with urllib.request.urlopen(source.url, timeout=60) as response, part.open("wb") as handle:
        shutil.copyfileobj(response, handle, CHUNK)
    if not _matches(source, part):
        got = sha256_of(part)
        part.unlink()
        raise SystemExit(f"{source.name}: sha256 mismatch after download (got {got}, pinned {source.sha256})")
    part.replace(target)
    return target


def acquire(sources: dict[str, Source], from_dir: Path | None) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for name, source in sources.items():
        path = find_in_dir(source, from_dir) if from_dir is not None else download(source)
        if path is None:
            raise SystemExit(
                f"{name}: {source.filename} with sha256 {source.sha256[:12]}... not found in {from_dir}"
            )
        print(f"  ok {name}: {path.name} ({source.bytes:,} bytes, sha256 verified)")
        found[name] = path
    return found


def fetch_build_input(name: str) -> Path:
    import urllib.error
    import urllib.parse
    import urllib.request

    entry = tomllib.loads(LOCK.read_text(encoding="utf-8"))[name]
    filename = Path(urllib.parse.unquote(urllib.parse.urlparse(entry["url"]).path)).name
    folder = ROOT / ".cache" / ("pbs" if name == "runtime" else "innosetup")
    target = folder / filename
    if target.is_file() and sha256_of(target) == entry["sha256"]:
        return target
    folder.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    try:
        response = urllib.request.urlopen(entry["url"], timeout=60)
    except urllib.error.URLError as exc:
        raise SystemExit(f"{name}: download unavailable; check network access: {exc}") from exc
    try:
        with response, part.open("wb") as handle:
            shutil.copyfileobj(response, handle, CHUNK)
        if sha256_of(part) != entry["sha256"]:
            raise SystemExit(f"{name}: downloaded file does not match pinned sha256")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    return target


def install_innosetup(installer: Path) -> None:
    entry = tomllib.loads(LOCK.read_text(encoding="utf-8"))["innosetup"]
    env = os.environ.copy()
    env["TRACE_INNO_INSTALLER"] = str(installer)
    env["TRACE_INNO_SIGNER"] = entry["signer"]
    signature = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$s = Get-AuthenticodeSignature -LiteralPath $env:TRACE_INNO_INSTALLER; "
            "if ($s.Status -ne 'Valid' -or "
            "$s.SignerCertificate.GetNameInfo('SimpleName', $false) -cne $env:TRACE_INNO_SIGNER) "
            "{ exit 1 }",
        ],
        env=env,
        check=False,
    )
    if signature.returncode:
        raise SystemExit("innosetup: Authenticode signature or publisher is invalid")
    folder = ROOT / ".cache" / "innosetup"
    temp = folder / "temp"
    temp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = str(temp)
    subprocess.run(
        [
            str(installer),
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/CURRENTUSER",
            "/PORTABLE=1",
            "/NOICONS",
            "/NORESTART",
            f"/DIR={folder}",
        ],
        env=env,
        check=True,
    )
    if not (folder / "ISCC.exe").is_file():
        raise SystemExit("innosetup: setup completed without ISCC.exe")
    print(f"innosetup: installed to {folder}")


# ---- conversion ---------------------------------------------------------------------------


def _half(state: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.half() if v.is_floating_point() else v) for k, v in state.items()}


def _seed_vc_modules() -> Any:
    sys.path[:0] = [str(ROOT / "third_party" / "seed_vc"), str(ROOT / "third_party")]
    return importlib.import_module("modules.commons")


def convert(files: dict[str, Path], out: Path) -> None:
    import torch

    yaml = importlib.import_module("yaml")
    from safetensors.torch import load_file, save_file

    commons = _seed_vc_modules()
    bigvgan = importlib.import_module("modules.bigvgan.bigvgan")
    out.mkdir(parents=True, exist_ok=True)

    def load(path: Path) -> Any:
        return torch.load(path, map_location="cpu", weights_only=True)

    # DiT: only the tensors the model loads (module. prefix stripped, shape-mismatched keys skipped).
    checkpoint = load(files["seedvc_dit_22k"])
    config = yaml.safe_load(files["seedvc_dit_22k_config"].read_text(encoding="utf-8"))
    params = commons.recursive_munch(config["model_params"])
    params.dit_type = "DiT"
    model = commons.build_model(params, stage="DiT")
    dit: dict[str, Any] = {}
    for key in model:
        if key not in checkpoint["net"]:
            continue
        expected = model[key].state_dict()
        for name, tensor in checkpoint["net"][key].items():
            plain = name.removeprefix("module.")
            if plain in expected and tensor.shape == expected[plain].shape:
                dit[f"{key}.{plain}"] = tensor.contiguous()
    save_file(_half(dit), str(out / "seedvc_dit_22k.safetensors"))

    # CAMPPlus stays fp32 (27.8 MB; fp16 not proven).
    camp = load(files["campplus"])
    save_file({k: v.contiguous() for k, v in camp.items()}, str(out / "campplus.safetensors"))

    # BigVGAN: weight norm fused, fp16.
    vocoder = bigvgan.BigVGAN(
        bigvgan.load_hparams_from_json(files["bigvgan_22k_config"]), use_cuda_kernel=False
    )
    vocoder.load_state_dict(load(files["bigvgan_22k"])["generator"])
    vocoder.remove_weight_norm()
    fused = {k: v.contiguous() for k, v in vocoder.state_dict().items()}
    save_file(_half(fused), str(out / "bigvgan_22k.safetensors"))

    # Whisper: encoder only, fp16.
    whisper = {
        k: v
        for k, v in load_file(str(files["whisper_small"])).items()
        if k.startswith(("model.encoder.", "encoder."))
    }
    save_file(_half(whisper), str(out / "whisper_small_encoder.safetensors"))

    for source_name, target in (
        ("seedvc_dit_22k_config", "seedvc_dit_22k.yml"),
        ("bigvgan_22k_config", "bigvgan_22k.json"),
        ("whisper_small_config", "whisper_small_config.json"),
        ("whisper_small_preprocessor", "whisper_small_preprocessor.json"),
    ):
        shutil.copyfile(files[source_name], out / target)
    print(f"  converted: DiT {len(dit)} tensors, BigVGAN {len(fused)}, Whisper encoder {len(whisper)}")


# (output file, source name it derives from, SPDX licence)
OUTPUTS: tuple[tuple[str, str], ...] = (
    ("seedvc_dit_22k.safetensors", "seedvc_dit_22k"),
    ("seedvc_dit_22k.yml", "seedvc_dit_22k_config"),
    ("campplus.safetensors", "campplus"),
    ("bigvgan_22k.safetensors", "bigvgan_22k"),
    ("bigvgan_22k.json", "bigvgan_22k_config"),
    ("whisper_small_encoder.safetensors", "whisper_small"),
    ("whisper_small_config.json", "whisper_small_config"),
    ("whisper_small_preprocessor.json", "whisper_small_preprocessor"),
)


def manifest_text(sources: dict[str, Source], out: Path) -> str:
    lines = [
        "# Converted model files (fp16 safetensors) shipped in models/ (dev: .models/). Written by",
        "# scripts/fetch_assets.py --write-manifest; LICENSE001 requires an SPDX licence on every entry.",
        "",
    ]
    for filename, source_name in OUTPUTS:
        source = sources[source_name]
        path = out / filename
        lines += [
            "[[file]]",
            f"path = {json.dumps(filename)}",
            f"sha256 = {json.dumps(sha256_of(path))}",
            f"bytes = {path.stat().st_size}",
            f"license = {json.dumps(source.license)}",
            f"source = {json.dumps(source.url)}",
            "",
        ]
    return "\n".join(lines)


def check_against_manifest(text: str) -> list[str]:
    if not MANIFEST.is_file():
        return ["models/manifest.toml does not exist yet (use --write-manifest)"]
    old = {e["path"]: e for e in tomllib.loads(MANIFEST.read_text(encoding="utf-8"))["file"]}
    new = {e["path"]: e for e in tomllib.loads(text)["file"]}
    problems = []
    for path, entry in new.items():
        if path not in old:
            problems.append(f"{path}: not in manifest")
        elif old[path]["sha256"] != entry["sha256"]:
            problems.append(f"{path}: sha256 differs from manifest")
    return problems


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--from-dir", type=Path, help="take the pinned source files from this folder (no network)"
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder (default .models/)")
    parser.add_argument("--write-manifest", action="store_true", help="rewrite models/manifest.toml")
    parser.add_argument("--runtime", action="store_true", help="fetch the pinned build runtime")
    parser.add_argument("--innosetup", action="store_true", help="install the pinned portable compiler")
    args = parser.parse_args(argv)

    if args.runtime or args.innosetup:
        if args.from_dir is not None or args.out != DEFAULT_OUT or args.write_manifest:
            parser.error("build input flags cannot be combined with model options")
        if args.runtime:
            print(f"runtime: verified {fetch_build_input('runtime')}")
        if args.innosetup:
            install_innosetup(fetch_build_input("innosetup"))
        return 0

    sources = load_lock()
    print("sources:")
    files = acquire(sources, args.from_dir)
    print("convert:")
    convert(files, args.out)
    text = manifest_text(sources, args.out)
    if args.write_manifest:
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        MANIFEST.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {MANIFEST.relative_to(ROOT)}")
    else:
        problems = check_against_manifest(text)
        if problems:
            print("\n".join(f"manifest: {p}" for p in problems))
            return 1
        print("manifest: matches")
    shutil.copyfile(MANIFEST, args.out / "manifest.toml")
    total = sum((args.out / f).stat().st_size for f, _ in OUTPUTS)
    print(f"done: {len(OUTPUTS)} files, {total:,} bytes in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
