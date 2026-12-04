"""Vet pinned packages (stdlib only, networked, manual): PyPI metadata plus OSV advisories.

Usage: uv run --frozen python scripts/vet_deps.py requirements.txt > rows.md
Input lines look like ``name==version``. Output is a Markdown table to paste into DEPENDENCIES.md.
Not part of ``check``; run it by hand when adding or bumping a dependency.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from typing import Any


def _get(url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = json.dumps(payload).encode() if payload else None
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json", "User-Agent": "dep-vetter"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result: dict[str, Any] = json.load(resp)
    return result


def _row(name: str, version: str) -> str:
    base = version.split("+")[0]
    data = _get(f"https://pypi.org/pypi/{name}/json")
    info = data["info"]
    licence = (
        info.get("license_expression")
        or (info.get("license") or "").split("\n")[0][:40]
        or ";".join(c.split(" :: ")[-1] for c in info.get("classifiers", []) if c.startswith("License"))[:40]
    )
    who = (info.get("author") or info.get("author_email") or info.get("maintainer") or "?").split(",")[0][:40]
    released = data["releases"].get(base) or []
    pinned_date = released[0]["upload_time"][:10] if released else "?"
    latest = info["version"]
    latest_files = data["releases"].get(latest) or []
    latest_date = latest_files[0]["upload_time"][:10] if latest_files else "?"
    osv = _get(
        "https://api.osv.dev/v1/query",
        {"package": {"name": name, "ecosystem": "PyPI"}, "version": base},
    )
    advisories = (
        ", ".join(
            v["id"] + "(" + ",".join(a for a in v.get("aliases", []) if a.startswith("CVE")) + ")"
            for v in osv.get("vulns", [])
        )
        or "none"
    )
    cells = [name, version, licence, who, pinned_date, f"{latest} ({latest_date})", advisories]
    return "| " + " | ".join(cells) + " |"


def main(path: str) -> None:
    print(
        "| package | version | licence | author / maintainer | pinned released "
        "| latest (date) | OSV advisories |"
    )
    print("|---|---|---|---|---|---|---|")
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if line and not line.startswith("#"):
                name, version = line.split("==")
                print(_row(name, version))


if __name__ == "__main__":
    main(sys.argv[1])
