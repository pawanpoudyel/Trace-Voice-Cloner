# 0002 — Seed-VC, vendored inference subset, one model with a steps knob; app is GPL-3.0

Status: accepted (owner, 2026-12-04)

Voice conversion uses Seed-VC (zero-shot, speech-to-speech) at commit 51383ef, copied into `third_party/seed_vc/` with every local edit listed in `VENDORED.md`; the upstream repo is archived and has no package. Measured on the RTX 5060: the 22 kHz whisper-small-wavenet model converts a 10 s take in 1.36 s at 10 steps (Light) and 2.76 s at 30 steps (Quality) with 1.45 GiB VRAM, so both presets share one model and differ only in diffusion steps. Seed-VC code and weights are GPL-3.0, so the app is GPL-3.0 — acceptable for personal use (owner confirmed).

**Considered:** STT + TTS (slower, loses the owner's delivery — owner chose voice conversion); MeanVC2 (Apache-2.0, 18M params, 16 kHz output, no Windows evidence) — kept as the documented swap behind `VoiceConverter`; 44 kHz f0 model as a "Max" preset (2x slower, +1.5 GB installer — excluded from v1); RVC (needs per-voice training).
**Consequences:** upstream fixes never arrive; we own the vendored code. Its HuggingFace auto-downloads are patched out; weights ship as safetensors.
