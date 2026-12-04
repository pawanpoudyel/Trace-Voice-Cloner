# Trace Voice Cloner

Hold a hotkey, say a line, release. About 1.5 s later your friends hear the same words, timing and emotion in a chosen target voice, through a virtual microphone that Discord and games listen to. You hear it in your headphones too. While the key is held, and while a clip converts or plays, your real voice never reaches the virtual mic.

**Only clone voices you have permission to use.**

## Status

Slice 0 (skeleton, tier A). The window, passthrough, hotkey, gate, recording, settings and diagnostics work with a stand-in `identity` engine: the "converted" clip is your own take. **Real voice conversion (Seed-VC) arrives in slice 2.** Until then, if `settings.json` says `engine = seed_vc`, the app falls back to `identity`, so you would transmit your own voice. The installer, voice add UI and hotkey capture dialog come in later slices. The default hotkey is F9.

## Requirements

Windows 11 x64, an NVIDIA GPU (built for an RTX 5060 8 GB), [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) for the virtual mic. Models run in fp16.

## Dev quick start

From the repo root, source the env script in every shell (it keeps all installs inside the repo):

```
source scripts/env.sh          # bash
. .\scripts\env.ps1            # PowerShell
uv python install 3.12.13 --no-registry --no-bin   # first time only
uv sync --frozen                                    # first time only
uv run --frozen python -m trace_vc --engine identity
uv run --frozen python scripts/check.py             # format, lint, types, import contracts, fast tests
```

Rules for contributors and agents are in [AGENTS.md](AGENTS.md); design in [docs/design.md](docs/design.md); product in [PRODUCT.md](PRODUCT.md); upkeep in [docs/MAINTAINING.md](docs/MAINTAINING.md).

## What's next

Slice 1 needs you present: installing VB-Cable needs an admin prompt, after which the hardware tests (`check.py --verify`) can run. Slice 2 brings Seed-VC; slices 3-5 the voice library UI, hotkey capture and the installer.

## Hotkey, anti-cheat and elevated games

The hotkey uses Windows Raw Input: a read-only notification, no key injection, no hooks into games, no overlays ([ADR 0004](docs/decisions/0004-raw-input-hotkey.md)). The key is not blocked, so the game also sees it; pick an unbound key. If a game runs as administrator, Windows may not deliver keys to this app; run the app as administrator for such games.

## Licence

GPL-3.0 (Seed-VC code and weights are GPL-3.0). See [LICENSE](LICENSE).
