# Trace Voice Cloner

Hold a hotkey, say a line, release. Your friends hear the same line in a chosen target voice through the virtual microphone. You hear it in your headphones too. At Light defaults, playback starts in about 1.5 s for a 10 s take. While the key is held, and while a clip converts or plays, your real voice never reaches the virtual mic.

> [!WARNING]
> **DO NOT CLONE ANYONE'S VOICE WITHOUT THEIR PERMISSION.**
>
> **FOR EDUCATIONAL PURPOSES ONLY.**
>
> Only use a voice you own or have the speaker's clear permission to use. Do not use this software to impersonate, deceive, defraud, harass or mislead anyone. In many places, using someone's voice without consent breaks the law. You alone are responsible for how you use this software.

## Status

The app runs from the checkout or a portable preview with Seed-VC, a voice library, hotkey capture and a headphones selector. Real VB-Cable tests cover release-to-play, back-to-back clips, the 30 s cap and lost key-up recovery. The Windows installer still needs release verification. The default hotkey is F9.

## Requirements

Windows 11 x64, an NVIDIA GPU (built for an RTX 5060 8 GB), [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) for the virtual mic. Models run in fp16.

## Dev quick start

Run these Git Bash commands from the repo root. Each command loads the repo-local environment before starting uv.

```bash
source scripts/env.sh && uv python install 3.12.13 --no-registry --no-bin  # first time only
source scripts/env.sh && uv sync --frozen  # first time only
source scripts/env.sh && uv run --frozen python scripts/fetch_assets.py  # first time for Seed-VC
source scripts/env.sh && uv run --frozen python -m trace_vc
source scripts/env.sh && uv run --frozen python scripts/check.py
```

In Discord, select **CABLE Output** as the input. In Trace Voice Cloner, choose your real mic and headphones, then add and select a target voice. Hold F9, speak, and release to play the cloned clip.

For a self-contained copy, see [Portable preview](docs/MAINTAINING.md#portable-preview).

See the [product spec](PRODUCT.md), [design](docs/design.md), [contributor rules](AGENTS.md) and [maintenance guide](docs/MAINTAINING.md).

## Tune a target voice

Select a voice and expand **Voice tuning** below **Quality**. Your changes are saved for that voice and apply when the next take is submitted for conversion.

- **Similarity** controls how strongly the cloned clip follows the target voice. Both presets start at 0.70.
- **Steps** sets the number of diffusion steps. Light starts at 10 and Quality at 30. Higher settings take longer to convert.
- **Pitch** shifts the cloned voice up or down in semitones after conversion, keeping your delivery. Large shifts can sound robotic.
- **Speed** changes playback length. Above 1.00× is faster and shorter. Below 1.00× is slower and longer.

Turn off **Use pitch and speed** to hear the next take at neutral pitch and speed while keeping those settings for later. Similarity and Steps still apply. **Reset defaults** clears the four overrides for the selected voice and keeps the checkbox as set.

## Hotkey, anti-cheat and elevated games

The hotkey uses Windows Raw Input: a read-only notification, no key injection, no hooks into games, no overlays ([ADR 0004](docs/decisions/0004-raw-input-hotkey.md)). The key is not blocked, so the game also sees it; pick an unbound key. If a game runs as administrator, Windows may not deliver keys to this app; run the app as administrator for such games.

## Licence

GPL-3.0 (Seed-VC code and weights are GPL-3.0). See [LICENSE](LICENSE).
