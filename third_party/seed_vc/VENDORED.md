# Vendored: Seed-VC inference subset

- Upstream: https://github.com/Plachtaa/seed-vc at commit `51383efd921027683c89e5348211d93ff12ac2a8` (2025-04-20, archived; no package).
- Licence: GPL-3.0 (`LICENSE`, upstream's own). Parts keep their own notices in the file headers: BigVGAN/HiFi-GAN files are MIT (NVIDIA / jik876), `campplus` is Apache-2.0 (3D-Speaker), `encodec.py` is MIT (Meta). The whole is distributed under GPL-3.0.
- Provenance: originals were read with `git show <commit>:<path>` from a clone checked out at that commit (`.scratch/spikes/seedvc`, `git log -1` = the commit above). The `sha256` in the Files table is of that original blob (LF).
- Subset: only the 22.05 kHz `whisper-small-wavenet` path: DiT/CFM, length regulator, WaveNet, mel, CAMPPlus, BigVGAN v2 22 kHz (PyTorch activation, no CUDA kernel). Not vendored: training, f0/RMVPE, hifigan/vocos vocoders, v2 (AR), openvoice, astral quantizer, the gradio apps, `inference.py` (rewritten in `src/trace_vc/infer/engines/seed_vc/`).
- Import layout: the files import each other as `modules.*` and `dac_nn.*`; the engine loader puts `third_party/seed_vc` and `third_party` on `sys.path`.
- Every edit is in the Patches table (VENDOR001 checks both tables). Regenerate with care: the patch rows hold the sha256 after patching.

## Files

| path | sha256 |
|---|---|
| modules/commons.py | 09d1cf334fc7cc9fa62773a184bc2125093241c25a8c1fcb45cbb90f57d8cf2c |
| modules/diffusion_transformer.py | 9c4cefca4240aed9a4dd38919b2b925f5df1f3e21afadb77ca5b3c00b5dcc90f |
| modules/flow_matching.py | a41641065ed7905117778d3093e1ab2915885e10e326cb5d328bfb965712c5c5 |
| modules/length_regulator.py | 7b27440e9b25ea6b77b88910cf45e358e8e76b264acc9108e68ccebbd1bb5dfb |
| modules/wavenet.py | 465b201d20c95b93ccaa8f9966042a9f071d5a45362732f4326d13278e80c2ed |
| modules/encodec.py | 83dc7d439fa150e8cc8ca1bb071b98ca91109b7fbb08a322ad34d8f4c3efd3dc |
| modules/audio.py | 74d065258b7a4ea94fea8469e95710664eda79ef968a49fed63942fe8f738dde |
| modules/campplus/DTDNN.py | a29c0629ba070f33137d37b6ab048b0315fc2595136aaf6d2f785835eda7f884 |
| modules/campplus/layers.py | b9d9ba3c7224a08c5af6190ffbff815d715e6317601e328d19b116e12055167a |
| modules/bigvgan/bigvgan.py | e8d71c23f98112304c1f9a9eab6d5ae851aa786eb2cd97df0ebf9d36ce2800e1 |
| modules/bigvgan/activations.py | 3ba94028aebabfc994bcd746bf9cbe92ecace528434c922c480be6ada182cad6 |
| modules/bigvgan/env.py | 54ae665797fbb20ed3fc9b856be688f6b8a903b0bed8ff7edabff81dd9cdcd33 |
| modules/bigvgan/utils.py | 82217648462eda8b9a2da977eb73f904d627d66f406f9eb70694e4b66146524d |
| modules/bigvgan/alias_free_activation/torch/__init__.py | 2e3138e1052e377ba2e51ea59c7d5d255a519559001757af21dbec4cb9c22471 |
| modules/bigvgan/alias_free_activation/torch/act.py | 0b92766f905251989a160f265f672cf76bce1726f7e1d6df63fa7fc403970219 |
| modules/bigvgan/alias_free_activation/torch/filter.py | acf2257276e617dd3161e53abc0a1582e586a3d2d618a43235c7f83818b4e179 |
| modules/bigvgan/alias_free_activation/torch/resample.py | 2c7d4c3e897a0b49d2028dc738145429d3e11871bb3c15e8f610c63728ef1bf2 |
| modules/tvc_mel.py | eba29fb638204a1a9acafea187b1f0f515be6d61ce1aefebc23d45a31e6b6276 |

## Patches

| path | sha256 | reason |
|---|---|---|
| modules/commons.py | 3ce6ad527404bd2f84af15dd94c63a48b3edaecc09f8560a5f70a495a551be01 | removed load_F0_models, modify_w2v_forward, plot_spectrogram_to_numpy, load_checkpoint (torch.load / transformers / matplotlib; unused at inference; weights are loaded from safetensors by the app) |
| modules/flow_matching.py | c59b998229fa1141d15df8e498245b455fc469bd9e966964d9870462797d9174 | tqdm import and progress bar removed (tqdm is not a dependency) |
| modules/length_regulator.py | 8cc724128b24cbe2b56fc02ad83895539c841b5619598d9d314e53ff4b27b928 | import path of the vendored DAC quantizer: dac.nn.quantize -> dac_nn.quantize |
| modules/audio.py | ca3b2a798b7b4cdaeed1e01f2f8c92151e6483ddae480885171c6ed70eaeee74 | librosa.filters.mel replaced by modules.tvc_mel.mel_filterbank (bit-identical numpy port); scipy import and load_wav removed |
| modules/bigvgan/bigvgan.py | 5debe6385074389dff67a4031680840ed88f60a6ec050aa57f1096d7b84aba42 | huggingface_hub import, PyTorchModelHubMixin base class and _save_pretrained/_from_pretrained removed (hub downloads, torch.load/save) |
| modules/bigvgan/utils.py | fb615dcaa851d9f93c66689286c33a357a0f330e4aae26028d04a788a1c8bd96 | matplotlib, scipy and meldataset imports removed; plot/checkpoint/save helpers removed (torch.load/save; only init_weights and get_padding are used) |
| modules/tvc_mel.py | eba29fb638204a1a9acafea187b1f0f515be6d61ce1aefebc23d45a31e6b6276 | NEW FILE (no upstream original; its row in Files is its own hash): numpy port of librosa.filters.mel, from spike S2 `tvc_audio.py` |
