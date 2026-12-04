# Vendored: DAC nn layers (Descript Audio Codec)

- Upstream: https://github.com/descriptinc/descript-audio-codec, files `dac/nn/layers.py` and `dac/nn/quantize.py`, as on `main` at commit `c7cfc5d2647e26471dc394f95846a0830e7bec34` (fetched 2026-12-04; byte-identical to the copy the Seed-VC spike used).
- Licence: MIT (`LICENSE`, upstream's). Used for `VectorQuantize` and `WNConv1d` by `third_party/seed_vc/modules/length_regulator.py`; replaces the `descript-audio-codec` package and its ~20 transitive dependencies.
- The sha256 in Files is of the upstream blob.

## Files

| path | sha256 |
|---|---|
| layers.py | ec2649649d787b166a138d5ad9dcd585aeabbcd93670771b30cbbbab731c4b63 |
| quantize.py | e2dc61f32f6123aa48a0aeb934a0d9a41ea29a5eae8db28119c791885c9f1b07 |

## Patches

| path | sha256 | reason |
|---|---|---|
| quantize.py | a367147ce0057e8681a25ee35c196254d647bbf5c752c220ce3c3c8926bb122d | import path `dac.nn.layers` -> `dac_nn.layers` (this folder is the package `dac_nn`) |
