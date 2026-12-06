"""Contract every registered engine must satisfy (MODEL001: load_count == 1; unload before load on switch)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import trace_vc.infer  # noqa: F401  (registers fake and identity)
from trace_vc.core.session import EngineReady, Event
from trace_vc.core.types import Hz, Mono, Preset, VoiceId
from trace_vc.infer.engines import base
from trace_vc.infer.worker import InferenceWorker
from trace_vc.storage import paths

VOICE = VoiceId("v_0123456789ab")
RATE = Hz(48000)


def _take(seconds: float = 2.0) -> Mono:
    t = np.arange(int(RATE * seconds)) / RATE
    wave = 0.3 * np.sin(2 * np.pi * 180 * t) + 0.05 * np.sin(2 * np.pi * 900 * t)
    return np.asarray(wave, dtype=np.float32)


GPU_ENGINES = {"seed_vc"}  # real models: only under `-m gpu` (they load from .models/)
ENGINES = [pytest.param(n, marks=pytest.mark.gpu) if n in GPU_ENGINES else n for n in base.names()]


@pytest.mark.parametrize("name", ENGINES)
def test_engine_contract(name: str, tmp_path: Path) -> None:
    engine: Any = base.create(name, paths.models_dir() if name in GPU_ENGINES else tmp_path)
    engine.load()
    engine.load()  # idempotent
    assert engine.load_count == 1
    engine.prepare_voice(VOICE, _take(1.0), RATE)
    take = _take()
    out = engine.convert(take, RATE, VOICE, Preset.LIGHT)
    assert out.dtype == np.float32 and out.ndim == 1 and out.size > 0
    assert np.all(np.isfinite(out))
    assert int(engine.model_rate) > 0
    seconds_in = take.size / RATE
    seconds_out = out.size / engine.model_rate
    assert abs(seconds_out - seconds_in) <= 0.10 * seconds_in
    engine.unload()
    assert engine.load_count == 1


def test_names_include_fake_and_identity() -> None:
    assert {"fake", "identity"} <= set(base.names())


def test_unknown_engine_rejected(tmp_path: Path) -> None:
    with pytest.raises(base.UnknownEngine):
        base.create("nope", tmp_path)


def test_switch_unloads_before_loading() -> None:
    log: list[str] = []

    class Spy:
        model_rate = Hz(22050)

        def __init__(self, name: str) -> None:
            self.name = name

        def load(self) -> None:
            log.append(f"load {self.name}")

        def prepare_voice(self, voice_id: VoiceId, reference: object, rate: Hz) -> None: ...

        def convert(
            self, take: object, rate: Hz, voice_id: VoiceId, preset: Preset, params: object = None
        ) -> object:
            raise AssertionError

        def unload(self) -> None:
            log.append(f"unload {self.name}")

    ready = threading.Semaphore(0)

    def on_result(event: Event) -> None:
        assert isinstance(event, EngineReady)
        ready.release()

    worker = InferenceWorker(lambda n: Spy(n), on_result)  # type: ignore[arg-type,return-value]
    thread = threading.Thread(target=worker.run)
    thread.start()
    worker.load("a")
    worker.load("b")
    assert ready.acquire(timeout=5) and ready.acquire(timeout=5)
    worker.shutdown()
    thread.join(5)
    assert log == ["load a", "unload a", "load b", "unload b"]
