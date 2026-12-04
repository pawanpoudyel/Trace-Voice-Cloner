"""HotkeyListener: hidden-window Raw Input (RIDEV_INPUTSINK) chord listener. No hook, read-only, no logging.

Callback contract: `events_put(event, generation)`. `KeyDown` is posted with the press generation returned by
`gate.close()`; `KeyUp` is posted with `None`. The listener never opens the gate (LEAK002/LEAK003).
`run()` blocks (a thread spawned by app runs it); `stop()` may be called from any thread.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
from collections.abc import Callable, Sequence
from typing import Protocol

from trace_vc.core.chord import Captured, ChordCapture, ChordTracker, Edge
from trace_vc.core.ports import Clock
from trace_vc.core.session import Event, KeyDown, KeyUp
from trace_vc.core.types import Chord
from trace_vc.hotkey import winapi

EdgeSink = Callable[[Event, int | None], None]
CaptureSink = Callable[[Chord | None], None]  # the captured chord, or None when cancelled (Esc)

# Raw Input reports the generic modifier codes; map the left/right variants a chord may hold onto them.
_GENERIC = {0xA0: 0x10, 0xA1: 0x10, 0xA2: 0x11, 0xA3: 0x11, 0xA4: 0x12, 0xA5: 0x12}


class GateCloser(Protocol):
    def close(self) -> int:
        """Close the gate and return the new press generation."""
        ...


def _normalize(chord: Chord) -> Chord:
    return Chord.from_vks(tuple(_GENERIC.get(vk, vk) for vk in chord.vks))


class HotkeyListener:
    def __init__(self, chord: Chord, gate: GateCloser, events_put: EdgeSink, clock: Clock) -> None:
        normalized = _normalize(chord)
        self._keys = frozenset(normalized.vks)
        self._tracker = ChordTracker(normalized)
        self._gate = gate
        self._events_put = events_put
        self._clock = clock
        self._pending: Chord | None = None
        self._capture: ChordCapture | None = None
        self._capture_sink: CaptureSink | None = None
        self._thread_id = 0
        self._stop_requested = False
        self._hwnd: int | None = None
        self._proc = winapi.WNDPROC(self._wndproc)  # keep a reference for the lifetime of the window
        self._raw = winapi.RAWINPUT()
        self._raw_size = ctypes.c_uint(ctypes.sizeof(self._raw))

    # -- edge handler (hotkey thread)
    def handle_key(self, vk: int, is_down: bool) -> None:
        if self._pending is not None:
            self._apply_chord()
        vk = _GENERIC.get(vk, vk)
        capture = self._capture
        if capture is not None:  # capture mode: the owner is choosing a hotkey; nothing else reacts
            self._feed_capture(capture, vk, is_down)
            return
        if vk not in self._keys:
            return  # I7: not stored, not logged, no other work
        edge = self._tracker.feed(vk, is_down)
        if edge is Edge.DOWN:
            generation = self._gate.close()  # FIRST: one store, before anything is posted
            self._events_put(KeyDown(self._clock.now()), generation)
        elif edge is Edge.UP:
            self._events_put(KeyUp(self._clock.now()), None)

    def capture_next_chord(self, on_done: CaptureSink) -> None:
        """Any thread. Read-only capture of the next key or combination: `on_done(chord)` runs once on the
        hotkey thread when every key is released; `on_done(None)` when Esc cancels (or `cancel_capture`).
        While capturing, the normal hotkey does not fire. Only the chord is reported; nothing is logged."""
        self._capture_sink = on_done
        self._capture = ChordCapture()

    def cancel_capture(self) -> None:
        """Any thread. Ends a running capture with `on_done(None)`; no effect when none is running."""
        sink, self._capture, self._capture_sink = self._capture_sink, None, None
        if sink is not None:
            sink(None)

    def _feed_capture(self, capture: ChordCapture, vk: int, is_down: bool) -> None:
        done: Captured | None = capture.feed(vk, is_down)
        if done is None:
            return
        sink, self._capture, self._capture_sink = self._capture_sink, None, None
        if sink is not None:
            sink(done.chord)

    def set_chord(self, vks: Sequence[int]) -> None:
        """Any thread. Applied by the hotkey thread at its next key event; the held-key state is forgotten."""
        self._pending = Chord.from_vks(tuple(vks))

    def _apply_chord(self) -> None:
        chord, self._pending = self._pending, None
        if chord is None:
            return
        normalized = _normalize(chord)
        was_active = self._tracker.active
        self._keys = frozenset(normalized.vks)
        self._tracker = ChordTracker(normalized)
        if was_active:
            self._events_put(KeyUp(self._clock.now()), None)

    def is_physically_down(self, vks: Sequence[int]) -> bool:
        """True when every key in `vks` is down right now (any thread)."""
        return all(winapi.user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks)

    # -- Win32 message loop
    def _wndproc(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        if message == winapi.WM_INPUT:
            size = self._raw_size
            size.value = ctypes.sizeof(self._raw)
            got = winapi.user32.GetRawInputData(
                lparam,
                winapi.RID_INPUT,
                ctypes.byref(self._raw),
                ctypes.byref(size),
                ctypes.sizeof(winapi.RAWINPUTHEADER),
            )
            if got != 0xFFFFFFFF and self._raw.header.dwType == winapi.RIM_TYPEKEYBOARD:
                keyboard = self._raw.keyboard
                self.handle_key(keyboard.VKey, not keyboard.Flags & winapi.RI_KEY_BREAK)
            return int(winapi.user32.DefWindowProcW(hwnd, message, wparam, lparam))
        return int(winapi.user32.DefWindowProcW(hwnd, message, wparam, lparam))

    def run(self) -> None:
        """Create the hidden window, register for keyboard Raw Input, pump messages until `stop()`."""
        user32 = winapi.user32
        instance = winapi.kernel32.GetModuleHandleW(None)
        class_name = f"TraceVcRawInput{id(self):x}"
        wc = winapi.WNDCLASS(lpfnWndProc=self._proc, hInstance=instance, lpszClassName=class_name)
        user32.RegisterClassW(ctypes.byref(wc))
        hwnd = user32.CreateWindowExW(0, class_name, "", 0, 0, 0, 0, 0, None, None, instance, None)
        try:
            registration = winapi.RAWINPUTDEVICE(1, 6, winapi.RIDEV_INPUTSINK, hwnd)
            if not hwnd or not user32.RegisterRawInputDevices(
                ctypes.byref(registration), 1, ctypes.sizeof(registration)
            ):
                raise OSError("could not register for raw keyboard input")
            self._thread_id = winapi.kernel32.GetCurrentThreadId()
            msg = w.MSG()
            while not self._stop_requested and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            remove = winapi.RAWINPUTDEVICE(1, 6, winapi.RIDEV_REMOVE, None)
            user32.RegisterRawInputDevices(ctypes.byref(remove), 1, ctypes.sizeof(remove))
            if hwnd:
                user32.DestroyWindow(hwnd)
            user32.UnregisterClassW(class_name, instance)
            self._thread_id = 0

    def stop(self) -> None:
        """Any thread. Ends `run()`."""
        self._stop_requested = True
        thread_id = self._thread_id
        if thread_id:
            winapi.user32.PostThreadMessageW(thread_id, winapi.WM_QUIT, 0, 0)
