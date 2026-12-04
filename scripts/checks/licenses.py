"""LICENSE001: every DEPENDENCIES.md row and every models/manifest.toml entry records a licence."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from scripts.checks.common import Finding
from scripts.checks.deps import table_rows

MISSING = {"", "-", "unknown", "none", "n/a", "?"}
SPDX = re.compile(r"^[A-Za-z0-9.+-]+( (AND|OR|WITH) [A-Za-z0-9.+-]+)*$")


def _entries(node: Any, trail: str = "") -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    if isinstance(node, dict):
        if "path" in node or "sha256" in node:
            found.append((trail, node))
        for key, value in node.items():
            found.extend(_entries(value, f"{trail}.{key}" if trail else str(key)))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(_entries(value, f"{trail}[{index}]"))
    return found


def run(root: Path) -> list[Finding]:
    found: list[Finding] = []
    for number, cells in table_rows(root):
        licence = cells[2] if len(cells) > 2 else ""
        if licence.lower() in MISSING:
            found.append(
                Finding("LICENSE001", "DEPENDENCIES.md", number, f"{cells[0]} has no licence recorded")
            )
    manifest = root / "models" / "manifest.toml"
    if manifest.is_file():
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        for trail, entry in _entries(data):
            spdx = entry.get("license", entry.get("licence"))
            if not isinstance(spdx, str) or not SPDX.fullmatch(spdx.strip()):
                label = str(entry.get("path", trail))
                found.append(
                    Finding("LICENSE001", "models/manifest.toml", 1, f"{label} needs an SPDX licence id")
                )
    return found
