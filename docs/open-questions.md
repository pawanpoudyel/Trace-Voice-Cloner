# Open questions

Settled decisions live in the design docs and `.scratch/design/ledger.md`. These are the items deliberately left to be settled later.

| # | Question | Affects | How it will be settled | When | Blocker? |
|---|---|---|---|---|---|
| 1 | Are "Light" (10 steps) and "Quality" (30 steps) audibly different on the owner's own voice and clips, and are the names/defaults right? | Slice 2, `presets.py` | Owner listens to both presets on 3 of their own lines with 2 target voices | End of slice 2 | No |
| 2 | Is idle passthrough ≤ 50 ms and is the press-edge leak window acceptable on the real cable? | Slice 1, acceptance 1 and 3 | hw tests + spike R7 after the owner installs VB-Cable | Slice 1 (owner present for the admin prompt) | Blocks tier-B skeleton only |
| 3 | Does the installer fit in one exe (< 4.0e9 bytes)? | Slice 5 | Real ISCC build (R5); fallback options for the owner: fp16-only weights, or Setup.exe + one .bin | Slice 5 | No (fallback exists) |
| 4 | VB-Cable silent-install flags, reboot need, detection | Slice 1 / 5 | Spike R6 on the owner's PC | Slice 1 | No |
| 5 | Does Windows' default output get followed without extra code? | Slice 1, W8 | Spike R9; else add comtypes watcher (pre-approved conditional dependency) | Slice 1 | No |

## Settled since the design

| # | Question | Answer | Who / when |
|---|---|---|---|
| 6 | Ship models as fp16 or fp32 safetensors? | **fp16 (half precision)** for all model weights and inference (0.63 GB; spike S4: not bit-exact, spectrum ~30x closer to the original than seed-to-seed variation). `Policy.model_dtype = "float16"`. | owner, 2026-12-04 |
