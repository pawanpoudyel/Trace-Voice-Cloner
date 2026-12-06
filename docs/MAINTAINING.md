# Maintaining

Procedures for the owner and agents. Rules live in [AGENTS.md](../AGENTS.md); guardrail IDs in [RULES.md](RULES.md). Run `source scripts/env.sh` (or `. .\scripts\env.ps1`) first.

## Add a dependency

1. Ask the owner first; prefer stdlib or a small local helper. No approval, no change.
2. Put the pin in `pyproject.toml` and write `name==version` lines to a scratch file.
3. Vet: `uv run --frozen python scripts/vet_deps.py <file>` (stdlib only, needs network; queries PyPI for licence, maintainer and the pin's release date, and osv.dev for advisories on the exact version). Reject unknown maintainers, a missing licence or open advisories without owner sign-off.
4. Add the rows to [DEPENDENCIES.md](../DEPENDENCIES.md) (DEP001 compares `uv export` names to that table; LICENSE001 wants an SPDX id).
5. Lock with `uv lock` (the one time it is allowed; only one agent at a time), then `uv sync --frozen`, then run check.
6. Anything installed outside the repo goes in [dev-cleanup.md](dev-cleanup.md).

## Bump torch

1. New pin from `https://download.pytorch.org/whl/cu128` only (torch and torchaudio together; must support the RTX 5060, `sm_120`).
2. Vetting row in DEPENDENCIES.md (see above), then lock and sync.
3. Spike benchmark: rerun the conversion benchmark against the previous numbers in design §11 (latency, VRAM, fp16 output equal within tolerance).
4. `check.py --verify` with the gpu tests green.
5. Owner approval before merging.

## Change a schema (settings or voice.json)

SCHEMA001 blocks a shape change without all three: a `schema_version` bump, a `SETTINGS_MIGRATIONS[n]` (or voice) step in `storage/migrations.py`, and a fixture proving old values survive and new keys get defaults. After that, regenerate the snapshot (`uv run --frozen python scripts/update_schema_snapshot.py`) and update design §5.

## Vendor third-party code (slice 2)

Code goes in `third_party/<name>/` with its licence and a `VENDORED.md` listing the upstream commit, each file's sha256 and a patch table. Any edit to a vendored file needs a patch row, or VENDOR001 fails. Weights are listed in `models/manifest.toml` (path, sha256, bytes, licence, source URL).

## Update dev-cleanup.md

Whenever something is created outside the repo (an installer, a registry entry, a cache), add a row with what, where and how to remove it. When it is removed, tick or delete the row.

## Portable preview

From the repo root in Git Bash, run `source scripts/env.sh && uv run --frozen python scripts/build.py --stage-only`. The script builds `build/portable/` and runs the offline Seed-VC smoke test. With the pinned runtime archive absent, it can use the matching repo-local managed Python. The preview keeps its app packages in a separate directory.

Run `build/portable/runtime/pythonw.exe -I -X utf8 -m trace_vc` to open the preview. Its voices, settings and logs live under `build/portable/data/`. The build refuses to replace an existing preview containing user data.

## Release

1. Run `source scripts/env.sh && uv run --frozen python scripts/fetch_assets.py --runtime --innosetup` on a development machine with publisher access. It checks the pins in `assets.lock.toml` before using the runtime and verifies the compiler installer signature before running portable setup.
2. Run `source scripts/env.sh && uv run --frozen python scripts/build.py`. It runs `check.py --verify`, stages the locked runtime and models, runs the offline GPU smoke, and builds `build/TraceVoiceCloner-Setup-<version>.exe`. The size limit is 4,000,000,000 bytes.
3. Run `source scripts/env.sh && uv run --frozen pytest tests/installer -m installer -q` with a repo-local pytest base temp directory. These tests use the installer’s test mode to preserve Windows settings and the existing VB-Cable installation.
