# Trace Voice Cloner — Design

What and for whom: [PRODUCT.md](../PRODUCT.md). Terms: [GLOSSARY.md](../GLOSSARY.md). Decisions: [docs/decisions/](decisions/). Open items: [open-questions.md](open-questions.md). Dev-machine cleanup list: [dev-cleanup.md](dev-cleanup.md).

> The repository includes the tier A app, VB-Cable hardware tests, the Seed-VC engine and model fetcher, and the slice 3 voice library and settings UI. Slice 4 adds real-engine end-to-end hardware tests. Slice 5 adds a portable preview, release build script and installer tests. Release compilation and installer verification require the pinned tools. Spike measurements are recorded below and in the owner's local `.scratch/spikes/` directory.

---

## 1. Shape

One Python 3.12 process with one package, `trace_vc`:
- **Pure core.** `trace_vc.core` holds the session state machine, device roles, policies, types and ports. No I/O, no threads, no clock of its own.
- **Adapters** around the core: `audio` (PortAudio via sounddevice), `hotkey` (Windows Raw Input), `infer` (Seed-VC behind a `VoiceConverter` port), `storage` (settings and voice library), `ui` (Tk) and `diag` (logging, doctor).
- **Composition root.** `trace_vc.app` wires everything together and runs one **controller thread**. The controller turns events into effects through a lookup table: every decision lives in `core.session`, which is pure and table-tested.
- **One writer.** `VirtualMicGate` is the only code that produces virtual-mic samples.

It ships as an embedded CPython plus locked wheels plus models, packed by Inno Setup into one setup exe that installs into one folder.

---

## 2. Stack

Versions marked ✅ are proven by a spike on the owner's PC. Every dependency is listed with its purpose in `DEPENDENCIES.md` (planned). Adding one requires the owner's approval and is enforced by check DEP001.

| Technology | Version | Responsibility | Why | Rejected alternative |
|---|---|---|---|---|
| CPython (python-build-standalone, `install_only`) | 3.12.x (exact build pinned in `assets.lock.toml`) | Runtime, the same in dev and shipped | Relocatable plain folder, nothing to bootstrap, no bootloader for antivirus to flag; cp312 wheels exist for every dependency | PyInstaller/Nuitka (see [ADR 0001](decisions/0001-embedded-python-inno-setup.md)) |
| uv | the owner's installed version, recorded in `uv.lock` | Lockfile, dev environment, hashed export for the build | One tool; reproducible | pip-tools, poetry |
| PyTorch + torchaudio | **2.11.0+cu128** ✅ (index `download.pytorch.org/whl/cu128`) | GPU inference; kaldi fbank for CAMPPlus | Proven on RTX 5060 (sm_120 in the arch list, 15.4 TFLOPS fp16). torch 2.15 ships only cu132; adopt it only via the torch-bump procedure | 2.15.0+cu132 (unproven), ONNX/TensorRT (later optimisation) |
| Seed-VC, vendored inference subset | commit `51383efd921027683c89e5348211d93ff12ac2a8` ✅, GPL-3.0 code and weights | Voice conversion | Best zero-shot evidence; `diffusion_steps` is the quality knob; measured on the target ([ADR 0002](decisions/0002-seed-vc-vendored-gpl.md)) | MeanVC2 (Apache-2.0, 16 kHz, unproven on Windows): the documented swap-in |
| DAC `nn/quantize.py`, `nn/layers.py` | copied from `descriptinc/descript-audio-codec` (MIT) ✅ | `VectorQuantize`, `WNConv1d` used by Seed-VC | Two files instead of a package pulling ~20 dependencies, including protobuf < 3.20 | `descript-audio-codec` package |
| ~~transformers (+ tokenizers, huggingface-hub)~~ **removed 2026-12-04** | the Whisper-small encoder and log-mel extractor are vendored in `third_party/whisper_enc` (Apache-2.0, cut from transformers 4.46.3, output bit-identical); transformers, tokenizers, huggingface-hub, regex, requests, tqdm, certifi, charset-normalizer, idna and urllib3 left the lock | Whisper-small encoder used by Seed-VC; loaded from local safetensors | no hub client in the app at all | - |
| numpy | **1.26.4** ✅ | Audio buffers | Proven with the vendored code | 2.x (untested with the vendored code) |
| einops 0.8.0, munch 4.0.0, pyyaml | ✅ | Seed-VC's own imports | Required by the vendored code | — |
| python-sounddevice | **0.5.6** ✅ (bundles PortAudio 19.7) | The three streams: real mic, virtual mic, headphones (WASAPI shared) | Sees the owner's devices at 48 kHz | soundcard, PyAudioWPatch |
| soxr (python-soxr) | pin at build | Resampling 48 kHz ↔ 22.05 kHz on the worker thread | Small, fast | scipy, torchaudio resample |
| PyAV (`av`) | pin at build | Decoding uploaded clips (WAV/MP3/FLAC/M4A/OGG) in a child process | One decoder for every allowed format | soundfile (no M4A), ffmpeg.exe |
| stdlib `wave` | — | Writing and reading stored voice WAVs (PCM16 mono) | No dependency | soundfile |
| stdlib `tkinter`/ttk | ships with the runtime | The small window | Zero size; enough for the controls | PySide6 (+100–200 MB) |
| stdlib `ctypes` | — | Raw Input hotkey, `GetAsyncKeyState` watchdog, named mutex | We own it; no hook ([ADR 0004](decisions/0004-raw-input-hotkey.md)) | WH_KEYBOARD_LL hook (works, but looks like a cheat or keylogger), `keyboard` (unmaintained), pynput (LGPL) |
| comtypes | **conditional** | Watching the default render endpoint | Only if spike R9 shows the default device isn't followed otherwise | — |
| ruff, mypy (`--strict`), import-linter, pytest, hypothesis | pin at build | Lint, format, types, layers, tests, the no-leak property test | Standard | — |
| Inno Setup | **7.x** (pinned at build) | Installer and uninstaller | Single setup exe up to ~4.2e9 bytes without spanning; per-user installs; `[Code]` for the custom uninstall page | NSIS (2 GB limit), MSI/WiX, MSIX (cannot install drivers) |
| VB-Audio VB-CABLE | Driver Pack (pinned sha256 + Authenticode check) | The virtual microphone: we write to "CABLE Input"; Discord reads "CABLE Output" | Signed, standard; the owner's choice ([ADR 0005](decisions/0005-vb-cable-virtual-mic.md)) | Own driver (needs EV signing), Steam Streaming devices (no loopback; spike) |

**Removed from the vendored path** (proven by spike S2): `librosa`, which pulls in numba and llvmlite. It is used only for `load`, which the app replaces with its own decode, and for the slaney mel filterbank, which is replaced by a torchaudio or numpy equivalent proven equal. `scipy` is dropped if only the BigVGAN plotting/wav helpers use it. `matplotlib` is already removed (patched import).

**Allowed package sources:** PyPI and `https://download.pytorch.org/whl/cu128` only (uv index config). Model weights come only from the publishers listed in `models/manifest.toml`, with sha256. Licence notes: Seed-VC is GPL-3.0, so the app is GPL-3.0; VB-Cable is donationware for personal use.

---

## 3. Build, run, install

### 3.1 Dev environment: everything inside the repo
The owner's rule: development installs never land outside the repo.
- No `uv.toml` (uv 0.11 cannot hold this config there). uv config lives in `pyproject.toml [tool.uv]`: `cache-dir = ".cache/uv"`, only managed Pythons, `python-downloads = "never"`, Windows-x64 environments, the explicit cu128 index for torch/torchaudio, a setuptools override. The Python install dir comes from `UV_PYTHON_INSTALL_DIR`, set by `scripts/env.ps1` / `scripts/env.sh`, which also set `UV_CACHE_DIR`, `HF_HOME`, `TORCH_HOME`, `CUDA_CACHE_PATH`, `XDG_CACHE_HOME` (all under `.cache/`: `uv`, `python`, `hf`, `torch`, `cuda`) and the HF/transformers offline flags. Every shell sources it first; `tests/conftest.py` fails with ENV001 if `.venv` sits on a Python outside the repo.
- First-time setup: source the env script, `uv python install 3.12.13 --no-registry --no-bin`, `uv sync --frozen`.
- Model weights for dev live in `.models/`, fetched by `scripts/fetch_assets.py` and checked against `assets.lock.toml` and `models/manifest.toml`.
- Dev user data lives in `.devdata/`, the dev equivalent of `data\`, chosen by `storage/paths.py` when not installed.
- All of these are gitignored. Anything that must live outside the repo goes in [dev-cleanup.md](dev-cleanup.md) the moment it is created.

### 3.2 Commands (names fixed by `/design-to-repo`)
```
source scripts/env.sh   (or  . scripts/env.ps1)   # every shell, first
uv sync --frozen                                    # locked deps (torch from the cu128 index)
uv run --frozen python -m trace_vc --engine identity   # window; converted clip = take (audio/UI work)
uv run --frozen python -m trace_vc --engine fake       # window; FakeEngine
uv run --frozen python -m trace_vc --headless-smoke N  # N seconds without a window
uv run --frozen python -m trace_vc --doctor [--strict] [--save]   # diagnostics report
uv run --frozen python -m trace_vc --reset-settings    # move settings.json aside, then start
uv run --frozen python -m trace_vc.tools.has_cable     # is VB-Cable present
uv run --frozen python scripts/check.py            # check: format, lint, types, import contracts, structural checks, fast tests
uv run --frozen python scripts/check.py --verify   # verify: check + gpu + hw tests; fails while VB-Cable is missing
# slice 2: --engine seed_vc (today: "arrives in slice 2"); slice 5: scripts/fetch_assets.py, scripts/build.py
# hidden dev flag: --data-root DIR (data, logs and single-instance name under DIR; used by tests)
```

### 3.3 Build (`scripts/build.py`, wrapped by `build.ps1`)

`--stage-only` builds a portable preview in `build/portable/`. It can copy the matching repo-managed Python when the runtime archive is unavailable and installs locked packages into a separate application directory. The preview must pass the normal repo gate and the installed offline conversion smoke. A release requires the pinned archive and compiler and stages files in `build/stage/`.

1. Run `verify`. Run `uv lock --check`. Run DEP001: every exported requirement must be on the allowlist in `DEPENDENCIES.md`.
2. Unpack the pinned PBS tarball into `build/stage/runtime/`.
3. `uv export --frozen --no-dev --format requirements-txt`, then `uv pip install --python build/stage/runtime/python.exe --require-hashes --no-deps -r …`, then install the app wheel the same way.
4. Prune the stage. Rules live in `packaging/prune.toml`, each with a reason: tests, `__pycache__`, `torch/include`, `*.lib`.
5. Convert the weights into `build/stage/models/`. Each source file is sha256-checked, loaded with `torch.load(weights_only=True)`, and saved as `.safetensors` (Whisper: encoder only, fp16 where equivalent). Write `models/manifest.toml` with the final hashes.
6. VB-Cable is **not** bundled (its licence forbids integrating the pack into another installer without the author's agreement; owner chose option (b), 2026-12-04). The build only records the pinned pack URL, sha256 and expected signer in `assets.lock.toml`.
7. **Stage smoke test:** `runtime\python.exe -I -m trace_vc --doctor --strict --convert-fixture`. It generates a five-second take and a separate target reference in memory, then converts the take with the real engine. Pass requires finite, non-silent samples within the Light budget and an active socket guard.
8. `ISCC packaging/installer.iss` (LZMA2, solid, `SetupArchitecture=x64`).
9. **Size gate SIZE001:** fail if `Setup.exe` exceeds 4,000,000,000 bytes. Print the installer's sha256 (the build is unsigned).

### 3.4 Install layout (single folder, per user, [ADR 0003](decisions/0003-single-install-folder.md))
```
%LOCALAPPDATA%\Programs\Trace Voice Cloner\
├─ runtime\                 python + site-packages (incl. trace_vc)
├─ models\                  *.safetensors + manifest.toml
├─ redist\vbcable\          official VB-Cable pack, downloaded + verified at install time, kept as-is for removal
├─ install-state.json       {version, vbcable_installed_by_us}
├─ cache\                   HF/torch/CUDA caches (sibling of data\, so backups stay small; removed on uninstall)
├─ install-complete.marker  written last by the installer
├─ THIRD_PARTY.md  LICENSE.txt  README.txt
└─ data\                    created by the app; never touched by install/upgrade
   ├─ settings.json
   ├─ voices\v_<12 hex>\{voice.json, reference.wav}
   ├─ logs\{app.log, fault.log, doctor.txt}
   └─ _backup\<from>-<utc>\  (pre-migration copies, last 2 kept)
```
- **Shortcuts:**
  - "Trace Voice Cloner" runs `runtime\pythonw.exe -I -X utf8 -m trace_vc`.
  - "Trace Voice Cloner – Diagnostics" runs `runtime\python.exe -I -m trace_vc --doctor --save`, which writes `data\logs\doctor.txt` and opens it.
- **Installer settings:** `PrivilegesRequired=lowest`. `AppMutex=Local\TraceVoiceCloner.Instance` (the same name as the app's single-instance mutex), so the installer asks you to close the app first. `ExtraDiskSpaceRequired` is set to the unpacked size. The post-install launch never runs elevated.
- **VB-Cable step:**
  1. Detection uses the same Python code the app uses (`python -I -m trace_vc.tools.has_cable`; exit 0 means present).
  2. If missing, a wizard page explains the step.
  3. The installer downloads the official pack from VB-Audio (the only network use: at install time, only when VB-Cable is missing), checks the pinned sha256 and the Authenticode signer (BUREL VINCENT), keeps it unmodified in `{app}\redist\vbcable\`, and runs VB-Audio's own setup via `ShellExec('runas', …)` (silent flags: spike R6; otherwise the owner clicks Install Driver). The same logic is proven in dev by `scripts/install_vbcable.ps1`. No internet → the step is skipped with "connect and rerun the installer to add VB-Cable".
  4. The step is **non-fatal**: the exit code is recorded in `install-state.json`; on failure or a declined prompt, the final page says "rerun the installer to repair".
- **Upgrade:** a fixed `AppId`. `[InstallDelete]` removes `{app}\runtime` and `{app}\models` only. Check INSTALL001 proves no Install/Uninstall rule can match `{app}\data`.
- **Uninstall:** a custom page with one checkbox.
  - "Keep my voices and settings" is unticked by default. Unticked, the whole folder is deleted; ticked, `data\` stays.
  - **VB-Cable is removed automatically when this app installed it** (`vbcable_installed_by_us`; owner, 2026-12-04): the uninstaller re-verifies the kept pack's signature, runs its setup elevated to Remove Driver (one UAC prompt), and tells the owner a reboot finishes removal (it never reboots by itself). A VB-Cable that was present before our install is left alone. A declined prompt → the final page gives the manual removal steps.
- **Offline:** `app.main` sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` before any import and installs the socket guard.

---

## 4. Modules and boundaries

```
                 trace_vc.app            (composition root: main, controller thread, wiring, threads, single_instance)
   ┌──────────┬──────────┬──────────┬──────────┬──────────┐
   ui        audio      infer     hotkey     storage     diag
   (Tk)  (sounddevice) (torch)  (Raw Input) (json/wav)  (logging, doctor, offline guard)
   └──────────┴──────────┴────┬─────┴──────────┴──────────┘
                           trace_vc.core   (pure: roles, session FSM, policy, ports, types, settings)
```
**Rules (enforced by import-linter, check G1):**
- `core` imports only the stdlib and numpy typing.
- The adapters import `core` and nothing else from `trace_vc`; they are independent of each other.
- Only `app` imports adapters.
- Only `infer` imports `torch` and `third_party.*`. Only `audio.backend` imports `sounddevice`. Only `ui` imports `tkinter`. Only `hotkey` and `app.single_instance` use `ctypes.windll`.
- `audio.rt` (realtime callbacks) imports only numpy and `audio.rt`.

| Module | Owns | Public entry points |
|---|---|---|
| `core.roles` | Device-role vocabulary | `DeviceRole` (`REAL_MIC`, `VIRTUAL_MIC`, `HEADPHONES`); `VB_CABLE_RENDER_NAME="CABLE Input"`, `VB_CABLE_CAPTURE_NAME="CABLE Output"` (the only place these strings appear) |
| `core.types` | Typed buffers, ids and conversion parameters | `Take`, `ClonedClip`, `ConversionParams`, `CueSound`, `CueKind`, `VoiceId`, `Preset` (LIGHT, QUALITY), `Chord`, `Hz`, `Gain` |
| `core.settings` | Settings, tuning overrides, preset defaults, validation and clamps | `Settings`, `VoiceTuning`, `validate`, `tuning_for`, `with_tuning`, `without_voice`, `effective_values` |
| `core.tuning` | Pure tuning controls and presentation | `TuningKnob`, `KNOBS`, `default_for`, `effective_of`, `set_override`, `reset_overrides`, `format_value` |
| `core.policy` | Every tunable product number, in one place | `Policy`: `max_take_s=30`, `warn_from_s=25`, `min_hold_s=0.3`, `press_while_converting="ignore"`, `press_while_playing="queue"`, `voice_min_speech_s=5`, `voice_max_s=30`, `voice_max_bytes=100 MB`, `accepted_exts` |
| `core.session` | The state machine ([§6](#6-reference-workflow-hold--speak--release)) | `Session.handle(event, now) -> list[Effect]`; event and effect dataclasses |
| `core.chord` | Combo edge detection with auto-repeat filtering | `ChordTracker.feed(vk, is_down) -> Edge or None` |
| `core.ports` | Protocols the controller drives | `VoiceConverter`, `AudioPort`, `HotkeyPort`, `UiPort`, `SettingsStore`, `VoiceLibrary`, `Clock` |
| `audio.backend` | The only file touching sounddevice | `StreamBackend` protocol; `SoundDeviceBackend` |
| `audio.engine` | Stream lifecycle; device lookup by role; deferred re-open | `AudioEngine.start/reopen/begin_take/end_take/enqueue_clip/cue/set_gain/stats` |
| `audio.rt.gate` | **Sole producer of virtual-mic samples** | `VirtualMicGate` (`@final`): `close()` (any thread, one store), `open()` (controller only), `enqueue_clip`, `render(outdata, frames)` |
| `audio.rt.mic` | Real-mic callback: passthrough ring + take recorder | `RealMicTap.capture` |
| `audio.rt.headphones` | Headphone mixer: clips + cues | `HeadphoneMixer.render`, `play_clip`, `play_cue` |
| `audio.rt.ring` | Preallocated SPSC ring with a drift policy | `Ring.write/read_into/drain` |
| `audio.devices` | Enumeration; refusing the cable as the real mic; default-output watch | `list_real_mic_candidates`, `find(role, name)`, `cable_present()` |
| `audio.cues` | Generated tick, busy and accelerating-warning tones (numpy at import) | `CUES[CueKind]` |
| `hotkey.rawinput` | Hidden-window Raw Input listener thread | `HotkeyListener.start(on_edge)`, `stop()`, `capture_next_chord(cb)`, `is_physically_down(vks)` |
| `infer.worker` | The single inference thread; FIFO of at most 1 pending take | `InferenceWorker.submit/load/shutdown` |
| `infer.engines.base` | Engine registry and creation | `register(name)`, `create(name, models_dir)` (`fake` and `identity` registered) |
| `infer.engines.seed_vc` | Adapter over `third_party/seed_vc` | `SeedVcEngine`; `presets.py` |
| `infer.pitch` | Duration-preserving pitch shift of the take | `shift_pitch(take, rate, semitones)` |
| `infer.gpu` | Fail-fast GPU checks | `check_gpu() -> GpuReport` |
| `storage.paths` | **The only source of install, data, cache and dev paths** (installed cache = `<install>\cache`, a sibling of `data\`; dev = `.cache/`) | `install_root()`, `data_dir()`, `voices_dir()`, `logs_dir()`, `models_dir()` |
| `storage.settings` | Load, save, migrate, backup | `SettingsStore.load() -> LoadResult`, `.save(settings)` |
| `storage.voices` | Voice library (the directory is the index) | `VoiceLibrary.list/add/remove/load_reference` |
| `storage.decode` | Runs the decode child process with caps and timeout | `decode_reference(path) -> Decoded` |
| `storage.atomic` | **The only file writer** | `write_bytes_atomic`, `write_json_atomic`, `move_dir_atomic`, `remove_voice_dir` |
| `storage.migrations` | Schema versions and migration chains | `SETTINGS_SCHEMA_VERSION`, `SETTINGS_MIGRATIONS`, `VOICE_SCHEMA_VERSION`, `VOICE_MIGRATIONS` |
| `ui.window` | Tk widgets, per-voice tuning panel and the `after()` pump | `Window(root, context, bridge, commands)` |
| `diag.log` | Structured logging that refuses audio and key codes | `log.event(name, **fields)` |
| `diag.doctor` | The `--doctor` report | `run(strict) -> Report` |
| `diag.offline` | Socket guard | `install_guard()` |
| `app.main` | Startup order, shutdown, excepthooks | `main(argv)` |
| `app.controller` | Event → `Session` → effects → ports | `Controller.run()`; `EFFECT_HANDLERS` |
| `app.threads` | The only place threads are created (non-daemon, joined at shutdown) | `spawn(name, target)` |
| `tools.has_cable`, `tools.decode_clip` | Installer helper; decode child process | `python -m trace_vc.tools.<name>` |

**`VoiceConverter` port** (the swap point for MeanVC2 or others):
```python
class VoiceConverter(Protocol):
    name: str
    model_rate: Hz
    def load(self) -> None: ...                                    # idempotent; worker thread only
    def prepare_voice(self, voice_id: VoiceId, reference: Mono, rate: Hz) -> None: ...  # caches speaker features in memory
    def convert(
        self, take: Mono, rate: Hz, voice_id: VoiceId, preset: Preset,
        params: ConversionParams | None = None,
    ) -> Mono: ...  # returns at model_rate
    def unload(self) -> None: ...
```
The controller resolves `(similarity, steps, pitch_semitones, speed)` from the selected voice and the job's preset. `None` at the port uses the preset defaults. Seed-VC uses Similarity as `inference_cfg_rate` and Steps as the diffusion step count. Nonzero Pitch shifts the take before feature extraction at the same duration. Speed scales the target mel length by `1 / speed`, so 1.30× is shorter and 0.70× is longer. At 0 semitones and 1.00× speed, the engine uses the original take and target length. Voice preparation is cached separately from these parameters. `identity` and `fake` accept and ignore the parameters.

**Presets** (`infer/engines/seed_vc/presets.py`; one model, see [ADR 0002](decisions/0002-seed-vc-vendored-gpl.md)):

| Preset | Checkpoint | diffusion_steps | cfg_rate | Measured, 10 s take (engine only) | Peak VRAM | Budget used by the gpu test |
|---|---|---|---|---|---|---|
| LIGHT | `seed-uvit-whisper-small-wavenet` + BigVGAN 22 kHz | 10 | 0.7 (try 0.0 as a speed-up; keep if quality holds) | 1.36 s ✅ | 1.45 GiB ✅ | release → first clip sample ≤ 1.5 s |
| QUALITY | same | 30 | 0.7 | 2.76 s ✅ | 1.45 GiB ✅ | ≤ 3.0 s |

The engine selection is `settings.engine`, a hidden field defaulting to `"seed_vc"`. The CLI `--engine` is a dev override only. Switching engines: the worker unloads, then loads; a contract test checks the order.
The 10 s latency budgets apply at preset defaults. Increasing Steps or lengthening the clip can take longer.

---

## 5. Data

| Data | Where | Writer | Lifetime |
|---|---|---|---|
| Settings | `data\settings.json` | `storage.settings` via `storage.atomic` | until uninstall with "Keep" unticked |
| Voice library | `data\voices\v_<id>\{voice.json, reference.wav}` | `storage.voices` | until Remove, or uninstall with "Keep" unticked (I5) |
| Speaker features | memory, per voice | `infer.worker` | process lifetime |
| Takes, cloned clips | memory; zero-filled after playback or cancel (I3) | `audio`, `infer` | one take |
| Logs | `data\logs\app.log` (3 × 1 MB, rotating), `fault.log`, `doctor.txt` | `diag` | rotating |
| Weights | `models\*.safetensors` (read-only) | installer | version lifetime |

**settings.json (schema v3; v1 had no `headphones` (`SETTINGS_MIGRATIONS[1]`), v2 had no `tuning` (`SETTINGS_MIGRATIONS[2]`)):**
```json
{"schema_version": 3,
 "real_mic": {"name": "Microphone (FDUCE SL40 Audio Device)", "host_api": "Windows WASAPI"},
 "hotkey": {"vks": [120]}, "preset": "light",
 "gain": {"virtual_mic": 1.0, "headphones": 0.8},
 "voice_id": "v_3f9a1c2e7b41", "sounds": true, "engine": "seed_vc",
 "headphones": null,
 "tuning": {"v_3f9a1c2e7b41": {"similarity": 0.8, "steps": null, "pitch_semitones": -2.0, "speed": null, "effects_enabled": true}}}
```
- Devices are identified by name plus host API, because PortAudio indices change between runs.
- `tuning` maps voice IDs to overrides for `similarity` (0.30–1.00), `steps` (5–40), `pitch_semitones` (−12 to +12) and `speed` (0.70–1.30). `null` uses the default. `effects_enabled=false` keeps the overrides and uses neutral pitch (0.0) and speed (1.0). Validation clamps out-of-range values, replaces invalid values with `null`, drops malformed IDs and omits neutral entries. Slider edits snap to ticks. An in-range saved decimal between ticks keeps its value and the thumb sits on the nearest tick. A temporarily missing or unreadable voice keeps its tuning. A successful, confirmed Remove forgets its tuning and clears the selection if it was selected. See [ADR 0008](decisions/0008-per-voice-tuning.md).
- A missing device shows in the status line; the virtual mic stays silent.
- `headphones` is `{name, host_api}` or `null` = "System default" (follows the Windows default output). A named output that disappears plays on the System default with a notice (the saved name is kept).
- Adding a voice runs `VoiceLibrary.add` on the App's `voice-add` thread (THREAD001). `storage.decode` runs `python -I -m trace_vc.tools.decode_clip` with PyAV and soxr and takes up to 30 s of mono audio at 24 kHz. An energy VAD (`Policy.vad_*`) requires 5 s of speech. The controller reports "Adding voice…" and keeps handling hotkey events. It selects and saves the new voice on `VoiceAdded` or displays the error from `VoiceAddFailed`. On decode timeout or App shutdown, the voice-add thread terminates and reaps its child process. Shutdown cancels voice addition before waiting for the app threads within a shared five-second deadline.
- With a real engine and no selected voice, the controller refuses the conversion, zero-fills the take, and posts `ConversionFailed(verbatim=True)` with "Add a voice first". The gate reopens by the usual session rule.

**Voice identity:** `voice_id = "v_" + 12 hex` (regex-validated; never user-supplied). The name is for display only: 1–40 characters, unique ignoring case. `voice.json` holds `{schema_version, id, name, created_utc, source_ext, duration_s, sample_rate, sha256}`; `reference.wav` is the cleaned clip (`core/reference.py`: rumble removed, silences shortened, best 15 s kept, leveled, faded), PCM16 mono, ≤ 15 s. Paths are resolved and must stay under `voices\`. JSON files are capped at 64 KB.

**Invariants and enforcement:**

| Invariant | Enforced at runtime by | Proven by |
|---|---|---|
| I1 No leak | The hotkey thread calls `gate.close()` *before* it posts KeyDown. The gate drains the ring on every callback while not in PASSTHROUGH. `RealMicTap` writes to the ring only in PASSTHROUGH. Only `Session` emits `OpenGate`, and only on → IDLE with the key physically up and the queue empty. **Press-generation protocol** ([ADR 0007](decisions/0007-press-generation-gate.md)): `gate.close()` returns a generation; the controller notes it on the audio engine before `session.handle(KeyDown)`; an open passes only while its token equals the newest generation | Session table test; hypothesis property test, single-threaded and threaded; gpu end-to-end; hw press-edge test (§8) |
| I2 One writer | The virtual-mic stream callback is hard-wired to `VirtualMicGate.render`. `CueSound` is not a `ClonedClip` (mypy) | LEAK001, mypy |
| I3 Nothing kept | Buffers zero-filled after use. Audio writes only in `storage.voices` | PRIV001; test: run a take with `%TEMP%` and `data\` watched, no new audio files |
| I4 Offline | Env vars + socket guard | NET001; stage smoke under the guard; network-disabled run (R4) |
| I5 Voices kept | Removal only via `VoiceLibrary.remove` after UI confirmation. A broken voice is listed as "(broken)", never deleted | Unit tests; INSTALL001; installer test |
| I6 Full exit | All threads via `app.threads.spawn`. Shutdown: flush settings → stop listener → stop worker → close streams → unload model → join with timeouts; `os._exit` fallback is logged | Subprocess exit test (the fallback fails the test); gpu VRAM-freed variant |
| I7 No keystroke capture | The listener compares the vk against the chord set and drops everything else before any other work; nothing is logged | PRIV002; random-keys test |
| I8 One folder | All paths come from `storage.paths` | PATH001 |
| Single instance | Named mutex `Local\TraceVoiceCloner.Instance`; a second launch focuses the existing window | hw test |
| Atomic writes | tmp + flush + fsync + `os.replace`; a voice is added via `.tmp-<id>\` then rename; leftovers swept at startup | WRITE001; crash-injection test |

**Migrations and recovery:**
- `SETTINGS_MIGRATIONS[n]` maps version n to n+1 (the same pattern for voices). Before any migration, `data\` is copied to `data\_backup\<from>-<utc>\`, keeping the last 2.
- Corrupt or invalid settings → renamed to `settings.json.bak-<utc>`, defaults load, and one notice is shown.
- A newer schema version (downgrade) → defaults in memory, never written this session, with a notice.
- Migration fixtures assert that every old value is preserved and new keys get their defaults.
- G5 SCHEMA001 blocks a shape change that has no version bump, migration and fixture.
- `--reset-settings` moves the settings aside. No flag ever touches voices.

---

## 6. Reference workflow: hold → speak → release

**Threads:**
- **T-ui:** the Tk main loop.
- **T-ctl:** the controller; `queue.get(timeout=0.05)` plus a tick driven by the `Clock` port.
- **T-key:** the Raw Input hidden window plus its message loop.
- **T-mic, T-vm, T-hp:** PortAudio callbacks for the real mic, the virtual mic and the headphones (48 kHz, 480-frame blocks).
- **T-inf:** the inference worker.

**Session states:**
- `LOADING`
- `IDLE` (gate open)
- `RECORDING`
- `RECORDING_OVER_CLIP` (a clip plays while a new take records)
- `CONVERTING`
- `CONVERTING_OVER_CLIP`
- `PLAYING` (clip, plus at most one queued clip)
- `HELD_SILENT` (playback ended, key still down)
- `MIC_LOST`
- `FATAL`

`key_down` is a separate boolean fed by edges and the watchdog. The exhaustive table test covers every (state, event) pair.

| # | Thread | File | What happens |
|---|---|---|---|
| 0 | T-mic → T-vm | `audio/rt/mic.py` → `ring.py` → `gate.py` | **Idle passthrough.** Mic blocks go into the ring; the gate copies them out. Drift policy: on underrun output zeros; above the high-water mark drop the oldest. |
| 1 | T-key | `hotkey/rawinput.py` | WM_INPUT arrives. Keys outside the chord are dropped immediately. `ChordTracker.feed` returns a Down edge (auto-repeat filtered). Then **`gate.close()`** (one store), then `events.put_nowait(KeyDown(t))`. `gate.close()` returns the **press generation** that rides with KeyDown (ADR 0007). Raw Input is read-only, so the key still reaches the game. |
| 2 | T-vm | `gate.render` | The next callback (≤ 10 ms) sees the gate closed: it writes zeros, or the current clip, and drains the ring. |
| 3 | T-ctl | `session.handle(KeyDown)` | IDLE → RECORDING. PLAYING → RECORDING_OVER_CLIP. CONVERTING* → ignored + `Cue(BUSY)`. Effects include `ArmRecorder`, `Cue(TICK)` (if Sounds is on) and `Status`. |
| 4 | T-mic | `rt/mic.py` | While armed, blocks are copied into the preallocated 30 s take buffer (slice copies, no allocation). |
| 5 | T-ctl | tick | Watchdog: `is_physically_down` false on 2 ticks → synthetic KeyUp. From 25 s, `Cue(WARN, rate=f(t))` with accelerating ticks. At 30 s, `CapReached` → `EndTake` + `SubmitConversion`, while `key_down` stays true. |
| 6 | T-key | `rawinput.py` | Up edge → `events.put_nowait(KeyUp(t))`. **It never opens the gate.** |
| 7 | T-ctl | `session.handle(KeyUp)` | Hold < 0.3 s → discard (and → IDLE if nothing is playing). Otherwise → CONVERTING / CONVERTING_OVER_CLIP. `audio.end_take()` copies `buffer[:n]` into a `Take` and zero-fills the buffer. The controller freezes the effective tuning in the `ConversionJob` and submits it. |
| 8 | T-inf | `infer/worker.py` → `engines/seed_vc/engine.py` | soxr 48k → 22.05k, convert with cached voice features and the job's tuning, soxr → 48k, loudness-normalise. Then `ConversionDone(clip)` or `ConversionFailed(reason)`. On a CUDA error or OOM, the controller attempts one reload. |
| 9 | T-ctl | `session.handle(ConversionDone)` | `EnqueueClip` → `gate.enqueue_clip(clip × mic_gain)` and `headphones.play_clip(clip × hp_gain)`. A clip queued behind a playing one starts when the first ends. |
| 10 | T-vm / T-hp | `gate.render`, `HeadphoneMixer.render` | Clip slices are copied into `outdata` (`np.multiply(..., out=)`), the ring keeps draining, and `clip_done` is set at the end. |
| 11 | T-ctl | tick → `PlaybackDone` | Queue empty: `key_down` → HELD_SILENT; else → IDLE with **`OpenGate`** (honoured only while its press generation is still the newest). Clip buffers are zero-filled. |
| 12 | T-ui | `ui/window.py` `after(30)` | Drains `UiBridge` and updates the status and the selected voice's tuning. Tuning controls stay disabled until the latest voice selection is acknowledged and its tuning arrives. A tuning drag updates its label locally. Releasing a changed slider queues one voice-specific command. The controller saves settings through the store and posts a tuning update. |

**Failure branches:**
- `ConversionFailed` → status error. The gate stays closed until the → IDLE rules are met. The take is never played as the real voice.
- `MicLost` → gate silent; retry every 2 s.
- A process crash → the streams die, and VB-Cable outputs silence.

---

## 7. Directory tree (planned)

```
Trace-Voice-Cloner/
├─ AGENTS.md  CLAUDE.md  README.md  PRODUCT.md  GLOSSARY.md  LICENSE (GPL-3.0)  DEPENDENCIES.md
├─ pyproject.toml  uv.lock  assets.lock.toml  .editorconfig  .gitignore
├─ docs/  design.md  open-questions.md  dev-cleanup.md  RULES.md  MAINTAINING.md  decisions/
├─ src/trace_vc/
│  ├─ __main__.py
│  ├─ core/     roles.py types.py settings.py policy.py session.py chord.py ports.py errors.py
│  ├─ audio/    engine.py devices.py backend.py cues.py   rt/ gate.py mic.py headphones.py ring.py marker.py
│  ├─ hotkey/   rawinput.py winapi.py
│  ├─ infer/    worker.py gpu.py   engines/ base.py fake.py   seed_vc/ engine.py presets.py loader.py
│  ├─ storage/  paths.py settings.py voices.py decode.py atomic.py migrations.py
│  ├─ ui/       window.py bridge.py hotkey_dialog.py
│  ├─ diag/     log.py doctor.py offline.py
│  ├─ app/      main.py controller.py threads.py single_instance.py wiring.py
│  └─ tools/    has_cable.py decode_clip.py
├─ third_party/seed_vc/   vendored @51383ef subset + LICENSE + VENDORED.md (per-file sha256 + patch table)
├─ third_party/dac_nn/    quantize.py layers.py (MIT) + VENDORED.md
├─ models/manifest.toml   per file: path, sha256, bytes, licence, source URL
├─ packaging/  installer.iss  uninstall_page.iss  prune.toml
├─ scripts/    check.py  build.py build.ps1  fetch_assets.py  gen_third_party.py  update_schema_snapshot.py
│              checks/ rt_rules.py names.py writes.py net.py privacy.py paths.py deps.py install_iss.py effects.py threads.py vendor.py schema_snapshot.py
└─ tests/
   ├─ conftest.py   fakes/ backend.py keyboard.py clock.py wav_mic.py
   ├─ unit/ storage/ audio/ system/ contract/ gpu/ hw/ installer/ structure/
   └─ fixtures/ audio/ settings/ voices/
gitignored: .venv/ .cache/ (uv, python, hf, torch, cuda, mypy, hypothesis) .models/ .devdata/ build/ dist/ .scratch/
```
**Where a new feature goes:**
- **New behaviour on a key press:** an event or effect in `core/session.py`, a row in `tests/unit/test_session_table.py`, and a handler in `app/controller.py` (G9 forces the last).
- **New setting:** `core/settings.py`, a migration and a fixture (G5), then a widget in `ui/window.py`.
- **New engine:** `infer/engines/<name>/` with `@register`, `presets.py`, `third_party/<name>/` with `VENDORED.md`, manifest entries, plus the contract and gpu tests (parametrised automatically).
- **New cue:** `CueKind` in `core/types.py`, then `audio/cues.py`.
- **Live mode (later):** new session states plus `audio/rt/stream_convert.py`, probably with inference moved to a separate process.

---

## 8. Verification

**Fakes exist only at true external boundaries:**
- `FakeBackend` (sound devices): `step(n)` drives the real `RealMicTap`, `VirtualMicGate` and `HeadphoneMixer` callbacks and records what each role receives.
- `FakeKeyboard`: calls the real Raw Input handler with (vk, down) pairs.
- `FakeEngine` / `identity` (GPU model): knobs `delay_s`, `fail_with`, `oom`.
- `FakeClock`: advanced by `FakeBackend.step`.
- `WavMic`: a WAV file played into the **real** mic callback for hw tests. The Steam Streaming devices do not loop audio (spike), so they can't be used.

**Tests by level:**

| Level | Interface | Covers |
|---|---|---|
| unit | `Session.handle` | Exhaustive state × event table (missing rows fail the test); acceptance 4, 5, 7 logic |
| unit | `ChordTracker`, `Ring`, `Policy`, `Settings.validate` | Auto-repeat and combos; drift; clamps |
| audio | `AudioEngine` + rt on `FakeBackend` | **No-leak property** (hypothesis: random interleavings of down/up/cap/done/failed/mic-lost/queue, marker value on the mic); a **threaded** variant (real listener-handler thread vs callback thread, free-running clock); rt timing p99 < 0.5 ms and zero allocations |
| storage | real files under `tmp_path` | Acceptance 8, 9, 10, 17; crash injection on `os.replace`; migration fixtures preserve values; backups |
| system | `app.wiring.build(fakes)` with a headless UI | Acceptance 2 (fake timing), 4, 5, 6, 7, 14, 15, 16; busy press; queue; deferred re-open; voice remove (cancel, active, during playback); subprocess exit test (acceptance 11) |
| contract | `VoiceConverter` | Every registered engine: finite, non-empty, declared rate, duration ±10 %, `load_count == 1`, unload before load on switch |
| gpu (`-m gpu`) | real Seed-VC | Per-preset budgets; VRAM ≤ 2 GiB; **end to end**: KeyUp → first non-silent gate sample ≤ budget; offline convert under the guard; a forced OOM followed by a successful take; VRAM freed after exit |
| hw (`-m hw`, **built and green on the owner PC, slice 1**) | real VB-Cable | WavMic → gate → CABLE Input → captured from CABLE Output: passthrough: our added latency ≤ 10 ms over the bare route, end-to-end recorded (acceptance 1); **press-edge leak window** measured from press + output latency (acceptance 3); killed mid-hold → silence (12); single instance. Skips with the reason "VB-Cable not installed" |
| installer (`-m installer`, owner PC) | real setup exe, silent to a temp `/DIR` | Fresh install; upgrade keeps 3 voices (9); uninstall with and without Keep (13); VB-Cable already present |
| structure | the source tree | Every check in §9 plus rule tests |

**Commands:**
- **Focused loop:** `uv run --frozen pytest tests/unit tests/audio -x -q`, or `-k <name>`.
- **`check`:** format, lint, mypy strict, import contracts, `scripts/checks/*`, then `pytest -m "not gpu and not hw and not installer"`.
- **`verify`:** `check`, then `pytest -m gpu` and `pytest -m hw` in separate processes (real-audio timing tests flake when run after torch in the same process), then the stage smoke. A failed hw test is retried once, alone; a pass on retry is printed as `FLAKY` and not hidden. It **fails if any hw test was skipped**. `verify --release` adds the installer tests and `pip-audit` (advisory).

**Walking skeleton (milestone 1), in two tiers:**
- **Tier A (always):**
  - The Tk window shows the status.
  - The real mic passes through to the virtual mic.
  - Holding the hotkey closes the gate and records; release → `identity` engine → playback on both outputs.
  - Settings persist.
  - All fakes-based tests pass, and the app launches from the PBS runtime with the documented command.
- **Tier B (after the owner installs VB-Cable):** the hw tests pass on the real cable. **Status 2026-12-04: green** (acceptance 1 is an xfail with the measured 85-105 ms, see 11.2).

---

## 9. Guardrails

Each check prints `ID file:line message → docs/RULES.md#ID`.

| ID | Mistake it prevents | Check |
|---|---|---|
| G1 LAYER | UI → audio, storage → infer, torch in core | import-linter: layers, independence, forbidden |
| LEAK001 | A second writer to the virtual mic, or a cue into the gate | AST: stream opening and the "CABLE " strings appear only in `audio/backend.py`, `audio/engine.py`, `core/roles.py`; `_open_virtual_mic` takes a `VirtualMicGate`; mypy `CueSound` ≠ `ClonedClip` |
| LEAK002 | Opening the gate from the wrong place | AST: `gate.open()` only in the controller's `OpenGate` handler |
| LEAK003 | Moving `close()` off the fast path | AST: `gate.close()` must occur in `hotkey/rawinput.py`'s edge handler *before* `events.put_nowait` |
| RT001–RT006 | Blocking or allocating in callbacks | import-linter forbids logging, threading, queue, time and torch in `audio.rt`; AST denylist in `@rt_callback` bodies (with, print, open, sleep, acquire, put, log*, np allocators, astype, concatenate); every stream callback carries the marker; timing test |
| NAME001/002 | Bare `mic`, `output`, `device`, `input` names | AST over identifiers; allowed: `real_mic`, `virtual_mic`, `headphones`, `take`, `target_voice` (`indata`/`outdata` whitelisted) |
| SCHEMA001 | Shape change without a migration | Schema snapshot plus a migration and fixture for every version |
| PRIV001 | Audio written to disk or logged | AST: `wave.open(...,"wb")`, `np.save*`, `torch.save`, `pickle.dump` only in `storage/voices.py`; `log.event` rejects arrays, tensors, bytes and long strings |
| PRIV002 | Logging keystrokes | AST: no logging calls in `hotkey/` except `log.event("hotkey_set", name=…)` |
| WRITE001 | Non-atomic writes | AST: write-mode `open`, `write_text`, `write_bytes`, `json.dump`, `shutil.rmtree` only in `storage/atomic.py` |
| PATH001 | Writing outside the install folder | AST/grep: `APPDATA`, `LOCALAPPDATA`, `Program Files`, `expanduser`, `tempfile` only in `storage/paths.py` (`tempfile` banned) |
| NET001 | Hidden network use | import-linter bans `requests`, `urllib.request`, `httpx`, `socket` in `trace_vc` and `third_party`; AST flags `hf_hub_download`, `snapshot_download`, and `from_pretrained(` without `local_files_only=True` |
| PICKLE001 | Unsafe weight loading | AST: `torch.load` (any form), `pickle.load(s)` and `dill` banned in `src/` and `third_party/`; the runtime loads only safetensors |
| DEP001 | Unvetted dependencies | `uv export` names ⊆ the `DEPENDENCIES.md` allowlist; the message says "new dependency = owner approval + vetting row" |
| EFFECT001 | An effect without a handler | `set(Effect subclasses) == set(EFFECT_HANDLERS)` |
| THREAD001 | Stray threads, or Tk touched from other threads | `threading.Thread(` only in `app/threads.py`; ui imported only by app |
| MODEL001 | The model loaded twice or in the wrong place | Engines only via `base.create`; contract `load_count == 1` |
| VENDOR001 | Untracked edits to vendored code | Per-file sha256 in `third_party/*/VENDORED.md`; any mismatch needs a patch row |
| INSTALL001 | An installer rule deleting `data\` | Parses `installer.iss`; fails if any `[InstallDelete]`/`[UninstallDelete]` entry can match `{app}\data` outside the Keep-guarded code |
| SIZE001 | An installer over the single-exe limit | Build step 9 |
| LICENSE001 | A model or package without a licence record | manifest and `DEPENDENCIES.md` entries each need an SPDX id; `THIRD_PARTY.md` is regenerated |
| types | General misuse | mypy strict, NewTypes `Hz`, `Gain`, `VoiceId`; `DeviceRole` is an enum |

---

## 10. Implementation slices

| # | Slice | Depends on | Done when |
|---|---|---|---|
| 0 | Repo skeleton (`/design-to-repo`): toolchain with in-repo caches, AGENTS.md, every guardrail proven to bite, walking skeleton tier A | — | `check` green; each guardrail has an observed failure; skeleton launches |
| 1 | VB-Cable on the owner's PC (owner present, UAC) + hw tests + spikes R6, R7, R9 | 0 | Tier B green; passthrough latency and press-edge window measured; numbers recorded |
| 2 | Seed-VC engine: vendor the subset, safetensors loader, presets, gpu tests | 0 | `-m gpu` green; budgets met end to end; the owner listens to Light vs Quality on their own clips and confirms the names and defaults |
| 3 | Voice library + decode child process + settings UI + hotkey capture + Open data folder + sounds/warning cues | 0 | Acceptance 6, 8, 10, 14–17 green; **headphones device dropdown (D40)**: first option "System default" (follows the Windows default output), settings schema v1→v2 with `headphones` (name + host_api, or null = system default), SCHEMA001 migration + fixture |
| 4 | Queue + cap auto-play + watchdog, completed against the real engine | 2 | Acceptance 2, 4, 5 green on gpu + hw |
| 5 | Packaging: build.py, installer.iss, uninstall page, stage smoke, size gate | 2, 3 | Installer tests green; Setup.exe < 4.0e9 B; R4 offline proven |

---

## 11. Spike results that shaped this design

| Spike | Command (in `.scratch/spikes/`) | Result |
|---|---|---|
| torch on sm_120 | `torch-sm120`: cu128 install + matmul | 2.11.0+cu128; sm_120 in the arch list; 15.4 TFLOPS fp16 ✅ |
| Devices | `audio/devs.py` | WASAPI sees "Microphone (FDUCE SL40 Audio Device)" and "Headphones (FDUCE SL40 Audio Device)" at 48 kHz ✅ |
| Seed-VC speed and VRAM | `seedvc/bench.py 0 4,10,30` | 10 s take: 4 steps 1.06 s, 10 steps 1.36 s, 30 steps 2.76 s; 1.45 GiB peak; cached load 8.3 s ✅ |
| Seed-VC 44 kHz (rejected for v1) | `seedvc/bench.py 1 10,30` | 10 s take: 2.71 s / 5.23 s; 2.31 GiB; +1.5 GB of weights |
| Dependencies | seedvc run | Needs only DAC `VectorQuantize`/`WNConv1d` (vendored); matplotlib import removed; torchaudio.save needs torchcodec (not used) |
| Keyboard hook under GPU load | `seedvc/hook_under_load.py` | 200/200 events; p99 0.25 ms (the hook was superseded by Raw Input) |
| Raw Input | `hotkey/rawinput.py` | Background down/up received without a hook ✅ |
| Steam loopback | `audio/steam_loop.py` | WDM-KS only; silence; **rejected** as a hw harness |
| Python 3.12, librosa removal, offline, safetensors, size, Raw Input under load | `py312/` | see §11.1 (unattended run, 2026-12-04) |

### 11.1 Unattended spikes (Python 3.12 stack)
Source: `.scratch/spikes/py312/RESULT.md` (includes the package vetting table and `requirements.lock`).
- **S1 Python 3.12.13 stack** ✅: 10 s take: 10 steps 1.39 s, 30 steps 2.58 s, ~1.45 GiB (same as 3.11 within 5 %). Pins: setuptools 84.2.1 (81.0.0 had advisories). Advisories accepted: torch 2.11 CVE-2025-3000 (`torch.jit.script`, never called); transformers 4.46.3 (44, none on our encoder-only/local-weights path) — follow-up: vendor the Whisper encoder to drop transformers + ~5 deps.
- **S2 librosa and scipy removed** ✅: 30-line numpy slaney-mel port + PyAV decode + soxr resample reproduce librosa exactly (diff 0; converted output identical at fixed seed). scipy only reached via a guarded transformers import; hidden → output unchanged. MP3/M4A decode not yet exercised (WAV only).
- **S3 offline** ✅: socket guard + open-audit: zero network attempts, no files outside allowed dirs; explicit local-path loading, output identical. Manifest = 8 files (Seed-VC config + DiT, CAMPPlus, BigVGAN ×2, Whisper ×3).
- **S4 safetensors** ✅: all pickled weights load with `weights_only=True`; fp32 safetensors 1.07 GB (output identical), fp16 0.63 GB (not bit-exact; spectrum ~30× closer to original than seed-to-seed variation). Owner chose fp16 (2026-12-04; was open question 6).
- **S5 size** ✅ (estimate): pruned stage 5.17 GB raw, runs with identical output; LZMA-6 over the whole stage ≈ 2.46e9 B (fp16) / ≈ 2.85e9 B (fp32) vs 4.0e9 budget. CUDA DLLs dominate; pruning them untested.
- **S6 Raw Input under GPU load** ✅: 200/200 events during 14 conversions; p50 0.26 ms, p99 0.47 ms, max 1.51 ms.
- **Footprint lesson:** run `uv python install` with `--no-registry`; set `HF_HOME` before any transformers import.

### 11.2 Not yet run (need packaging, the owner, or a reboot; slice 1 / 5)
- R5 installer size (real ISCC)
- R6 VB-Cable silent install flags and reboot need: detection is done (`has_cable`, `cable_present` agree with Windows); the flags need a reinstall with admin, slice 5 with the owner
- R7 **done (2026-12-04, `.scratch/spikes/r7_hw/RESULT.md`)**: end-to-end passthrough 85-105 ms (almost all WASAPI shared mode + VB-Cable; our tap/ring/gate add under one block), press-edge leak window up to ~16 ms after press + output latency (one block + callback phase), killed mid-hold silent, drift 0 trims in 75 s on the owner's FDUCE mic
- R9 default-output following: **not run**, needs the owner (it changes Windows defaults)
- R10 Tk + pythonw + DPI from the PBS runtime
- Raw Input when an **elevated** window is in front (expected to be blocked; the README covers it)

The < 4 GB installer figure is a **target until R5 runs**. Passthrough: end to end is 85-105 ms on the owner's rig (WASAPI shared + VB-Cable floor); the owner accepted ~100 ms (D38) and acceptance 1 now bounds only what our code adds (≤ 10 ms).

### 11.3 Real Seed-VC on VB-Cable

The slice 4 tests drive the real hotkey handler with a synthetic real mic and an in-memory headphones stream. Acceptance 2 measured 1.373 s from release to captured audio on Light (114 ms cable route) and 2.499 s on Quality (96 ms route). Acceptance 5 measured a contiguous transition at the render callback and a 0 ms gap on the cable. The first take lasts 8 s to leave overlap for recording and converting a second 4 s take during playback.

For v1 the cap test requires the clip to start on the cable by the 35 s hold checkpoint. The 1.5 s Light budget applies to a 10 s take. The test reports capped-take latency for later optimization. It measured 25 accelerating warning cues, first at 24.992 s. The 29.990 s take was submitted at 30.001 s and reached the cable 2.891 s after the cap, including a 99 ms cable route. The key stayed held through playback. The cable was silent for 371 ms between clip completion and the return of passthrough after release. The watchdog submitted its take after two physically-up polls in 123 ms, then restored passthrough after playback.

## Precision (2026-12-04, owner: "use models in half precision")
The Whisper encoder, BigVGAN and DiT weights are fp16 on the GPU. Whisper and BigVGAN run directly in fp16. Explicit fp16 in the DiT scored 0.996546 (Light) and 0.996977 (Quality) against the existing 0.999 saved-output regression, so the DiT keeps fp16 autocast. CAMPPlus and the length regulator stay fp32. Their fp16 candidates fell below the 0.995 floor on Light. At load, the engine prepares a throwaway voice from 3 s of quiet noise, converts a separate 6 s noise signal at both presets, and releases the throwaway voice features.
