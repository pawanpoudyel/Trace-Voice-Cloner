"""The Set hotkey dialog: prompt "press the key or combination", then the saved name (capture: listener)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

PROMPT = "Press the key or combination (Esc cancels)"
CLOSE_AFTER_MS = 900


class HotkeyDialog:
    def __init__(self, root: tk.Misc, on_cancel: Callable[[], None]) -> None:
        self._root = root
        self._on_cancel = on_cancel
        self._closed = False
        self.top = tk.Toplevel(root)
        self.top.title("Set hotkey")
        self.top.resizable(False, False)
        self.top.transient(root.winfo_toplevel())
        self.text = tk.StringVar(value=PROMPT)
        frame = ttk.Frame(self.top, padding=16)
        frame.grid()
        ttk.Label(frame, textvariable=self.text, font=("Segoe UI", 11)).grid(row=0, column=0, pady=(0, 10))
        self.cancel_button = ttk.Button(frame, text="Cancel", command=self.cancel)
        self.cancel_button.grid(row=1, column=0)
        self.top.protocol("WM_DELETE_WINDOW", self.cancel)

    @property
    def closed(self) -> bool:
        return self._closed

    def cancel(self) -> None:
        """Cancel button or window close: tell the listener to stop capturing (it answers with a cancel)."""
        if not self._closed:
            self._on_cancel()
            self.close()

    def show_result(self, name: str, captured: bool) -> None:
        """The controller answered: show the saved name briefly, or just close when it was cancelled."""
        if not captured:
            self.close()
            return
        self.text.set(f"Hotkey set to {name}")
        self.cancel_button.state(["disabled"])
        self.top.after(CLOSE_AFTER_MS, self.close)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self.top.destroy()
