"""Schema versions and migration chains for settings and voice metadata, plus pre-migration backups."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trace_vc.core import settings as core_settings
from trace_vc.storage import atomic

Migration = Callable[[dict[str, Any]], dict[str, Any]]

SETTINGS_SCHEMA_VERSION: int = core_settings.SCHEMA_VERSION


def _settings_v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """v2 adds `headphones` (name + host_api, or null = "System default", D40); every v1 value is kept."""
    data.setdefault("headphones", None)
    return data


def _settings_v2_to_v3(data: dict[str, Any]) -> dict[str, Any]:
    """v3 adds `tuning` (voice id -> per-voice overrides); empty = every voice uses preset defaults."""
    data.setdefault("tuning", {})
    return data


SETTINGS_MIGRATIONS: dict[int, Migration] = {
    1: _settings_v1_to_v2,
    2: _settings_v2_to_v3,
}  # from-version -> from-version + 1
VOICE_SCHEMA_VERSION = 1
VOICE_MIGRATIONS: dict[int, Migration] = {}

BACKUPS_KEPT = 2


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def migrate(raw: Mapping[str, Any], migrations: Mapping[int, Migration], target: int) -> dict[str, Any]:
    """Apply migrations from ``raw['schema_version']`` up to ``target``. Raises ValueError on a gap."""
    data = dict(raw)
    version = data.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError("schema_version missing or not an integer")
    while version < target:
        step = migrations.get(version)
        if step is None:
            raise ValueError(f"no migration from schema {version}")
        data = step(data)
        version += 1
        data["schema_version"] = version
    return data


def backup_data_dir(data: Path, from_version: int) -> Path:
    """Copy ``data`` to ``data/_backup/<from>-<utc>`` (excluding ``_backup``); keep the last 2."""
    backups = data / "_backup"
    dest = backups / f"{from_version}-{utc_stamp()}"
    atomic.make_dir(dest)
    for entry in data.iterdir():
        if entry.name == "_backup":
            continue
        if entry.is_dir():
            atomic.copy_tree(entry, dest / entry.name)
        else:
            atomic.write_bytes_atomic(dest / entry.name, entry.read_bytes())
    atomic.prune_dirs(backups, BACKUPS_KEPT)
    return dest
