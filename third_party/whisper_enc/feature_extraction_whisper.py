# coding=utf-8
# Copyright 2022 The HuggingFace Inc. team.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Whisper log-mel features, cut from transformers 4.46.3 models/whisper/feature_extraction_whisper.py.

Kept: the zero-pad/truncate to 30 s and `_torch_extract_fbank_features` (torch STFT). Removed: the numpy STFT
path, batching, padding/normalising machinery, BatchFeature, mel_filter_bank (the filters come from the
same-directory audio_utils.py). See VENDORED.md.
"""

import json
from pathlib import Path

import torch

from whisper_enc.audio_utils import mel_filter_bank


class WhisperFeatureExtractor:
    def __init__(self, feature_size=80, n_fft=400, hop_length=160, chunk_length=30, sampling_rate=16000):
        self.n_fft = n_fft
        self.hop_length = hop_length
        self.chunk_length = chunk_length
        self.n_samples = chunk_length * sampling_rate
        self.nb_max_frames = self.n_samples // hop_length
        self.sampling_rate = sampling_rate
        self.mel_filters = mel_filter_bank(
            num_frequency_bins=1 + n_fft // 2,
            num_mel_filters=feature_size,
            min_frequency=0.0,
            max_frequency=8000.0,
            sampling_rate=sampling_rate,
        )  # (1 + n_fft // 2, feature_size), float64 like upstream

    @classmethod
    def from_json_file(cls, path):
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            feature_size=raw["feature_size"],
            n_fft=raw["n_fft"],
            hop_length=raw["hop_length"],
            chunk_length=raw["chunk_length"],
            sampling_rate=raw["sampling_rate"],
        )

    def __call__(self, waveform, device="cpu"):
        """(n,) float32 waveform (numpy or torch) at `sampling_rate` -> (1, feature_size, 3000) float32 tensor."""
        wave = torch.as_tensor(waveform, dtype=torch.float32).reshape(-1)[: self.n_samples]
        wave = torch.nn.functional.pad(wave, (0, self.n_samples - wave.numel()))
        window = torch.hann_window(self.n_fft)
        mel_filters = torch.from_numpy(self.mel_filters).type(torch.float32)
        if device != "cpu":
            wave = wave.to(device)
            window = window.to(device)
            mel_filters = mel_filters.to(device)
        stft = torch.stft(wave, self.n_fft, self.hop_length, window=window, return_complex=True)
        magnitudes = stft[..., :-1].abs() ** 2
        mel_spec = mel_filters.T @ magnitudes
        log_spec = torch.clamp(mel_spec, min=1e-10).log10()
        log_spec = torch.maximum(log_spec, log_spec.max() - 8.0)
        log_spec = (log_spec + 4.0) / 4.0
        return log_spec.unsqueeze(0)
