"""ctypes declarations for the Win32 calls used by the Raw Input listener (only place using ctypes Win32)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
from typing import Any

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, ctypes.c_uint, w.WPARAM, w.LPARAM)

WM_QUIT = 0x0012
WM_INPUT = 0x00FF
RIDEV_INPUTSINK = 0x00000100
RIDEV_REMOVE = 0x00000001
RID_INPUT = 0x10000003
RIM_TYPEKEYBOARD = 1
RI_KEY_BREAK = 1


class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", ctypes.c_uint),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", w.HINSTANCE),
        ("hIcon", w.HICON),
        ("hCursor", w.HANDLE),
        ("hbrBackground", w.HBRUSH),
        ("lpszMenuName", w.LPCWSTR),
        ("lpszClassName", w.LPCWSTR),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", w.USHORT),
        ("usUsage", w.USHORT),
        ("dwFlags", w.DWORD),
        ("hwndTarget", w.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", w.DWORD), ("dwSize", w.DWORD), ("hDevice", w.HANDLE), ("wParam", w.WPARAM)]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [
        ("MakeCode", w.USHORT),
        ("Flags", w.USHORT),
        ("Reserved", w.USHORT),
        ("VKey", w.USHORT),
        ("Message", ctypes.c_uint),
        ("ExtraInformation", w.ULONG),
    ]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("keyboard", RAWKEYBOARD)]


def _declare(function: Any, argtypes: list[Any], restype: Any) -> None:
    function.argtypes = argtypes
    function.restype = restype


_declare(user32.DefWindowProcW, [w.HWND, ctypes.c_uint, w.WPARAM, w.LPARAM], LRESULT)
_declare(
    user32.GetRawInputData,
    [w.HANDLE, ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint), ctypes.c_uint],
    ctypes.c_uint,
)
_declare(
    user32.CreateWindowExW,
    [
        w.DWORD,
        w.LPCWSTR,
        w.LPCWSTR,
        w.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        w.HWND,
        w.HMENU,
        w.HINSTANCE,
        w.LPVOID,
    ],
    w.HWND,
)
_declare(user32.RegisterClassW, [ctypes.POINTER(WNDCLASS)], w.ATOM)
_declare(user32.UnregisterClassW, [w.LPCWSTR, w.HINSTANCE], w.BOOL)
_declare(user32.DestroyWindow, [w.HWND], w.BOOL)
_declare(
    user32.RegisterRawInputDevices, [ctypes.POINTER(RAWINPUTDEVICE), ctypes.c_uint, ctypes.c_uint], w.BOOL
)
_declare(user32.GetMessageW, [ctypes.POINTER(w.MSG), w.HWND, ctypes.c_uint, ctypes.c_uint], w.BOOL)
_declare(user32.TranslateMessage, [ctypes.POINTER(w.MSG)], w.BOOL)
_declare(user32.DispatchMessageW, [ctypes.POINTER(w.MSG)], LRESULT)
_declare(user32.PostThreadMessageW, [w.DWORD, ctypes.c_uint, w.WPARAM, w.LPARAM], w.BOOL)
_declare(user32.GetAsyncKeyState, [ctypes.c_int], ctypes.c_short)
_declare(kernel32.GetModuleHandleW, [w.LPCWSTR], w.HMODULE)
_declare(kernel32.GetCurrentThreadId, [], w.DWORD)
