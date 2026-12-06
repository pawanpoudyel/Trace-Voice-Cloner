"""Generate the release third-party notice from the vetted records."""

from __future__ import annotations

import tomllib
from pathlib import Path


def generate(dependencies: str, manifest: str, vendored: dict[str, str]) -> str:
    rows = [line for line in dependencies.splitlines() if line.startswith("| ")]
    models = tomllib.loads(manifest)["file"]
    lines = ["# Third-party notices", "", "## Python packages", "", *rows, "", "## Models", ""]
    lines.extend(f"- {entry['path']}: {entry['license']} — {entry['source']}" for entry in models)
    lines.extend(["", "## Vendored code", ""])
    for name, notice in vendored.items():
        lines.extend([f"### {name}", "", notice.strip(), ""])
    return "\n".join(lines) + "\n"


def from_repo(root: Path) -> str:
    vendored = {
        p.parent.name: p.read_text(encoding="utf-8") for p in sorted(root.glob("third_party/*/VENDORED.md"))
    }
    return generate(
        (root / "DEPENDENCIES.md").read_text(encoding="utf-8"),
        (root / "models/manifest.toml").read_text(encoding="utf-8"),
        vendored,
    )
