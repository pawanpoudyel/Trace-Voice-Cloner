"""Structural checks (design section 9). Each module exposes `run(root: Path) -> list[Finding]`."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from scripts.checks import (
    deps,
    effects,
    env,
    install_iss,
    leak,
    licenses,
    models,
    names,
    net,
    paths,
    privacy,
    rt_rules,
    schema_snapshot,
    threads,
    vendor,
    writes,
)
from scripts.checks.common import Finding

CHECKS: dict[str, Callable[[Path], list[Finding]]] = {
    "env": env.run,
    "leak": leak.run,
    "rt_rules": rt_rules.run,
    "names": names.run,
    "privacy": privacy.run,
    "writes": writes.run,
    "paths": paths.run,
    "net": net.run,
    "threads": threads.run,
    "models": models.run,
    "effects": effects.run,
    "schema_snapshot": schema_snapshot.run,
    "deps": deps.run,
    "licenses": licenses.run,
    "vendor": vendor.run,
    "install_iss": install_iss.run,
}

__all__ = ["CHECKS", "Finding"]
