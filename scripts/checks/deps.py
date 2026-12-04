"""DEP001: every package in `uv export` needs a row in DEPENDENCIES.md (owner approval + vetting)."""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from scripts.checks.common import Finding, child_env

ExportNames = Callable[[Path], set[str]]
REQ = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", re.MULTILINE)


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def uv_export_names(root: Path) -> set[str]:
    """Package names from `uv export --frozen --all-groups` (the lock file, no network)."""
    command = [
        "uv",
        "export",
        "--frozen",
        "--format",
        "requirements-txt",
        "--all-groups",
        "--no-hashes",
        "--no-emit-project",
    ]
    done = subprocess.run(
        command,
        cwd=root,
        env=child_env(root),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"uv export failed: {done.stderr.strip()[:300]}")
    return {normalize(m) for m in REQ.findall(done.stdout)}


def table_rows(root: Path) -> list[tuple[int, list[str]]]:
    """(line number, cells) for each package row of the DEPENDENCIES.md table."""
    path = root / "DEPENDENCIES.md"
    rows: list[tuple[int, list[str]]] = []
    if not path.is_file():
        return rows
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] in {"package", ""} or set(cells[0]) <= set("-: "):
            continue
        rows.append((number, cells))
    return rows


def run(root: Path, export_names: ExportNames = uv_export_names) -> list[Finding]:
    if not (root / "DEPENDENCIES.md").is_file():
        return [Finding("DEP001", "DEPENDENCIES.md", 1, "DEPENDENCIES.md is missing")]
    rows = table_rows(root)
    allowed = {normalize(cells[0]) for _, cells in rows if len(cells) < 8 or cells[7] != "build"}
    try:
        exported = export_names(root)
    except RuntimeError as exc:
        return [Finding("DEP001", "uv.lock", 1, str(exc))]
    return [
        Finding(
            "DEP001",
            "DEPENDENCIES.md",
            1,
            f"{name} is installed but has no row: new dependency = owner approval + vetting row",
        )
        for name in sorted(exported - allowed)
    ]


if __name__ == "__main__":
    print("\n".join(str(f) for f in run(Path.cwd())), file=sys.stderr)
