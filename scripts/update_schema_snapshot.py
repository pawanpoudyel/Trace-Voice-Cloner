"""Write tests/fixtures/settings/schema_v<N>.json from core/settings.py (SCHEMA001).

Refuses to overwrite a snapshot whose shape differs: a changed shape needs a SCHEMA_VERSION bump, a migration
and a fixture first. Usage: uv run --frozen python scripts/update_schema_snapshot.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.checks import schema_snapshot  # noqa: E402


def main() -> int:
    current = schema_snapshot.current_shape(ROOT)
    if current is None:
        print("core/settings.py not found", file=sys.stderr)
        return 2
    version, shape = current
    target = schema_snapshot.snapshot_path(ROOT, version)
    text = schema_snapshot.snapshot_text(version, shape)
    if target.is_file() and target.read_text(encoding="utf-8") != text:
        print(
            f"refusing to overwrite {target.relative_to(ROOT)}: the shape changed but SCHEMA_VERSION is "
            f"still "
            f"{version}. Bump the version, add a migration and a fixture first.",
            file=sys.stderr,
        )
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
