"""VENDOR001: vendored files match their sha256 in third_party/<name>/VENDORED.md or have a patch row."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from scripts.checks.common import Finding

HASH = re.compile(r"^[0-9a-f]{64}$")
SKIP = {"VENDORED.md"}


def _rows(text: str) -> tuple[dict[str, str], dict[str, set[str]]]:
    """(file -> sha256 from the files table, file -> patched sha256 values from the patch table)."""
    files: dict[str, str] = {}
    patches: dict[str, set[str]] = {}
    section = ""
    for line in text.splitlines():
        if line.startswith("#"):
            section = line.lstrip("# ").strip().lower()
        if not line.startswith("|"):
            continue
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and HASH.match(cells[1]):
            if section.startswith("patch"):
                patches.setdefault(cells[0], set()).add(cells[1])
            else:
                files[cells[0]] = cells[1]
    return files, patches


def run(root: Path) -> list[Finding]:
    top = root / "third_party"
    if not top.is_dir():
        return []
    found: list[Finding] = []
    for folder in sorted(p for p in top.iterdir() if p.is_dir()):
        manifest = folder / "VENDORED.md"
        display = manifest.relative_to(root).as_posix()
        if not manifest.is_file():
            found.append(
                Finding("VENDOR001", folder.relative_to(root).as_posix(), 1, "VENDORED.md is missing")
            )
            continue
        files, patches = _rows(manifest.read_text(encoding="utf-8"))
        on_disk = {
            p.relative_to(folder).as_posix()
            for p in folder.rglob("*")
            if p.is_file()
            and p.name not in SKIP
            and "__pycache__" not in p.parts
            and not p.name.startswith("LICENSE")
        }
        for name in sorted(on_disk):
            if name not in files:
                found.append(
                    Finding(
                        "VENDOR001",
                        f"{folder.relative_to(root).as_posix()}/{name}",
                        1,
                        "file has no sha256 row in VENDORED.md",
                    )
                )
                continue
            digest = hashlib.sha256((folder / name).read_bytes()).hexdigest()
            if digest != files[name] and digest not in patches.get(name, set()):
                found.append(
                    Finding(
                        "VENDOR001",
                        f"{folder.relative_to(root).as_posix()}/{name}",
                        1,
                        "edited without a patch row (sha256 differs)",
                    )
                )
        for name in sorted(set(files) - on_disk):
            found.append(Finding("VENDOR001", display, 1, f"{name} is listed but missing on disk"))
    return found
