"""Offline guard (NET001/I4): any attempt to open a network connection raises OfflineViolation.

This is the ONLY file in ``trace_vc`` allowed to import ``socket`` (the NET001 import-linter/AST check
must whitelist ``trace_vc.diag.offline``).
"""

from __future__ import annotations

import socket
from typing import Any


class OfflineViolation(OSError):
    """Raised instead of touching the network."""


_originals: dict[str, Any] = {}


def _blocked(what: str) -> Any:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise OfflineViolation(f"network blocked by the offline guard: {what}")

    return refuse


def is_active() -> bool:
    return bool(_originals)


def install_guard() -> None:
    """Idempotent."""
    if _originals:
        return
    _originals["connect"] = socket.socket.connect
    _originals["connect_ex"] = socket.socket.connect_ex
    _originals["create_connection"] = socket.create_connection
    _originals["getaddrinfo"] = socket.getaddrinfo
    socket.socket.connect = _blocked("connect")  # type: ignore[method-assign]
    socket.socket.connect_ex = _blocked("connect_ex")  # type: ignore[method-assign]
    socket.create_connection = _blocked("create_connection")
    socket.getaddrinfo = _blocked("getaddrinfo")


def uninstall_guard() -> None:
    """For tests only."""
    if not _originals:
        return
    socket.socket.connect = _originals["connect"]  # type: ignore[method-assign]
    socket.socket.connect_ex = _originals["connect_ex"]  # type: ignore[method-assign]
    socket.create_connection = _originals["create_connection"]
    socket.getaddrinfo = _originals["getaddrinfo"]
    _originals.clear()
