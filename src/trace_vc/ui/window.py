"""The Tk window (PRODUCT "The window"): widgets, the `after(30)` pump, and user actions as Commands.

Tier A: status line, real mic, Light/Quality, Mic and Headphones sliders, Sounds, Open data folder and the
hotkey name work. Set hotkey, the voice dropdown, Add... and Remove are visible but disabled until slice 3.
Everything here runs on the Tk main thread (T-ui); the controller talks to it only through `UiBridge`.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from trace_vc.core.settings import RealMicRef
from trace_vc.core.types import Gain, Preset
from trace_vc.ui.bridge import (
    Command,
    NoticeUpdate,
    OpenDataFolder,
    Quit,
    SetHeadphonesGain,
    SetPreset,
    SetRealMic,
    SetSounds,
    SetVirtualMicGain,
    StatusUpdate,
    UiBridge,
    UiContext,
)

PUMP_MS = 30
DEFAULT_MIC_LABEL = "(Windows default)"
SLICE_3_TIP = "slice 3"


class _Tooltip:
    """A minimal hover tooltip."""

    def __init__(self, widget: tk.Misc, text: str) -> None:
        self._widget = widget
        self._text = text
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _event: object) -> None:
        if self._tip is not None:
            return
        tip = tk.Toplevel(self._widget)
        tip.wm_overrideredirect(True)
        x = self._widget.winfo_rootx() + 10
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
        tip.wm_geometry(f"+{x}+{y}")
        ttk.Label(tip, text=self._text, relief="solid", padding=3).pack()
        self._tip = tip

    def _hide(self, _event: object) -> None:
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


class Window:
    def __init__(
        self, root: tk.Tk, context: UiContext, bridge: UiBridge, commands: Callable[[Command], None]
    ) -> None:
        self.root = root
        self._bridge = bridge
        self._commands = commands
        self._mics = {m.name: m for m in context.real_mics}
        root.title("Trace Voice Cloner")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")
        self.status = tk.StringVar(value="Loading…")
        self.notice = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self.status, font=("Segoe UI", 14, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(frame, textvariable=self.notice, wraplength=380, foreground="#9a5b00").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )
        self._build_real_mic(frame, context, row=2)
        self._build_voice(frame, row=3)
        self._build_hotkey(frame, context, row=4)
        self._build_preset(frame, context, row=5)
        self.mic_slider = self._build_slider(
            frame, "Mic", context.settings.gain.virtual_mic, 6, lambda g: SetVirtualMicGain(g)
        )
        self.headphones_slider = self._build_slider(
            frame, "Headphones", context.settings.gain.headphones, 7, lambda g: SetHeadphonesGain(g)
        )
        self.sounds = tk.BooleanVar(value=context.settings.sounds)
        ttk.Checkbutton(
            frame,
            text="Sounds",
            variable=self.sounds,
            command=lambda: self._send(SetSounds(self.sounds.get())),
        ).grid(row=8, column=0, sticky="w", pady=(6, 0))
        ttk.Button(frame, text="Open data folder", command=lambda: self._send(OpenDataFolder())).grid(
            row=8, column=1, columnspan=2, sticky="e", pady=(6, 0)
        )
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(PUMP_MS, self._pump)

    # -- construction helpers
    def _build_real_mic(self, frame: ttk.Frame, context: UiContext, row: int) -> None:
        ttk.Label(frame, text="Real mic").grid(row=row, column=0, sticky="w")
        current = context.settings.real_mic
        self.mic_choice = tk.StringVar(value=DEFAULT_MIC_LABEL if current is None else current.name)
        box = ttk.Combobox(
            frame,
            textvariable=self.mic_choice,
            values=[DEFAULT_MIC_LABEL, *self._mics],
            state="readonly",
            width=42,
        )
        box.grid(row=row, column=1, columnspan=2, sticky="ew", pady=2)
        box.bind("<<ComboboxSelected>>", lambda _e: self._on_real_mic())

    def _build_voice(self, frame: ttk.Frame, row: int) -> None:
        ttk.Label(frame, text="Voice").grid(row=row, column=0, sticky="w")
        voice = ttk.Combobox(frame, values=[], state="disabled", width=22)
        voice.grid(row=row, column=1, sticky="ew", pady=2)
        _Tooltip(voice, SLICE_3_TIP)
        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=2, sticky="e")
        for label in ("Add…", "Remove"):
            button = ttk.Button(buttons, text=label, state="disabled", width=8)
            button.pack(side="left", padx=2)
            _Tooltip(button, SLICE_3_TIP)

    def _build_hotkey(self, frame: ttk.Frame, context: UiContext, row: int) -> None:
        ttk.Label(frame, text="Hotkey").grid(row=row, column=0, sticky="w")
        self.hotkey_label = tk.StringVar(value=context.hotkey_name)
        ttk.Label(frame, textvariable=self.hotkey_label).grid(row=row, column=1, sticky="w")
        button = ttk.Button(frame, text="Set hotkey", state="disabled")
        button.grid(row=row, column=2, sticky="e", pady=2)
        _Tooltip(button, SLICE_3_TIP)

    def _build_preset(self, frame: ttk.Frame, context: UiContext, row: int) -> None:
        ttk.Label(frame, text="Quality").grid(row=row, column=0, sticky="w")
        self.preset = tk.StringVar(value=context.settings.preset.value)
        radios = ttk.Frame(frame)
        radios.grid(row=row, column=1, columnspan=2, sticky="w")
        for preset, label in ((Preset.LIGHT, "Light"), (Preset.QUALITY, "Quality")):
            ttk.Radiobutton(
                radios,
                text=label,
                value=preset.value,
                variable=self.preset,
                command=lambda: self._send(SetPreset(Preset(self.preset.get()))),
            ).pack(side="left", padx=(0, 12))

    def _build_slider(
        self, frame: ttk.Frame, label: str, gain: float, row: int, make: Callable[[Gain], Command]
    ) -> ttk.Scale:
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w")
        percent = tk.StringVar(value=f"{round(gain * 100)} %")
        scale = ttk.Scale(frame, from_=0, to=100, orient="horizontal", length=240)
        scale.set(gain * 100)
        scale.grid(row=row, column=1, sticky="ew", pady=2)
        ttk.Label(frame, textvariable=percent, width=6).grid(row=row, column=2, sticky="e")

        def moved(_event: object = None) -> None:
            percent.set(f"{round(float(scale.get()))} %")

        def released(_event: object = None) -> None:
            moved()
            self._send(make(Gain(round(float(scale.get())) / 100.0)))

        scale.configure(command=lambda _v: moved())
        scale.bind("<ButtonRelease-1>", released, add="+")
        scale.bind("<KeyRelease>", released, add="+")
        return scale

    # -- actions
    def _send(self, command: Command) -> None:
        self._commands(command)

    def _on_real_mic(self) -> None:
        chosen = self._mics.get(self.mic_choice.get())
        self._send(SetRealMic(chosen if isinstance(chosen, RealMicRef) else None))

    def close(self) -> None:
        """Window close: tell the controller to stop, then end the Tk loop; the process shuts down after."""
        self._send(Quit())
        self.root.destroy()

    # -- the after(30) pump
    def pump_once(self) -> None:
        for update in self._bridge.drain():
            if isinstance(update, StatusUpdate):
                self.status.set(update.text)
            elif isinstance(update, NoticeUpdate):
                self.notice.set(update.text)

    def _pump(self) -> None:
        self.pump_once()
        self.root.after(PUMP_MS, self._pump)

    def mainloop(self) -> None:
        self.root.mainloop()


def create_window(context: UiContext, bridge: UiBridge, commands: Callable[[Command], None]) -> Window:
    """Create the Tk root and the window on it (the only `tk.Tk()` call; keeps tkinter inside `ui`)."""
    return Window(tk.Tk(), context, bridge, commands)
