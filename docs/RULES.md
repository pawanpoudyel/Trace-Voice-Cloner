# Guardrail rules

Every finding prints `ID file:line message -> docs/RULES.md#ID`. Each rule below says what mistake it prevents, the rule, how to fix a finding, the sanctioned exceptions, and where it is enforced. Each rule has a test that proves it bites: `tests/structure/test_guardrails_bite.py` (a violation of each rule, injected into a throwaway copy of the source tree, must be reported with exactly that ID). Run everything with `uv run --frozen python scripts/check.py` (after `source scripts/env.sh`); `--fast` skips pytest; `--verify` adds the gpu and hw tests.

## G1
**Prevents:** UI reaching into audio, storage reaching into infer, torch in core. **Rule:** `core` imports only the stdlib and numpy; adapters (`audio`, `hotkey`, `infer`, `storage`, `ui`, `diag`) import `core` only and never each other; only `app` and `tools` import adapters; only `infer` imports torch, only `audio.backend` imports sounddevice, only `ui` imports tkinter, only `hotkey` and `app.single_instance` import ctypes. **Fix:** move the shared type into `core`, or route the call through `app`. **Exceptions:** none. **Enforced:** `.importlinter` contracts named `G1 LAYER: ...` (`lint-imports`).

## LEAK001
**Prevents:** a second writer to the virtual mic, or a cue played into the gate. **Rule:** streams are opened (`open_stream`, `InputStream`, `OutputStream`) only in `audio/backend.py` and `audio/engine.py`; the device names containing `CABLE ` live only in `core/roles.py` (plus those two files); `_open_virtual_mic` in `audio/engine.py` takes a `VirtualMicGate` and binds exactly `<that parameter>.render`. **Fix:** go through `AudioEngine`. **Exceptions:** none. **Enforced:** `scripts/checks/leak.py`; mypy keeps `CueSound` distinct from `ClonedClip`.

## LEAK002
**Prevents:** opening the gate from the wrong place (a leak). **Rule:** `X.open_gate()` and `<gate>.open(...)` are called only from the controller's `_open_gate` effect handler (`app/controller.py`) and from `AudioEngine.open_gate` (`audio/engine.py`), which forwards to the gate. **Fix:** make `Session` emit `OpenGate` instead. **Exceptions:** those two functions. **Enforced:** `scripts/checks/leak.py`.

## LEAK003
**Prevents:** moving `gate.close()` off the fast path so a press leaks the real voice. **Rule:** in `hotkey/rawinput.py`, `HotkeyListener.handle_key`, the `Edge.DOWN` branch calls `gate.close()` before any post to the events queue. **Fix:** put `gate.close()` first in the DOWN branch. **Exceptions:** none. **Enforced:** `scripts/checks/leak.py`.

## RT001
**Prevents:** blocking or allocating imports in realtime code. **Rule:** `trace_vc.audio.rt` imports only numpy and `audio.rt` itself: no `logging`, `threading`, `queue`, `time`, `torch`, `sounddevice`, `tkinter`, and nothing from `core`, `diag`, `storage`, `hotkey`, `infer`, `ui`, `app`, `tools`, `audio.backend/engine/devices/cues`. **Fix:** do the work outside `audio.rt` and hand the callback a preallocated buffer. **Exceptions:** none. **Enforced:** `.importlinter` contract `RT001`.

## RT002
**Prevents:** a callback that can block. **Rule:** inside an `@rt_callback` body: no `with`, `.acquire()`, `.wait()`, `.join()`, `sleep()`, `.put()`, `.put_nowait()`. **Fix:** use the lock-free ring or a plain attribute store. **Exceptions:** none. **Enforced:** `scripts/checks/rt_rules.py`; the timing test.

## RT003
**Prevents:** I/O or logging in a callback. **Rule:** inside an `@rt_callback` body: no `print`, `open`, `input`, and no logging calls (`log.*`, `logging.*`, `.debug/.info/.warning/.error/.event`). **Fix:** set a counter and let the controller log it. **Exceptions:** none. **Enforced:** `scripts/checks/rt_rules.py`.

## RT004
**Prevents:** allocation in a callback. **Rule:** inside an `@rt_callback` body: no numpy allocators (`np.zeros/ones/empty/full/array/asarray/concatenate/stack/arange/...`), no `.astype()`, `.copy()`, `.tolist()`, `.tobytes()`, `.flatten()`, no `list/dict/set/bytes/...()` builtins. **Fix:** preallocate in `__init__` and write with `out=` or slicing. **Exceptions:** none. **Enforced:** `scripts/checks/rt_rules.py`; the zero-allocation timing test.

## RT005
**Prevents:** hidden allocation or import work in a callback. **Rule:** inside an `@rt_callback` body: no comprehensions or generator expressions, no f-strings, no lambdas, no `import`. **Fix:** use a plain loop over preallocated state. **Exceptions:** none. **Enforced:** `scripts/checks/rt_rules.py`.

## RT006
**Prevents:** an unchecked realtime callback. **Rule:** every callback passed to `open_stream(role, endpoint, callback)` resolves to a method tagged `@rt_callback` (`audio/rt/marker.py`); if the check cannot resolve it, it fails. **Fix:** tag the callback and pass the bound method directly. **Exceptions:** the inner `adapter` in `SoundDeviceBackend.open_stream` only forwards to the callback. **Enforced:** `scripts/checks/rt_rules.py`; the name match is by method name.

## NAME001
**Prevents:** ambiguous audio words. **Rule:** no identifier named exactly `mic`, `mics`, `output`, `outputs`, `device`, `devices`, `input`, `inputs` (variables, parameters, functions, classes, assigned attributes, imports). Use `real_mic`, `virtual_mic`, `headphones`, `take`, `target_voice`, `cloned_clip`, `endpoint`. **Fix:** rename. **Exceptions:** keyword names in calls to external APIs (`torch.ones(device="cuda")`) and attribute reads; `indata`/`outdata` are fine. **Enforced:** `scripts/checks/names.py` (scans `src/trace_vc` only).

## NAME002
**Prevents:** names that hide which device role is meant. **Rule:** no identifier ending `_device`, and none ending `_mic` other than `real_mic` / `virtual_mic`. **Fix:** name the role. **Exceptions:** plural `*_devices` (for example `list_devices`) and `default_input` / `default_output` mirror PortAudio vocabulary on the `StreamBackend` protocol. **Enforced:** `scripts/checks/names.py`.

## SCHEMA001
**Prevents:** a settings shape change with no migration. **Rule:** `tests/fixtures/settings/schema_v<N>.json` is a snapshot (fields, types, defaults) of the dataclasses in `core/settings.py` for `SCHEMA_VERSION = N`. A changed shape without a version bump fails; a bump needs a new snapshot, a `SETTINGS_MIGRATIONS[N-1]` entry, and a fixture `tests/fixtures/settings/settings_v<N-1>*.json`. **Fix:** bump `SCHEMA_VERSION`, add the migration and fixture, then run `uv run --frozen python scripts/update_schema_snapshot.py` (it refuses to overwrite a differing snapshot of the same version). **Exceptions:** none. **Enforced:** `scripts/checks/schema_snapshot.py`.

## PRIV001
**Prevents:** audio written to disk. **Rule:** `wave.open(..., "wb")`, `np.save*`, `torch.save`, `pickle.dump`, `.tofile()` appear only in `storage/voices.py`; `log.event` rejects arrays, tensors, bytes and long strings at runtime. **Fix:** go through `VoiceLibrary`. **Exceptions:** `storage/voices.py` (the reference clip). **Enforced:** `scripts/checks/privacy.py`; `tests/unit/test_diag_log.py`.

## PRIV002
**Prevents:** keystroke logging. **Rule:** nothing in `hotkey/` logs or prints, except `log.event("hotkey_set", name=...)`; `logging` is not imported there. **Fix:** delete the log call. **Exceptions:** the single `hotkey_set` event. **Enforced:** `scripts/checks/privacy.py`.

## WRITE001
**Prevents:** non-atomic writes. **Rule:** write-mode `open`, `Path.open(mode)`, `write_text`, `write_bytes`, `json.dump`, `shutil.rmtree/copy*/move`, `os.replace/rename/remove`, `.unlink()`, `.rmdir()`, `os.open`, and file log handlers appear only in `storage/atomic.py`. **Fix:** call `storage.atomic`. **Exceptions:** `diag/log.py` may use `RotatingFileHandler` (app.log) and `os.open` (fault.log for `faulthandler`); neither can be atomic. Audio writes are PRIV001's. **Enforced:** `scripts/checks/writes.py`.

## PATH001
**Prevents:** writing outside the install folder. **Rule:** the strings `APPDATA`, `LOCALAPPDATA`, `Program Files` and the names `expanduser`, `gettempdir` appear only in `storage/paths.py`; `tempfile` is banned everywhere. **Fix:** ask `storage.paths`. **Exceptions:** none. **Enforced:** `scripts/checks/paths.py`.

## NET001
**Prevents:** hidden network use. **Rule:** no import of `requests`, `urllib` (all of it; Import Linter cannot name `urllib.request`), `urllib3`, `httpx`, `aiohttp`, `http`, `ftplib`, `smtplib`, `socket` in `trace_vc`; no `hf_hub_download` / `snapshot_download`; `from_pretrained(...)` needs `local_files_only=True`. **Fix:** load local files. **Exceptions:** `diag/offline.py` imports `socket` (the offline guard must patch it): one `ignore_imports` line in `.importlinter`. **Enforced:** `.importlinter` contract `NET001`; `scripts/checks/net.py` (also scans `third_party/`).

## PICKLE001
**Prevents:** unsafe weight loading. **Rule:** `torch.load` (any form), `pickle.load/loads/Unpickler`, and `dill` are banned in `src/` and `third_party/`; the runtime loads only safetensors. **Fix:** convert at build time (`weights_only=True` happens in the build script, not the app). **Exceptions:** none. **Enforced:** `scripts/checks/net.py`.

## DEP001
**Prevents:** unvetted dependencies. **Rule:** every package in `uv export --frozen --all-groups` has a row in `DEPENDENCIES.md` (column 1); rows with group `build` do not count. **Fix:** new dependency = owner approval + a vetting row. **Exceptions:** none. **Enforced:** `scripts/checks/deps.py` (also run by the build).

## EFFECT001
**Prevents:** an effect nobody handles. **Rule:** `set(Effect subclasses) == set(EFFECT_HANDLERS)`. **Fix:** add the handler in `app/controller.py`. **Exceptions:** none. **Enforced:** `scripts/checks/effects.py` (imports `core.session` and `app.controller` in a child process).

## THREAD001
**Prevents:** stray threads, and Tk touched from other threads. **Rule:** `threading.Thread`, `Timer`, `ThreadPoolExecutor` and Thread subclasses appear only in `app/threads.py`; `tkinter` and `trace_vc.ui` are imported only from `app/` and `ui/`. **Fix:** use `app.threads.spawn`. **Exceptions:** none. **Enforced:** `scripts/checks/threads.py`; the G1 contracts.

## MODEL001
**Prevents:** the model loaded twice or in the wrong place. **Rule:** engine classes (`FakeEngine`, `IdentityEngine`, any `*Engine` class under `infer/engines/`) are constructed only inside `infer/engines/`; everything else calls `base.create(name, ...)`. **Fix:** use the registry. **Exceptions:** tests. **Enforced:** `scripts/checks/models.py`; the contract test `load_count == 1`.

## VENDOR001
**Prevents:** untracked edits to vendored code. **Rule:** every file under `third_party/<name>/` has a row `| path | sha256 |` in the `## Files` table of `VENDORED.md`; a file whose hash differs needs a row with the new hash in the `## Patches` table. **Fix:** record the patch (what and why). **Exceptions:** `LICENSE*` and `VENDORED.md`. **Enforced:** `scripts/checks/vendor.py` (passes vacuously until `third_party/` exists).

## INSTALL001
**Prevents:** an installer rule deleting the owner's voices. **Rule:** no `[InstallDelete]` or `[UninstallDelete]` entry in `packaging/installer.iss` may match `{app}`, `{app}\*` or anything under `{app}\data`. **Fix:** delete `{app}\runtime` and `{app}\models` only; remove `data\` in the Keep-guarded `[Code]` section. **Exceptions:** none. **Enforced:** `scripts/checks/install_iss.py` (passes vacuously until the installer exists, slice 5).

## SIZE001
**Prevents:** an installer over the single-exe limit. **Rule:** `Setup.exe` must be at most 4,000,000,000 bytes. **Fix:** prune the stage. **Exceptions:** none. **Enforced:** build step 9 (slice 5); there is no check yet.

## LICENSE001
**Prevents:** a package or model without a licence record. **Rule:** every `DEPENDENCIES.md` row has a licence; every entry of `models/manifest.toml` has an SPDX `license` id. **Fix:** record it. **Exceptions:** none. **Enforced:** `scripts/checks/licenses.py` (the manifest part is vacuous until `models/manifest.toml` exists).

## ENV001
**Prevents:** a `.venv` built on a Python outside the repo (a hidden install the owner would have to clean up). **Rule:** `.venv/pyvenv.cfg` `home` is inside `.cache/python`. **Fix:** `source scripts/env.sh` (bash) or `. scripts/env.ps1` (PowerShell) from the repo root, then `uv sync --frozen`; never delete `.venv` by hand without asking. **Exceptions:** none. **Enforced:** `scripts/checks/env.py` and `tests/conftest.py` (pytest exits with code 4).
