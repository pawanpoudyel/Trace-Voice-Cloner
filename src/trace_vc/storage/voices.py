"""Voice library: the directory is the index. The only module that writes audio (PRIV001)."""

from __future__ import annotations

import hashlib
import json
import secrets
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import Any

import numpy as np

from trace_vc.core import reference
from trace_vc.core.errors import BadVoiceName, InvalidVoiceId
from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.types import Hz, Mono, VoiceId, parse_voice_id
from trace_vc.storage import atomic, decode, migrations, paths

REFERENCE_NAME = "reference.wav"
META_NAME = "voice.json"


@dataclass(frozen=True)
class VoiceEntry:
    voice_id: VoiceId
    name: str
    broken: bool = False
    reason: str | None = None


class VoiceLibrary:
    def __init__(self, voices: Path | None = None, policy: Policy = DEFAULT_POLICY) -> None:
        self._root = voices if voices is not None else paths.voices_dir()
        self._policy = policy
        self._add_cancelled = Event()

    def cancel_adds(self) -> None:
        """Stop pending voice additions during shutdown."""
        self._add_cancelled.set()

    def _dir(self, voice_id: str) -> Path:
        parse_voice_id(voice_id)  # rejects traversal such as '..\x' or '../x'
        return self._root / voice_id

    def list(self) -> Sequence[VoiceEntry]:
        """Every voice folder; unreadable ones are listed as broken and never deleted."""
        if not self._root.is_dir():
            return []
        entries: list[VoiceEntry] = []
        for folder in sorted(self._root.iterdir()):
            if not folder.is_dir():
                continue
            try:
                voice_id = parse_voice_id(folder.name)
            except InvalidVoiceId:
                continue  # sweepable leftovers (.tmp-*) and strangers are not voices
            entries.append(self._entry(voice_id, folder))
        return entries

    @staticmethod
    def _entry(voice_id: VoiceId, folder: Path) -> VoiceEntry:
        try:
            meta: Any = json.loads((folder / META_NAME).read_text(encoding="utf-8"))
            name = meta["name"]
            if not isinstance(name, str) or not name:
                raise ValueError("name missing")
            if not (folder / REFERENCE_NAME).is_file():
                raise FileNotFoundError(REFERENCE_NAME)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return VoiceEntry(voice_id, str(voice_id), broken=True, reason=type(exc).__name__)
        return VoiceEntry(voice_id, name)

    def list_voices(self) -> Sequence[tuple[VoiceId, str]]:
        """core.ports.VoiceLibrary: (voice_id, display name) of the healthy voices."""
        return [(e.voice_id, e.name) for e in self.list() if not e.broken]

    def load_reference(self, voice_id: VoiceId) -> tuple[Mono, Hz]:
        with wave.open(str(self._dir(voice_id) / REFERENCE_NAME), "rb") as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                raise ValueError("reference.wav must be PCM16 mono")
            rate = wav.getframerate()
            raw = wav.readframes(wav.getnframes())
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        return samples, Hz(rate)

    def check_name(self, name: str) -> str:
        """The trimmed display name, or BadVoiceName (1..40 characters, unique ignoring case)."""
        clean = name.strip()
        limit = self._policy.voice_name_max_chars
        if not 1 <= len(clean) <= limit:
            raise BadVoiceName(f"Name must be 1 to {limit} characters")
        if any(e.name.casefold() == clean.casefold() for e in self.list() if not e.broken):
            raise BadVoiceName("A voice with that name already exists")
        return clean

    def add_decoded(self, name: str, samples: Mono, rate: Hz, source_ext: str = "") -> VoiceId:
        """Store a decoded reference clip: write into ``.tmp-<id>`` then rename (never a half voice)."""
        if self._add_cancelled.is_set():
            raise decode.DecodeCancelled()
        clean = self.check_name(name)
        voice_id = parse_voice_id(f"v_{secrets.token_hex(6)}")
        tmp = self._root / f"{atomic.TMP_PREFIX}{voice_id}"
        atomic.make_dir(tmp)
        try:
            pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
            with wave.open(str(tmp / REFERENCE_NAME), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(int(rate))
                wav.writeframes(pcm.tobytes())
            atomic.write_json_atomic(
                tmp / META_NAME,
                {
                    "schema_version": migrations.VOICE_SCHEMA_VERSION,
                    "id": voice_id,
                    "name": clean,
                    "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "source_ext": source_ext,
                    "duration_s": round(len(pcm) / int(rate), 3),
                    "sample_rate": int(rate),
                    "sha256": hashlib.sha256(pcm.tobytes()).hexdigest(),
                },
            )
            if self._add_cancelled.is_set():
                raise decode.DecodeCancelled()
            atomic.move_dir_atomic(tmp, self._root / voice_id)
        except BaseException:
            atomic.remove_tree(tmp)
            raise
        return voice_id

    def add(self, name: str, path: Path) -> VoiceId:
        """`add_with_notes` without the notes."""
        return self.add_with_notes(name, path)[0]

    def add_with_notes(self, name: str, path: Path) -> tuple[VoiceId, tuple[str, ...]]:
        """W5: validate the name, decode `path` safely (child process), require 1 s of speech, clean, store.

        The stored reference is the cleaned clip (`core.reference`); the notes tell the owner about a short,
        noisy or distorted clip. Raises a `VoiceAddError` subclass whose text is the message for the window;
        nothing is saved then."""
        clean = self.check_name(name)
        decoded = decode.decode_reference(path, self._policy, cancelled=self._add_cancelled)
        decode.require_speech(decoded, self._policy)
        prepared = reference.prepare_reference(decoded.samples, decoded.rate, self._policy)
        voice_id = self.add_decoded(clean, prepared.samples, decoded.rate, path.suffix.lower())
        return voice_id, prepared.notes

    def remove(self, voice_id: VoiceId) -> None:
        atomic.remove_voice_dir(self._dir(voice_id), self._root)
