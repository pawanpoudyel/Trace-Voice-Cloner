"""SCHEMA001: a settings shape change needs a version bump, a migration and a fixture (design section 5)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from scripts.checks.common import Finding

SETTINGS = "src/trace_vc/core/settings.py"
MIGRATIONS = "src/trace_vc/storage/migrations.py"
SNAPSHOT_DIR = "tests/fixtures/settings"


def _is_dataclass(node: ast.ClassDef) -> bool:
    return any("dataclass" in ast.unparse(d) for d in node.decorator_list)


def current_shape(root: Path) -> tuple[int, dict[str, Any]] | None:
    """(SCHEMA_VERSION, {class: {field: [annotation, default]}}) read from core/settings.py, or None."""
    path = root / SETTINGS
    if not path.is_file():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8"))
    version = 0
    shape: dict[str, Any] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "SCHEMA_VERSION" for t in node.targets)
        ) or (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "SCHEMA_VERSION"
        ):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
                version = node.value.value
        elif isinstance(node, ast.ClassDef) and _is_dataclass(node):
            fields: dict[str, list[str | None]] = {}
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    default = None if item.value is None else ast.unparse(item.value)
                    fields[item.target.id] = [ast.unparse(item.annotation), default]
            shape[node.name] = fields
    return version, shape


def snapshot_path(root: Path, version: int) -> Path:
    return root / SNAPSHOT_DIR / f"schema_v{version}.json"


def snapshot_text(version: int, shape: dict[str, Any]) -> str:
    return json.dumps({"schema_version": version, "classes": shape}, indent=2, sort_keys=True) + "\n"


def _migration_keys(root: Path) -> set[int]:
    path = root / MIGRATIONS
    if not path.is_file():
        return set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        target = (
            node.targets[0]
            if isinstance(node, ast.Assign) and node.targets
            else getattr(node, "target", None)
        )
        if (
            isinstance(target, ast.Name)
            and target.id == "SETTINGS_MIGRATIONS"
            and isinstance(getattr(node, "value", None), ast.Dict)
        ):
            table = getattr(node, "value")  # noqa: B009
            return {k.value for k in table.keys if isinstance(k, ast.Constant) and isinstance(k.value, int)}
    return set()


def run(root: Path) -> list[Finding]:
    current = current_shape(root)
    if current is None:
        return [Finding("SCHEMA001", SETTINGS, 1, "core/settings.py is missing")]
    version, shape = current
    found: list[Finding] = []
    snapshot = snapshot_path(root, version)
    display = snapshot.relative_to(root).as_posix()
    if version < 1:
        return [Finding("SCHEMA001", SETTINGS, 1, "SCHEMA_VERSION not found")]
    if not snapshot.is_file():
        found.append(
            Finding(
                "SCHEMA001",
                display,
                1,
                f"no snapshot for schema {version}: run scripts/update_schema_snapshot.py",
            )
        )
    elif json.loads(snapshot.read_text(encoding="utf-8")) != json.loads(snapshot_text(version, shape)):
        found.append(
            Finding(
                "SCHEMA001",
                SETTINGS,
                1,
                f"Settings shape changed but SCHEMA_VERSION is still {version}: bump it, add "
                f"SETTINGS_MIGRATIONS[{version}] and a fixture, then run scripts/update_schema_snapshot.py",
            )
        )
    migrations = _migration_keys(root)
    for old in range(1, version):
        if not snapshot_path(root, old).is_file():
            found.append(
                Finding(
                    "SCHEMA001",
                    f"{SNAPSHOT_DIR}/schema_v{old}.json",
                    1,
                    f"snapshot for schema {old} is missing",
                )
            )
        if old not in migrations:
            found.append(
                Finding("SCHEMA001", MIGRATIONS, 1, f"SETTINGS_MIGRATIONS has no migration from schema {old}")
            )
        if not list((root / SNAPSHOT_DIR).glob(f"settings_v{old}*.json")):
            found.append(
                Finding("SCHEMA001", SNAPSHOT_DIR, 1, f"no fixture settings_v{old}*.json for schema {old}")
            )
    return found
