"""Structured JSON-lines logging that refuses audio and long text (PRIV001).

Sanctioned WRITE001 exceptions: ``RotatingFileHandler`` (app.log, 3 x 1 MB) and the ``fault.log`` file
descriptor handed to ``faulthandler`` both write files outside ``storage.atomic``; neither can be atomic.
"""

from __future__ import annotations

import faulthandler
import json
import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

MAX_STR = 200
MAX_ITEMS = 20

_logger = logging.getLogger("trace_vc.event")
_logger.propagate = False
_handler: RotatingFileHandler | None = None
_fault_fd: int | None = None
_strict = True


class LogRejected(ValueError):
    """A log field looked like audio, a tensor, raw bytes or free text."""


def _check(value: Any, depth: int = 0) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        if len(value) > MAX_STR:
            raise LogRejected(f"string field longer than {MAX_STR} characters")
        return value
    if isinstance(value, bytes | bytearray | memoryview):
        raise LogRejected("bytes are never logged")
    module = type(value).__module__
    if module.startswith(("numpy", "torch")):
        if module.startswith("numpy") and getattr(value, "shape", None) == ():
            return value.item()  # numpy scalar
        raise LogRejected(f"{module}.{type(value).__name__} is never logged")
    if depth < 2 and isinstance(value, list | tuple):
        if len(value) > MAX_ITEMS:
            raise LogRejected("sequence too long to log")
        return [_check(v, depth + 1) for v in value]
    if depth < 2 and isinstance(value, dict):
        if len(value) > MAX_ITEMS:
            raise LogRejected("mapping too large to log")
        return {str(k): _check(v, depth + 1) for k, v in value.items()}
    return str(value)[:MAX_STR]


def configure(logs: Path, strict: bool = True) -> None:
    """Write app.log under ``logs`` and fault.log (crash dumps). ``strict``: raise on bad fields."""
    global _handler, _fault_fd, _strict
    shutdown()
    _strict = strict
    logs.mkdir(parents=True, exist_ok=True)
    _handler = RotatingFileHandler(logs / "app.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_handler)
    _logger.setLevel(logging.INFO)
    _fault_fd = os.open(logs / "fault.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    faulthandler.enable(file=_fault_fd, all_threads=True)


def shutdown() -> None:
    global _handler, _fault_fd, _strict
    _strict = True
    if _handler is not None:
        _logger.removeHandler(_handler)
        _handler.close()
        _handler = None
    if _fault_fd is not None:
        faulthandler.disable()
        os.close(_fault_fd)
        _fault_fd = None


def event(name: str, /, **fields: Any) -> None:
    """Log one event. Bad fields raise in strict mode (dev, tests) and drop the whole event otherwise."""
    try:
        record = {"t": round(time.time(), 3), "event": _check(name)}
        record.update({key: _check(value) for key, value in fields.items()})
    except LogRejected:
        if _strict:
            raise
        return
    if _handler is not None:
        _logger.info(json.dumps(record, ensure_ascii=False))
