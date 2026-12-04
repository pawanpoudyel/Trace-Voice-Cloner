# Vendored: Whisper-small encoder and log-mel extractor (from transformers 4.46.3)

- Upstream: the `transformers==4.46.3` wheel (PyPI, released 2024-11-18; Hugging Face, Apache-2.0). Files read from the installed wheel in `.venv/Lib/site-packages/` before the package was removed; their sha256 equal the hashes in the wheel's `transformers-4.46.3.dist-info/RECORD` (the Files table below).
- Licence: Apache-2.0 (`LICENSE`, the wheel's own). Each file keeps its upstream copyright header. The model weights (openai/whisper-small) are Apache-2.0 too (`models/manifest.toml`).
- Why: transformers carried 44 OSV entries (DEPENDENCIES note A) and dragged in tokenizers, huggingface-hub, regex, requests, jinja2 and more; only the encoder and the feature extractor were used. Owner-approved 2026-12-04.
- Provenance of each file (wheel path -> file here):
  - `transformers/models/whisper/modeling_whisper.py` -> `modeling_whisper.py`
  - `transformers/models/whisper/feature_extraction_whisper.py` -> `feature_extraction_whisper.py`
  - `transformers/audio_utils.py` -> `audio_utils.py`
- Import layout: top-level package `whisper_enc` (folder on `sys.path` = `third_party`, set by the Seed-VC loader).
- Equivalence (recorded 2026-12-04, RTX 5060, fp16, torch 2.11): features and encoder outputs are bit-identical to transformers (max abs diff 0.0) on a 3 s noise clip, the 10 s spike source, the spike target reference and 30 s of noise; the full Seed-VC engine output at seed 0 is bit-identical (LIGHT and QUALITY, correlation 1.0, max diff 0.0). The CPU STFT is kept for that reason (a GPU STFT differs by up to 6e-5 in the features, which fp16 turns into visible diffusion differences).
- Every edit is in the Patches table (VENDOR001 checks both tables); the patch rows hold the sha256 after patching.

## Files

| path | sha256 |
|---|---|
| modeling_whisper.py | 6587bfa49a9f1214e6d6de1b27d23f0c9e9f79c157f90970ea398441bd01ac09 |
| feature_extraction_whisper.py | 92a7d57aa3791e834e8efc12455ae49f044c6c19a1152d8521ffed08e139e2d8 |
| audio_utils.py | e4b5ee29dc3c56363f81096af3a76f112ecdaac0f9c1be9aa3125fc3913321df |

## Patches

| path | sha256 | reason |
|---|---|---|
| modeling_whisper.py | 218d4a51174550d43cb53e88a0141c05ae79aaa68de04b28eb189f94a8317861 | Cut to the encoder path. Removed: decoder, WhisperModel/ForConditionalGeneration/ForCausalLM/ForAudioClassification, generation mixin, caches, attention masks and SpecAugment helpers, eager and flash-attention classes (SDPA kept: what from_pretrained picks), dropout/layerdrop/training branches, head masks, hidden-state and attention outputs, gradient checkpointing, PreTrainedModel/init/config machinery. WhisperConfig replaced by the 6-field dataclass WhisperEncoderConfig read from config.json. forward takes only input_features and returns the last hidden state. The fp16 clamp in the layer is kept. Parameter names are unchanged, so the safetensors load strict. |
| feature_extraction_whisper.py | 202238834863e5a4f34ad2a8b5e18ac1fa99494ebf51dc0ab4687adc147e5592 | Cut to the torch STFT path. Removed: SequenceFeatureExtractor/BatchFeature base, the numpy STFT path, batching, attention-mask and normalisation options, padding machinery (replaced by a plain zero-pad/truncate to 30 s), logging and the transformers imports. The constructor reads feature_size, n_fft, hop_length, chunk_length and sampling_rate from preprocessor_config.json (its stored mel_filters are ignored, as upstream effectively does); the filters come from audio_utils.mel_filter_bank. |
| audio_utils.py | a178571bd8866411353b332f6869eaa3cd8f32c2b2dd6700dedcef99a73dc830 | Cut to the slaney mel filter bank (pure numpy). Removed: htk/kaldi scales, octave/chroma, window_function, spectrogram, power/amplitude to dB, and the other helpers; mel_filter_bank takes no norm/scale arguments (slaney only, which Whisper uses). The arithmetic is unchanged. |
