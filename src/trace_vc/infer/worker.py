"""The single inference worker: FIFO of one pending take, engine load/switch, resample, loudness match.

Blocking ``run()`` (the app spawns the thread) and ``shutdown()``. Results go to ``on_result`` as core events.
Model dtype comes from ``Policy.model_dtype`` ("float16"); engines read it, the worker does not.

Loudness: the cloned clip is scaled to the take's RMS, then limited so its peak is at most 0.98 (a simple
RMS match with a peak cap; silent clips stay silent). Takes are zero-filled after conversion (invariant I3).
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import soxr

from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.ports import VoiceConverter
from trace_vc.core.session import ConversionDone, ConversionFailed, EngineFailed, EngineReady, Event
from trace_vc.core.types import ClonedClip, ConversionParams, Hz, Mono, Preset, Take, VoiceId

PEAK_CAP = 0.98
SILENCE_RMS = 1e-6


@dataclass(frozen=True, eq=False)
class ConversionJob:
    take: Take
    voice_id: VoiceId
    preset: Preset
    reference: tuple[Mono, Hz] | None = None  # needed once per voice per engine load (prepare_voice)
    params: ConversionParams | None = None  # None = preset defaults, no pitch/speed


def _rms(x: Mono) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if x.size else 0.0


def match_loudness(clip: Mono, target_rms: float) -> Mono:
    rms = _rms(clip)
    if rms < SILENCE_RMS or target_rms < SILENCE_RMS:
        return clip
    gain = target_rms / rms
    peak = float(np.max(np.abs(clip)))
    if peak * gain > PEAK_CAP:
        gain = PEAK_CAP / peak
    return np.asarray(clip * np.float32(gain), dtype=np.float32)


GPU_ERROR_WORDS = ("out of memory", "outofmemory", "cuda", "cublas", "cudnn", "acceleratorerror")


def _is_gpu_error(exc: BaseException) -> bool:
    """CUDA errors and out-of-memory (torch.OutOfMemoryError: "CUDA out of memory..."), also as a cause."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        names = " ".join(cls.__name__ for cls in type(current).__mro__)
        text = f"{names} {current}".lower()
        if any(word in text for word in GPU_ERROR_WORDS):
            return True
        current = current.__cause__ or current.__context__
    return False


class InferenceWorker:
    def __init__(
        self,
        engine_factory: Callable[[str], VoiceConverter],
        on_result: Callable[[Event], None],
        policy: Policy = DEFAULT_POLICY,
    ) -> None:
        self._factory = engine_factory
        self._on_result = on_result
        self._policy = policy
        self._cond = threading.Condition()
        self._pending: ConversionJob | None = None
        self._load_requests: deque[str] = deque()
        self._stop = False
        self._engine: VoiceConverter | None = None
        self._prepared: set[VoiceId] = set()

    # ---- any thread
    def load(self, engine_name: str) -> None:
        """Ask the worker to (re)load an engine; any running engine is unloaded first."""
        with self._cond:
            self._load_requests.append(engine_name)
            self._cond.notify_all()

    def submit(self, job: ConversionJob) -> bool:
        """Queue one conversion. False when one is already pending (or the worker is stopping)."""
        with self._cond:
            if self._pending is not None or self._stop:
                return False
            self._pending = job
            self._cond.notify_all()
            return True

    def shutdown(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()

    # ---- worker thread
    def run(self) -> None:
        try:
            while True:
                with self._cond:
                    while not (self._stop or self._load_requests or self._pending is not None):
                        self._cond.wait()
                    if self._stop:
                        break
                    request = self._load_requests.popleft() if self._load_requests else None
                    job = None if request is not None else self._pending
                    if job is not None:
                        self._pending = None
                if request is not None:
                    self._do_load(request)
                elif job is not None:
                    self._do_convert(job)
        finally:
            self._drop_pending()
            self._unload()

    def _drop_pending(self) -> None:
        with self._cond:
            job, self._pending = self._pending, None
        if job is not None:
            _zero(job.take.samples)

    def _unload(self) -> None:
        engine, self._engine = self._engine, None
        self._prepared.clear()
        if engine is not None:
            engine.unload()

    def _do_load(self, name: str) -> None:
        try:
            self._unload()  # unload before load (contract-tested)
            engine = self._factory(name)
            engine.load()
            self._engine = engine
        except Exception as exc:
            reason = (
                str(exc) if getattr(exc, "user_facing", False) else f"{type(exc).__name__}: {str(exc)[:150]}"
            )
            self._on_result(EngineFailed(reason[:200]))
            return
        self._on_result(EngineReady())

    def _do_convert(self, job: ConversionJob) -> None:
        engine = self._engine
        try:
            if engine is None:
                raise RuntimeError("no engine loaded")
            clip = self._convert(engine, job)
        except Exception as exc:
            self._on_result(ConversionFailed(f"{type(exc).__name__}: {str(exc)[:150]}", _is_gpu_error(exc)))
        else:
            self._on_result(ConversionDone(clip))
        finally:
            _zero(job.take.samples)

    def _convert(self, engine: VoiceConverter, job: ConversionJob) -> ClonedClip:
        if job.voice_id not in self._prepared:
            if job.reference is not None:
                engine.prepare_voice(job.voice_id, *job.reference)
            self._prepared.add(job.voice_id)
        take = job.take
        at_model = _resample(take.samples, take.rate, engine.model_rate)
        converted = engine.convert(at_model, engine.model_rate, job.voice_id, job.preset, job.params)
        out_rate = Hz(self._policy.stream_rate)
        clip = _resample(converted, engine.model_rate, out_rate)  # model_rate may follow the input (identity)
        if not np.all(np.isfinite(clip)) or clip.size == 0:
            raise ValueError("engine returned empty or non-finite audio")
        return ClonedClip(match_loudness(clip, _rms(take.samples)), out_rate)


def _resample(x: Mono, src: int, dst: int) -> Mono:
    if src == dst:
        return np.array(x, dtype=np.float32)  # always a copy: the take is zero-filled afterwards
    return np.asarray(soxr.resample(x, int(src), int(dst)), dtype=np.float32)


def _zero(samples: Mono) -> None:
    if samples.flags.writeable:
        samples[:] = 0.0
