# AGENTS.md

Trace Voice Cloner: a Windows 11 app. Hold a hotkey, speak, release; friends on Discord hear the same words in a cloned voice through a virtual mic, and the real mic never leaks while the key is held. One Python 3.12 process, package `trace_vc`, pure core plus adapters ([design](docs/design.md), [product](PRODUCT.md)).

Built: tier A (`identity`/`fake` engines) and slice 2 (the real `seed_vc` engine, `third_party/`, `scripts/fetch_assets.py`, `-m gpu` tests). Slice 3 (voice add/remove via the decode child `tools/decode_clip.py` + `storage/decode.py` with VAD numbers in `core.policy`; hotkey capture `HotkeyListener.capture_next_chord`; headphones dropdown; settings schema v2) is built. Not built yet: `build.py`, installer (slices 4-5). Default hotkey F9.

## Setup (once, then every shell)

Prerequisites: Windows 11 x64, `uv` on PATH, Git Bash or PowerShell. `.scratch/` is the owner's local, gitignored design/spike folder (not in a clone): treat references to it as owner-machine only.

Every shell sources the env script first, from the repo root. Otherwise uv builds `.venv` on a Python outside the repo (ENV001 fails pytest and check).
- bash: `source scripts/env.sh`; PowerShell: `. .\scripts\env.ps1`
- First time only (skip if `.venv/` and `.cache/python/` exist): `uv python install 3.12.13 --no-registry --no-bin`, then `uv sync --frozen`.
- Always `uv run --frozen`. `uv lock`, `uv add`, `uv sync --upgrade` belong to dependency work ([MAINTAINING](docs/MAINTAINING.md)), one agent at a time, never while another agent runs tests.
- A bare `pytest` also runs `gpu`/`hw` tests; check uses `-m "not gpu and not hw and not installer"`.

## Commands

| Goal | Command (after env) |
|---|---|
| check (run before saying done) | `uv run --frozen python scripts/check.py` |
| verify (check + gpu + hw; fails while VB-Cable is missing, until slice 1) | `uv run --frozen python scripts/check.py --verify` |
| focused loop | `uv run --frozen pytest tests/unit tests/audio -x -q` (or `-k name`) |
| run window | `uv run --frozen python -m trace_vc --engine identity` (or `fake`) |
| headless | `uv run --frozen python -m trace_vc --headless-smoke N` |
| diagnostics | `uv run --frozen python -m trace_vc --doctor [--strict] [--save]` |
| other | `--reset-settings`; `python -m trace_vc.tools.has_cable`; dev flag `--data-root DIR` |

The default engine is `seed_vc`; it needs the GPU and `.models/` (`uv run --frozen python scripts/fetch_assets.py`, the only networked script; `--from-dir DIR` seeds it from local files). Missing models show "Model files missing — run scripts/fetch_assets.py"; there is no silent fallback, `--engine identity` is the dev choice. Real-model tests: `uv run --frozen pytest -m gpu -q`.

No GPU and no VB-Cable are needed for `identity`/`fake`: the app runs, the status shows a "VB-Cable not installed" notice and the virtual-mic stream is simply not opened; `--doctor` reports both. hw tests skip here, so `--verify` is expected to fail until slice 1.

## Layers and where a feature goes

`core` (stdlib + numpy; pure, no I/O, threads or clock) <- adapters `audio`, `hotkey`, `infer`, `storage`, `ui`, `diag` (import `core` only, never each other) <- `app` (the only importer of adapters). Contracts: `.importlinter`; rules: [docs/RULES.md](docs/RULES.md).
- Key-press behaviour: event/effect in `core/session.py`, a row in `tests/unit/test_session_table.py`, a handler in `app/controller.py` (EFFECT001).
- Setting: `core/settings.py` + migration + fixture (SCHEMA001), then a widget in `ui/window.py`.
- Engine: `infer/engines/<name>/` with `@register`, presets, `third_party/<name>/` + `VENDORED.md`, manifest entries, contract and gpu tests.
- Cue: `CueKind` in `core/types.py`, then `audio/cues.py`.
- Device names and "CABLE ..." strings: only `core/roles.py`, `audio/backend.py`, `audio/engine.py`.

| Capability | Only in | Rule |
|---|---|---|
| create threads | `app/threads.py` | THREAD001 |
| write files | `storage/atomic.py` (log handlers in `diag/log.py`; audio in `storage/voices.py`) | WRITE001, PRIV001 |
| know paths / install locations | `storage/paths.py` | PATH001 |
| open the gate | controller `OpenGate` handler (via `AudioEngine.open_gate`) | LEAK002 |
| import torch | `infer` | G1 |
| import sounddevice | `audio/backend.py` | G1 |
| import tkinter | `ui` | G1, THREAD001 |
| `ctypes.windll` | `hotkey`, `app/single_instance.py` | G1 |
| imports inside `audio.rt` | numpy and `audio.rt` only | RT001 |
| network | nothing (`diag/offline.py` may import socket to block it) | NET001 |

## Owner's standing rules

- Installs stay in the repo: gitignored `.cache/` (uv, python, hf, torch, cuda), `.venv`, `.models/`, `.devdata/`. Anything that lands outside gets a row in [docs/dev-cleanup.md](docs/dev-cleanup.md) at once.
- Dependencies are vetted and pinned (PyPI, and `download.pytorch.org/whl/cu128` for torch/torchaudio). A new one needs the owner's approval, a `DEPENDENCIES.md` row and DEP001 green. Stop and ask; prefer stdlib.
- No admin actions, driver installs, restore points or registry writes. VB-Cable is installed by the owner (slice 1).
- A permission block is final: report the exact command and reason; use no workaround.
- Commit and push only when the owner asks.
- Models run in fp16 (owner decision 2026-12-04).
- `.scratch/Recording.m4a` is the owner's voice: optional tests only (skip when missing), never committed. Fixtures are synthetic, written to `tmp_path`.
- Rows already in dev-cleanup.md are the owner's to clean: do not delete those caches yourself.
- Dependency allowlist: [DEPENDENCIES.md](DEPENDENCIES.md); Python 3.12 stdlib (e.g. `tomllib`) is always preferred.

## Invariants (full text: PRODUCT.md)

| | Guardrail |
|---|---|
| I1 No leak: real mic never reaches the virtual mic from press until the gate reopens | LEAK002/003, `tests/audio/test_no_leak.py`, session table |
| I2 One writer: only `VirtualMicGate` writes the virtual mic | LEAK001 |
| I3 Takes and clips stay in memory and are zero-filled | PRIV001 |
| I4 Offline | NET001, ENV flags |
| I5 Voices are deleted only via confirmed Remove | INSTALL001, voice tests |
| I6 Close ends every thread | THREAD001, process-exit test |
| I7 Only the hotkey is recognised; no keys logged | PRIV002 |
| I8 Writes only inside the install folder's `data\` | PATH001, WRITE001 |

Gate work (open/close, KeyDown posting) follows the press-generation protocol: `gate.close()` returns a generation; the controller notes it on the audio engine before `session.handle(KeyDown)`; an open passes only while its token equals the newest generation. Keep that order ([ADR 0007](docs/decisions/0007-press-generation-gate.md)).

## Testing

- Fakes only at true boundaries (clock, audio backend, keyboard, mic): `tests/fakes`, imported as `from fakes.x import ...`. Keep real code behind them.
- Layout `tests/{unit,audio,storage,system,contract,ui,structure,gpu,hw}`. No `__init__.py` in test dirs, so test file basenames must be unique.
- Tests are deterministic and fast (FakeClock; no real sleeps over 50 ms). `hw` tests skip with the reason `VB-Cable not installed`; do not hide that skip.

## Language

Use [GLOSSARY.md](GLOSSARY.md) terms in code and prose: `real_mic`, `virtual_mic`, `headphones`, `take`, `target_voice`, `cloned_clip`, passthrough, press generation. Bare `mic`, `output`, `device`, `input` as identifiers fail NAME001/002 (strings, comments and PortAudio protocol names like `default_input` are exempt; see RULES).

## Done means

1. `scripts/check.py` is green.
2. New behaviour has a table row or a test that fails without it.
3. Docs match: design, RULES, glossary, ADR for a decision worth recording.
4. No new dependency, no files outside the repo; a row in dev-cleanup if there were.

Maintenance procedures (torch bump, dependency, schema, vendoring, release): [docs/MAINTAINING.md](docs/MAINTAINING.md).
