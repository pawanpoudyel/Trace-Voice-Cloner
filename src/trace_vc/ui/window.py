"""The Tk window (PRODUCT "The window"): widgets, the `after(30)` pump, and user actions as Commands.

Every control of the window works: real mic, Voice with Add... and Remove, Set hotkey (capture dialog),
Light/Quality, Mic and Headphones sliders, the Headphones device dropdown ("System default" first), Sounds and
Open data folder. Dialogs go through small overridable hooks (`ask_open_file`, `ask_name`, `confirm_remove`,
`show_error`) so tests can drive them. Everything here runs on the Tk main thread (T-ui); the
controller reaches it only through `UiBridge`.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from trace_vc.core.policy import DEFAULT_POLICY
from trace_vc.core.settings import HeadphonesRef, RealMicRef
from trace_vc.core.types import Gain, Preset, VoiceId
from trace_vc.ui.bridge import (
    AddVoice,
    CancelHotkeyCapture,
    CaptureHotkey,
    Command,
    ErrorUpdate,
    HotkeyUpdate,
    NoticeUpdate,
    OpenDataFolder,
    Quit,
    RemoveVoice,
    SelectVoice,
    SetHeadphones,
    SetHeadphonesGain,
    SetPreset,
    SetRealMic,
    SetSounds,
    SetVirtualMicGain,
    StatusUpdate,
    TuningUpdate,
    UiBridge,
    UiContext,
    VoicesUpdate,
)
from trace_vc.ui.hotkey_dialog import HotkeyDialog
from trace_vc.ui.tuning_panel import TuningPanel

PUMP_MS = 30
DEFAULT_MIC_LABEL = "(Windows default)"
SYSTEM_DEFAULT_LABEL = "System default"
AUDIO_FILETYPES = [
    ("Audio", " ".join(f"*{ext}" for ext in DEFAULT_POLICY.accepted_exts)),
    ("All files", "*.*"),
]


class Window:
    def __init__(
        self, root: tk.Tk, context: UiContext, bridge: UiBridge, commands: Callable[[Command], None]
    ) -> None:
        self.root = root
        self._bridge = bridge
        self._commands = commands
        self._mics = {m.name: m for m in context.real_mics}
        self._headphones = {h.name: h for h in context.headphones}
        self._voice_ids: dict[str, VoiceId] = {}
        self._requested_voice: VoiceId | None = None
        self._pending_selections = 0
        self._dialog: HotkeyDialog | None = None
        self.ask_open_file: Callable[[], str] = self._ask_open_file
        self.ask_name: Callable[[str], str | None] = self._ask_name
        self.confirm_remove: Callable[[str], bool] = self._confirm_remove
        self.show_error: Callable[[str], None] = self._show_error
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
        self._build_voice(frame, context, row=3)
        self._build_hotkey(frame, context, row=4)
        self._build_preset(frame, context, row=5)
        self.tuning_panel = TuningPanel(frame, context, self._send)
        self.tuning_panel.grid(row=6, column=0, columnspan=3, sticky="ew")
        self.mic_slider = self._build_slider(
            frame, "Mic", context.settings.gain.virtual_mic, 7, lambda g: SetVirtualMicGain(g)
        )
        self._build_headphones(frame, context, row=8)
        self.headphones_slider = self._build_slider(
            frame, "Headphones", context.settings.gain.headphones, 9, lambda g: SetHeadphonesGain(g)
        )
        self.sounds = tk.BooleanVar(value=context.settings.sounds)
        ttk.Checkbutton(
            frame,
            text="Sounds",
            variable=self.sounds,
            command=lambda: self._send(SetSounds(self.sounds.get())),
        ).grid(row=10, column=0, sticky="w", pady=(6, 0))
        ttk.Button(frame, text="Open data folder", command=lambda: self._send(OpenDataFolder())).grid(
            row=10, column=1, columnspan=2, sticky="e", pady=(6, 0)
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

    def _build_headphones(self, frame: ttk.Frame, context: UiContext, row: int) -> None:
        ttk.Label(frame, text="Headphones device").grid(row=row, column=0, sticky="w")
        current = context.settings.headphones
        self.headphones_choice = tk.StringVar(value=SYSTEM_DEFAULT_LABEL if current is None else current.name)
        self.headphones_box = ttk.Combobox(
            frame,
            textvariable=self.headphones_choice,
            values=[SYSTEM_DEFAULT_LABEL, *self._headphones],
            state="readonly",
            width=42,
        )
        self.headphones_box.grid(row=row, column=1, columnspan=2, sticky="ew", pady=2)
        self.headphones_box.bind("<<ComboboxSelected>>", lambda _e: self._on_headphones())

    def _build_voice(self, frame: ttk.Frame, context: UiContext, row: int) -> None:
        ttk.Label(frame, text="Voice").grid(row=row, column=0, sticky="w")
        self.voice_choice = tk.StringVar(value="")
        self.voice_box = ttk.Combobox(
            frame, textvariable=self.voice_choice, values=[], state="readonly", width=22
        )
        self.voice_box.grid(row=row, column=1, sticky="ew", pady=2)
        self.voice_box.bind("<<ComboboxSelected>>", lambda _e: self._on_voice())
        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=2, sticky="e")
        self.add_button = ttk.Button(buttons, text="Add…", width=8, command=self.on_add)
        self.add_button.pack(side="left", padx=2)
        self.remove_button = ttk.Button(buttons, text="Remove", width=8, command=self.on_remove)
        self.remove_button.pack(side="left", padx=2)
        self.set_voices(context.voices, context.settings.voice_id)

    def _build_hotkey(self, frame: ttk.Frame, context: UiContext, row: int) -> None:
        ttk.Label(frame, text="Hotkey").grid(row=row, column=0, sticky="w")
        self.hotkey_label = tk.StringVar(value=context.hotkey_name)
        ttk.Label(frame, textvariable=self.hotkey_label).grid(row=row, column=1, sticky="w")
        self.hotkey_button = ttk.Button(frame, text="Set hotkey", command=self.on_set_hotkey)
        self.hotkey_button.grid(row=row, column=2, sticky="e", pady=2)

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

    def _on_headphones(self) -> None:
        chosen = self._headphones.get(self.headphones_choice.get())
        self._send(SetHeadphones(chosen if isinstance(chosen, HeadphonesRef) else None))

    # -- voices (W5)
    def set_voices(self, voices: tuple[tuple[VoiceId, str], ...], selected: VoiceId | None) -> None:
        self._voice_ids = {name: voice_id for voice_id, name in voices}
        self.voice_box.configure(values=[name for _, name in voices])
        names = {voice_id: name for voice_id, name in voices}
        if self._pending_selections:
            selected = (
                self._requested_voice
                if self._requested_voice is not None and self._requested_voice in names
                else None
            )
        name = names.get(selected, "") if selected is not None else ""
        self.voice_choice.set(name)
        self.remove_button.state(["!disabled" if self.voice_choice.get() else "disabled"])
        if hasattr(self, "tuning_panel"):
            self.tuning_panel.select(selected, name, waiting=bool(self._pending_selections))

    def _on_voice(self) -> None:
        self.remove_button.state(["!disabled" if self.voice_choice.get() else "disabled"])
        voice_id = self._voice_ids.get(self.voice_choice.get())
        self._requested_voice = voice_id
        self._pending_selections += 1
        self.tuning_panel.select(voice_id, self.voice_choice.get(), waiting=True)
        self._send(SelectVoice(voice_id))

    def on_add(self) -> None:
        """Add...: file picker, then the name prompt (pre-filled with the file name)."""
        chosen = self.ask_open_file()
        if not chosen:
            return
        path = Path(chosen)
        name = self.ask_name(path.stem[: DEFAULT_POLICY.voice_name_max_chars])
        if name is None or not name.strip():
            return
        self._send(AddVoice(name, path))

    def on_remove(self) -> None:
        """Remove: only after the owner confirms (I5)."""
        name = self.voice_choice.get()
        voice_id = self._voice_ids.get(name)
        if voice_id is not None and self.confirm_remove(name):
            self._send(RemoveVoice(voice_id))

    def _ask_open_file(self) -> str:
        return filedialog.askopenfilename(parent=self.root, title="Add a voice", filetypes=AUDIO_FILETYPES)

    def _ask_name(self, suggestion: str) -> str | None:
        return simpledialog.askstring("Name the voice", "Name:", initialvalue=suggestion, parent=self.root)

    def _confirm_remove(self, name: str) -> bool:
        return bool(
            messagebox.askyesno(
                "Remove voice", f"Remove the voice '{name}' and delete its files?", parent=self.root
            )
        )

    def _show_error(self, text: str) -> None:
        messagebox.showwarning("Trace Voice Cloner", text, parent=self.root)

    # -- hotkey (W6)
    def on_set_hotkey(self) -> None:
        if self._dialog is not None and not self._dialog.closed:
            return
        self._dialog = HotkeyDialog(self.root, lambda: self._send(CancelHotkeyCapture()))
        self._send(CaptureHotkey())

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
            elif isinstance(update, ErrorUpdate):
                self.show_error(update.text)
            elif isinstance(update, VoicesUpdate):
                if update.selection_ack and self._pending_selections:
                    self._pending_selections -= 1
                    if not self._pending_selections:
                        self._requested_voice = None
                self.set_voices(update.voices, update.selected)
            elif isinstance(update, TuningUpdate) and not self._pending_selections:
                self.tuning_panel.update_tuning(update)
            elif isinstance(update, HotkeyUpdate):
                self.hotkey_label.set(update.name)
                if self._dialog is not None:
                    self._dialog.show_result(update.name, update.captured)

    def _pump(self) -> None:
        self.pump_once()
        self.root.after(PUMP_MS, self._pump)

    def mainloop(self) -> None:
        self.root.mainloop()


def create_window(context: UiContext, bridge: UiBridge, commands: Callable[[Command], None]) -> Window:
    """Create the Tk root and the window on it (the only `tk.Tk()` call; keeps tkinter inside `ui`)."""
    return Window(tk.Tk(), context, bridge, commands)
