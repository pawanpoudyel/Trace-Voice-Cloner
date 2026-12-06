"""`SeedVcEngine`: zero-shot voice conversion with the vendored Seed-VC 22 kHz whisper-small-wavenet model.

`prepare_voice` caches the per-voice features (style vector, reference mel, prompt condition) on the GPU;
`convert` runs source features -> length regulator -> diffusion (steps and cfg rate from the request, else the
preset) -> BigVGAN and returns audio at `model_rate` (22.05 kHz). Speed scales the length regulator's target
length; a pitch shift (semitones) is applied to the cloned clip after BigVGAN, at model rate (the model is
f0-free, so shifting the take barely changes the output). The flow follows Seed-VC
`inference.py` at commit 51383ef (chunked with a cross-fade for long takes). Worker thread only; one
conversion at a time.
"""

from __future__ import annotations

import gc
import time
from pathlib import Path
from typing import Any

import numpy as np
import soxr

from trace_vc.core.policy import DEFAULT_POLICY
from trace_vc.core.types import ConversionParams, Hz, Mono, Preset, VoiceId
from trace_vc.infer.engines.base import register
from trace_vc.infer.engines.seed_vc import loader
from trace_vc.infer.engines.seed_vc.presets import SeedVcKnobs, resolve
from trace_vc.infer.pitch import shift_pitch

MODEL_RATE = Hz(22050)
WHISPER_RATE = 16000
MAX_REFERENCE_S = 25
MIN_TAKE_SAMPLES = 2048  # shorter than the mel reflect padding allows; the session drops holds under 0.3 s
OVERLAP_FRAMES = 16
CONTEXT_S = 30  # frames of context the DiT sees: 30 s worth
WHISPER_WINDOW_S = 30
WHISPER_OVERLAP_S = 5
WARM_UP_SECONDS = 6  # typical take length; warm-up runs both presets so kernel setup is paid at load
WARM_UP_REFERENCE_SECONDS = 3


class GpuRequired(RuntimeError):
    """Seed-VC needs the NVIDIA GPU (CUDA); there is no CPU path."""

    user_facing = True  # the worker reports str(exc) as is


def _crossfade(previous: Any, current: Any, overlap: int) -> Any:
    fade_out = np.cos(np.linspace(0, np.pi / 2, overlap)) ** 2
    fade_in = np.cos(np.linspace(np.pi / 2, 0, overlap)) ** 2
    if len(current) < overlap:
        current[:overlap] = (
            current[:overlap] * fade_in[: len(current)] + (previous[-overlap:] * fade_out)[: len(current)]
        )
    else:
        current[:overlap] = current[:overlap] * fade_in + previous[-overlap:] * fade_out
    return current


class _VoiceFeatures:
    """Source-independent conditioning of one target voice, kept on the GPU."""

    def __init__(self, mel: Any, style: Any, prompt_condition: Any) -> None:
        self.mel = mel
        self.style = style
        self.prompt_condition = prompt_condition


class SeedVcEngine:
    name = "seed_vc"

    def __init__(
        self, models_dir: Path, model_dtype: str | None = None, seed: int | None = None, warm_up: bool = True
    ) -> None:
        self._models_dir = models_dir
        self._dtype_name = model_dtype or DEFAULT_POLICY.model_dtype
        self._seed = seed
        self._warm_up = warm_up
        self._m: loader.LoadedModels | None = None
        self._voices: dict[VoiceId, _VoiceFeatures] = {}
        self.model_rate = MODEL_RATE
        self.load_count = 0
        self.unload_count = 0
        self.last_load_seconds = 0.0
        self.last_convert_seconds = 0.0

    @property
    def loaded(self) -> bool:
        return self._m is not None

    # ---- lifecycle
    def load(self) -> None:
        if self._m is not None:
            return
        loader.check_models(self._models_dir)
        import torch

        if not torch.cuda.is_available():
            raise GpuRequired("Seed-VC needs an NVIDIA GPU with CUDA; none was found")
        started = time.perf_counter()
        self._m = loader.load_models(self._models_dir, "cuda", self._dtype_name)
        self.load_count += 1
        if self._warm_up:
            self._warm()
        torch.cuda.synchronize()
        self.last_load_seconds = time.perf_counter() - started

    def _warm(self) -> None:
        """Convert ~6 s of noise at both presets so the first real take does not pay for kernel setup."""
        rng = np.random.default_rng(0)
        reference = (0.01 * rng.standard_normal(MODEL_RATE * WARM_UP_REFERENCE_SECONDS)).astype(np.float32)
        take = (0.01 * rng.standard_normal(MODEL_RATE * WARM_UP_SECONDS)).astype(np.float32)
        probe = VoiceId("v_000000000000")
        self.prepare_voice(probe, reference, MODEL_RATE)
        try:
            for preset in Preset:
                self.convert(take, MODEL_RATE, probe, preset)
        finally:
            self._voices.pop(probe, None)

    def unload(self) -> None:
        if self._m is not None:
            self.unload_count += 1
        self._m = None
        self._voices.clear()
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass

    # ---- per voice
    def prepare_voice(self, voice_id: VoiceId, reference: Mono, rate: Hz) -> None:
        import torch
        import torchaudio

        models = self._need_models()
        wave = self._at_model_rate(reference, rate)[: MODEL_RATE * MAX_REFERENCE_S]
        with torch.no_grad():
            ref = torch.from_numpy(wave).unsqueeze(0).float().to("cuda")
            ref_16k = torchaudio.functional.resample(ref, MODEL_RATE, WHISPER_RATE)
            semantic = models.semantic(ref_16k)
            mel = models.mel(ref)
            fbank = torchaudio.compliance.kaldi.fbank(
                ref_16k, num_mel_bins=80, dither=0, sample_frequency=WHISPER_RATE
            )
            fbank = fbank - fbank.mean(dim=0, keepdim=True)
            style = models.campplus(fbank.unsqueeze(0))
            lengths = torch.LongTensor([mel.size(2)]).to("cuda")
            prompt = models.model.length_regulator(semantic, ylens=lengths, n_quantizers=3, f0=None)[0]
        self._voices[voice_id] = _VoiceFeatures(mel, style, prompt)

    # ---- per take
    def convert(
        self, take: Mono, rate: Hz, voice_id: VoiceId, preset: Preset, params: ConversionParams | None = None
    ) -> Mono:
        import torch

        models = self._need_models()
        voice = self._voices.get(voice_id)
        if voice is None:
            raise RuntimeError(f"voice {voice_id} was not prepared")
        wave = self._at_model_rate(take, rate)
        if wave.size < MIN_TAKE_SAMPLES:
            raise ValueError("take is too short to convert")
        knobs = resolve(preset, params)
        if self._seed is not None:
            torch.manual_seed(self._seed)
        started = time.perf_counter()
        try:
            with torch.no_grad():
                out = self._run(models, voice, wave, knobs)
        except torch.OutOfMemoryError:
            gc.collect()
            torch.cuda.empty_cache()
            raise
        if knobs.pitch_semitones != 0.0:
            # on the cloned clip, not the take: the model is f0-free and takes pitch from the reference voice,
            # so shifting the take barely moved the output (measured +1.2 st for -6, +0.15 st for +6)
            unshifted = out
            shifted: Mono | None = None
            try:
                shifted = shift_pitch(unshifted, MODEL_RATE, knobs.pitch_semitones)
            finally:
                # I3: the unshifted clip is voice data too; zero it (also on failure) unless the result is
                # that same memory
                if shifted is None or not np.shares_memory(shifted, unshifted):
                    unshifted[:] = 0.0
            out = shifted
        self.last_convert_seconds = time.perf_counter() - started
        return out

    def _run(
        self, models: loader.LoadedModels, voice: _VoiceFeatures, wave: Mono, knobs: SeedVcKnobs
    ) -> Mono:
        import torch
        import torchaudio

        source = torch.from_numpy(wave).unsqueeze(0).float().to("cuda")
        source_16k = torchaudio.functional.resample(source, MODEL_RATE, WHISPER_RATE)
        semantic = self._semantic_long(models, source_16k)
        mel = models.mel(source)
        # speed: the length regulator interpolates the source features to `lengths` frames, so the output
        # lasts 1 / speed as long: 1.3 = faster = shorter, 0.7 = slower = longer (1.0 keeps the old length)
        frames = mel.size(2) if knobs.speed == 1.0 else max(1, round(mel.size(2) / knobs.speed))
        lengths = torch.LongTensor([frames]).to("cuda")
        cond = models.model.length_regulator(semantic, ylens=lengths, n_quantizers=3, f0=None)[0]

        ref_frames = voice.mel.size(2)
        window = models.sample_rate // models.hop_length * CONTEXT_S - ref_frames
        if window <= OVERLAP_FRAMES:
            raise RuntimeError("reference is too long for the context window")
        overlap_wave = OVERLAP_FRAMES * models.hop_length
        use_half = self._dtype_name == "float16"
        chunks: list[Any] = []
        previous: Any = None
        done = 0
        while done < cond.size(1):
            chunk_cond = cond[:, done : done + window]
            last = done + window >= cond.size(1)
            joined = torch.cat([voice.prompt_condition, chunk_cond], dim=1)
            # Explicit fp16 DiT inputs gave 0.996546 LIGHT / 0.996977 QUALITY against the 0.999 regression.
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=use_half):
                target = models.model.cfm.inference(
                    joined,
                    torch.LongTensor([joined.size(1)]).to("cuda"),
                    voice.mel,
                    voice.style,
                    None,
                    knobs.diffusion_steps,
                    inference_cfg_rate=knobs.cfg_rate,
                )
                target = target[:, :, ref_frames:]
            piece = models.vocoder(target.to(models.dtype)).float().squeeze()[None, :]
            if done == 0:
                if last:
                    chunks.append(piece[0].cpu().numpy())
                    break
                chunks.append(piece[0, :-overlap_wave].cpu().numpy())
                previous = piece[0, -overlap_wave:]
            elif last:
                chunks.append(_crossfade(previous.cpu().numpy(), piece[0].cpu().numpy(), overlap_wave))
                break
            else:
                chunks.append(
                    _crossfade(previous.cpu().numpy(), piece[0, :-overlap_wave].cpu().numpy(), overlap_wave)
                )
                previous = piece[0, -overlap_wave:]
            done += target.size(2) - OVERLAP_FRAMES
        return np.ascontiguousarray(np.concatenate(chunks), dtype=np.float32)

    @staticmethod
    def _semantic_long(models: loader.LoadedModels, wave_16k: Any) -> Any:
        """Whisper features; takes over 30 s go through in overlapping windows (as upstream does)."""
        import torch

        window = WHISPER_RATE * WHISPER_WINDOW_S
        if wave_16k.size(-1) <= window:
            return models.semantic(wave_16k)
        overlap = WHISPER_OVERLAP_S * WHISPER_RATE
        parts: list[Any] = []
        buffer: Any = None
        position = 0
        while position < wave_16k.size(-1):
            if buffer is None:
                chunk = wave_16k[:, position : position + window]
            else:
                chunk = torch.cat([buffer, wave_16k[:, position : position + window - overlap]], dim=-1)
            features = models.semantic(chunk)
            parts.append(features if position == 0 else features[:, 50 * WHISPER_OVERLAP_S :])
            buffer = chunk[:, -overlap:]
            position += window if position == 0 else chunk.size(-1) - overlap
        return torch.cat(parts, dim=1)

    # ---- helpers
    def _need_models(self) -> loader.LoadedModels:
        if self._m is None:
            raise RuntimeError("engine not loaded")
        return self._m

    @staticmethod
    def _at_model_rate(wave: Mono, rate: Hz) -> Mono:
        if int(rate) == int(MODEL_RATE):
            return np.ascontiguousarray(wave, dtype=np.float32)
        return np.ascontiguousarray(soxr.resample(wave, int(rate), int(MODEL_RATE)), dtype=np.float32)


register("seed_vc")(SeedVcEngine)
