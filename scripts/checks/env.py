"""ENV001: the .venv must be built on the in-repo Python (.cache/python), never one installed elsewhere."""

from __future__ import annotations

import sys
from pathlib import Path

from scripts.checks.common import Finding

HINT = "run `source scripts/env.sh` (bash) or `. scripts/env.ps1` (PowerShell), then `uv sync --frozen`"


def _inside(path: Path, parent: Path) -> bool:
    try:
        return path.resolve().is_relative_to(parent.resolve())
    except OSError:
        return False


def run(root: Path) -> list[Finding]:
    allowed = root / ".cache" / "python"
    cfg = root / ".venv" / "pyvenv.cfg"
    if cfg.is_file():
        home = next(
            (
                line.split("=", 1)[1].strip()
                for line in cfg.read_text(encoding="utf-8").splitlines()
                if line.startswith("home")
            ),
            "",
        )
        if home and not _inside(Path(home), allowed):
            return [
                Finding(
                    "ENV001",
                    ".venv/pyvenv.cfg",
                    1,
                    f".venv is built on a Python outside the repo ({home}); {HINT}",
                )
            ]
        return []
    if not _inside(Path(sys.base_prefix), allowed):
        return [
            Finding("ENV001", ".venv", 1, f"running on a Python outside the repo ({sys.base_prefix}); {HINT}")
        ]
    return []
