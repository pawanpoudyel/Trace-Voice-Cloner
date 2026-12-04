"""Single instance: a named Windows mutex (design section 5). Only this module and `hotkey` use Win32 ctypes.

TODO slice 3: a second launch should also focus the existing window; for now it prints a message and exits.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w

MUTEX_NAME = r"Local\TraceVoiceCloner.Instance"  # the installer's AppMutex uses the same name
ERROR_ALREADY_EXISTS = 183


class InstanceLock:
    """Holds the mutex handle for the life of the process (or until `release`)."""

    def __init__(self, handle: int) -> None:
        self._handle = handle
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CloseHandle.argtypes = [w.HANDLE]

    def release(self) -> None:
        if self._handle:
            self._kernel32.CloseHandle(self._handle)
            self._handle = 0


def acquire(name: str = MUTEX_NAME) -> InstanceLock | None:
    """The lock when this is the first instance, or None when another one already holds the mutex."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, w.BOOL, w.LPCWSTR]
    kernel32.CreateMutexW.restype = w.HANDLE
    kernel32.CloseHandle.argtypes = [w.HANDLE]
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, name)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    if not handle:
        return None
    if already:
        kernel32.CloseHandle(handle)
        return None
    return InstanceLock(int(handle))


def init_com_on_this_thread() -> None:
    """Initialise COM (multithreaded) on the calling thread; audio streams fail to start without it."""
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, w.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED; S_FALSE (already initialised) is fine
