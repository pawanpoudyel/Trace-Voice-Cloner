"""The ONLY place threads are created (THREAD001): non-daemon, registered, joined at shutdown (I6)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from trace_vc.diag import log


class ThreadSet:
    """A registry of the threads one App spawned."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []

    def spawn(self, name: str, target: Callable[[], None]) -> threading.Thread:
        def guarded() -> None:
            try:
                target()
            except BaseException as exc:  # a dying thread must leave a trace, not vanish
                log.event("thread_crashed", thread=name, error=type(exc).__name__)
                raise

        thread = threading.Thread(target=guarded, name=name, daemon=False)
        with self._lock:
            self._threads.append(thread)
        thread.start()
        return thread

    def join(self, thread: threading.Thread, timeout_s: float) -> bool:
        """True when `thread` has ended (or is the calling thread, which cannot be joined)."""
        if thread is threading.current_thread():
            return True
        thread.join(timeout_s)
        return not thread.is_alive()

    def join_all(self, timeout_s: float) -> list[str]:
        """Join every registered thread within a shared deadline; return the names that did not end."""
        deadline = time.monotonic() + timeout_s
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            self.join(thread, max(0.0, deadline - time.monotonic()))
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()]
            return [t.name for t in self._threads if t is not threading.current_thread()]


_default = ThreadSet()


def spawn(name: str, target: Callable[[], None]) -> threading.Thread:
    return _default.spawn(name, target)


def join_all(timeout_s: float) -> list[str]:
    return _default.join_all(timeout_s)
