"""INSTALL001: no [InstallDelete] / [UninstallDelete] rule may match the data folder (voices, settings)."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

from scripts.checks.common import Finding

ISS = "packaging/installer.iss"
SECTION = re.compile(r"^\[(\w+)\]\s*$")
NAME = re.compile(r"""Name:\s*(?:"([^"]*)"|([^;]*))""", re.IGNORECASE)
SAMPLES = ("{app}\\data", "{app}\\data\\settings.json", "{app}\\data\\voices\\v_000000000000\\voice.json")


def _normalise(name: str) -> str:
    return name.strip().replace("/", "\\").rstrip("\\").lower() or "\\"


def matches_data(name: str) -> bool:
    pattern = _normalise(name)
    if pattern in {"{app}", "{app}\\*", "{app}\\**", "{app}\\*.*"}:
        return True
    return any(fnmatch.fnmatchcase(sample.lower(), pattern) for sample in SAMPLES)


def run(root: Path) -> list[Finding]:
    path = root / ISS
    if not path.is_file():
        return []  # arrives in slice 5; vacuous until then
    found: list[Finding] = []
    section = ""
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        header = SECTION.match(line.strip())
        if header:
            section = header.group(1).lower()
            continue
        if (
            section not in {"installdelete", "uninstalldelete"}
            or not line.strip()
            or line.lstrip().startswith(";")
        ):
            continue
        match = NAME.search(line)
        if match is None:
            found.append(Finding("INSTALL001", ISS, number, f"cannot parse {section} rule: {line.strip()}"))
        elif matches_data(match.group(1) or match.group(2)):
            found.append(
                Finding("INSTALL001", ISS, number, f"{section} rule can match {{app}}\\data: {line.strip()}")
            )
    return found
