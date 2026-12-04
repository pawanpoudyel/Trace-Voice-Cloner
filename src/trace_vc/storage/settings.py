"""SettingsStore: load (repairing corrupt or newer files), save atomically, reset."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from trace_vc.core import settings as core_settings
from trace_vc.core.errors import SchemaTooNew, SettingsError
from trace_vc.core.settings import DEFAULTS, LoadResult, Settings
from trace_vc.storage import atomic, migrations, paths

__all__ = ["LoadResult", "SettingsStore"]


class SettingsStore:
    def __init__(self, data: Path | None = None) -> None:
        self._data = data if data is not None else paths.data_dir()
        self._path = self._data / "settings.json"
        self._read_only = False  # newer-schema file: never overwrite it this session

    @property
    def path(self) -> Path:
        return self._path

    def _set_aside(self, reason: str) -> str:
        backup = self._path.with_name(f"settings.json.bak-{migrations.utc_stamp()}")
        atomic.move_file_atomic(self._path, backup)
        return f"{reason}; kept it as {backup.name} and loaded defaults."

    def load(self) -> LoadResult:
        self._read_only = False
        if not self._path.is_file():
            return LoadResult(DEFAULTS)
        try:
            raw: Any = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("top level is not an object")
            version = raw.get("schema_version")
            if (
                isinstance(version, int)
                and not isinstance(version, bool)
                and version < migrations.SETTINGS_SCHEMA_VERSION
            ):
                migrations.backup_data_dir(self._data, version)
                raw = migrations.migrate(
                    raw, migrations.SETTINGS_MIGRATIONS, migrations.SETTINGS_SCHEMA_VERSION
                )
            return LoadResult(core_settings.validate(raw))
        except SchemaTooNew:
            self._read_only = True
            return LoadResult(
                DEFAULTS,
                "settings.json was written by a newer version; using defaults this session "
                "and leaving the file untouched.",
            )
        except (ValueError, SettingsError, OSError) as exc:  # JSONDecodeError is a ValueError
            return LoadResult(
                DEFAULTS, self._set_aside(f"settings.json was unreadable ({type(exc).__name__})")
            )

    def check(self) -> str | None:
        """Non-mutating validation for --doctor: None if loadable, else the problem."""
        if not self._path.is_file():
            return None
        try:
            raw: Any = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return "top level is not an object"
            core_settings.validate(raw)
        except SchemaTooNew:
            return "written by a newer version"
        except (ValueError, SettingsError, OSError) as exc:
            return f"{type(exc).__name__}: {exc}"
        return None

    def save(self, settings: Settings) -> None:
        if self._read_only:
            return
        atomic.write_json_atomic(self._path, core_settings.to_dict(settings))

    def reset(self) -> Path | None:
        """``--reset-settings``: move the file aside. Returns the backup path, or None if there was none."""
        if not self._path.is_file():
            return None
        backup = self._path.with_name(f"settings.json.bak-{migrations.utc_stamp()}")
        atomic.move_file_atomic(self._path, backup)
        self._read_only = False
        return backup
