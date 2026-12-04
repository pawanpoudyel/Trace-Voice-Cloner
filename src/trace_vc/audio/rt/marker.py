"""The `rt_callback` marker: tags realtime callbacks so structure checks (RT001-RT006) can find them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def rt_callback[F: Callable[..., Any]](function: F) -> F:
    """Tag `function` as a realtime callback. Does not wrap it (no call overhead)."""
    function.__rt_callback__ = True  # type: ignore[attr-defined]
    return function
