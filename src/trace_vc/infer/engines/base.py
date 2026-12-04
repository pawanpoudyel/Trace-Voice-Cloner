"""Engine registry (MODEL001): engines are created only through ``create``."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from trace_vc.core.errors import TraceError
from trace_vc.core.ports import VoiceConverter


class UnknownEngine(TraceError, KeyError):
    """No engine registered under that name."""


EngineFactory = Callable[..., VoiceConverter]
_REGISTRY: dict[str, EngineFactory] = {}


def register(name: str) -> Callable[[EngineFactory], EngineFactory]:
    def decorate(factory: EngineFactory) -> EngineFactory:
        _REGISTRY[name] = factory
        return factory

    return decorate


def names() -> list[str]:
    return sorted(_REGISTRY)


def create(name: str, models_dir: Path, **knobs: Any) -> VoiceConverter:
    try:
        factory = _REGISTRY[name]
    except KeyError:
        raise UnknownEngine(f"unknown engine {name!r}; known: {', '.join(names())}") from None
    return factory(models_dir=models_dir, **knobs)
