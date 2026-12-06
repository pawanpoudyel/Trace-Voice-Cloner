# Open questions

Settled decisions live in the design docs and `.scratch/design/ledger.md`. These are the items deliberately left to be settled later.

| # | Question | Affects | How it will be settled | When | Blocker? |
|---|---|---|---|---|---|
| 1 | Are "Light" (10 steps) and "Quality" (30 steps) audibly different on the owner's own voice and clips, and are the names/defaults right? | Slice 2, `presets.py` | Owner listens to both presets on 3 of their own lines with 2 target voices | End of slice 2 | No |
| 3 | Does the installer fit in one exe (< 4.0e9 bytes)? | Slice 5 | Real ISCC build (R5); fallback options for the owner: fp16-only weights, or Setup.exe + one .bin | Slice 5 | No (fallback exists) |
| 4 | VB-Cable silent-install flags and reboot need (detection is done and works without a reboot) | Slice 5 | Reinstall spike with the owner (admin) | Slice 5 | No |
| 5 | Does Windows' default output get followed without extra code? (spike R9 not run: it changes Windows defaults) | Slice 1, W8 | Owner switches the default output while the app runs; else add comtypes watcher (pre-approved conditional dependency) | Slice 1 / 5 | No |
| 8 | How much does shifting the take change the cloned clip's pitch? | Voice tuning (R1) | Read the Seed-VC GPU test's measured F0 shifts at −6 and +6 semitones. If either direction shifts by less than half the request, move pitch processing after conversion. | GPU verification | Resolved: pitch is applied after conversion (design A10, ADR 0008) |
| 9 | Does the expanded tuning panel fit at 100% and 150% Windows scaling? | Voice tuning (R2) | Open the panel at both scalings and use the controls with the keyboard. | Window verification | Pending layout verification |

## Settled since the design

| # | Question | Answer | Who / when |
|---|---|---|---|
| 6 | Ship models as fp16 or fp32 safetensors? | **fp16 (half precision)** is the default (`Policy.model_dtype = "float16"`). CAMPPlus weights and compute stay fp32. The current DiT uses fp16 weights with autocast. See [precision details](design.md#precision-2026-12-04-owner-use-models-in-half-precision). | owner, 2026-12-04 |
| 2 | Passthrough latency (85-105 ms end to end vs the old 50 ms target) | **Accepted (D38):** ~100 ms is the WASAPI shared + VB-Cable floor; acceptance 1 reworded to "added by our code ≤ 10 ms"; may be improved later. | owner, 2026-12-04 |
| — | Tests and real devices | **D39:** tests use fake devices only (`NullBackend`, `--fake-audio`), except `tests/hw`; enforced by `tests/structure/test_no_real_devices.py`. | owner, 2026-12-04 |
| — | uv config location | `pyproject.toml [tool.uv]` + `scripts/env.*` (all inside the repo; uv 0.11 can't use `uv.toml` here). Anything uv itself writes outside the repo is tracked in dev-cleanup.md. | owner, 2026-12-04 |
| — | Build backend | `uv-build` approved (build-time only). | owner, 2026-12-04 |
| — | transformers' 44 advisories | Resolved 2026-12-04: the Whisper encoder is vendored (`third_party/whisper_enc`) and transformers and 9 more packages are gone. | owner, 2026-12-04 |
| — | `identity` fallback until slice 2 | Fine, no warning in the app. | owner, 2026-12-04 |
| — | Headphones device | **Reversed (D40):** a device dropdown in the window, first option "System default" (follows the Windows default output). Slice 3; settings schema v1→v2 (`headphones` name + host_api, or null), SCHEMA001 migration. | owner, 2026-12-04 |
| — | Offline strictness | App fully offline; the whole `urllib` package stays banned (NET001). | owner, 2026-12-04 |
| — | PortAudio names (`default_input`, `list_devices`) | Exempt from NAME002. | owner, 2026-12-04 |
| — | Line endings / check run time | `.gitattributes` forces LF; full check (~47 s) kept as is. | owner, 2026-12-04 |
| 7 | VB-Cable licence forbids bundling it in our installer | (b): don't bundle; the installer downloads + verifies the official pack when missing; the uninstaller removes VB-Cable if we installed it (no automatic reboot). ADR 0005 amended. | owner, 2026-12-04 |
