"""Per-voice tuning controls, owned by the Tk thread."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import replace
from tkinter import ttk

from trace_vc.core.settings import NEUTRAL_TUNING, tuning_for
from trace_vc.core.tuning import (
    KNOBS,
    PITCH_WARN_SEMITONES,
    STEPS_WARN_ABOVE,
    TuningKnob,
    default_for,
    format_value,
    override_of,
    set_override,
)
from trace_vc.core.types import VoiceId
from trace_vc.ui.bridge import (
    Command,
    ResetTuning,
    SetEffectsEnabled,
    SetTuningValue,
    TuningUpdate,
    UiContext,
)


class TuningPanel(ttk.Frame):
    def __init__(self, parent: ttk.Frame, context: UiContext, send: Callable[[Command], None]) -> None:
        super().__init__(parent)
        self._send = send
        voice_id = context.settings.voice_id
        names = dict(context.voices)
        self._selected = voice_id if voice_id is not None and voice_id in names else None
        self._voice_name = names[self._selected] if self._selected is not None else ""
        tuning = (
            tuning_for(context.settings, self._selected) if self._selected is not None else NEUTRAL_TUNING
        )
        self._shown = TuningUpdate(self._selected, tuning, context.settings.preset)
        self._pending = False
        self._dragging: TuningKnob | None = None
        self._last_sent: dict[TuningKnob, int] = {}
        self._rendering = False
        self._expanded = False
        self.header = ttk.Button(self, style="Toolbutton", command=self._toggle)
        self.header.grid(row=0, column=0, sticky="w")
        self.body = ttk.Frame(self)
        self.scales: dict[TuningKnob, ttk.Scale] = {}
        self.labels: dict[TuningKnob, tk.StringVar] = {}
        for row, (knob, spec) in enumerate(KNOBS.items()):
            ttk.Label(self.body, text=spec.label).grid(row=row, column=0, sticky="w")
            scale = ttk.Scale(
                self.body,
                from_=round(spec.bounds[0] / spec.step),
                to=round(spec.bounds[1] / spec.step),
                length=240,
                orient="horizontal",
            )
            scale.grid(row=row, column=1, sticky="ew", pady=2)
            self.scales[knob] = scale
            self.labels[knob] = tk.StringVar()
            ttk.Label(self.body, textvariable=self.labels[knob], width=8).grid(row=row, column=2, sticky="e")
            self._wire(scale, knob)
            for button in (2, 3):
                scale.bind(f"<ButtonPress-{button}>", lambda _event: "break")
                scale.bind(f"<B{button}-Motion>", lambda _event: "break")
                scale.bind(f"<ButtonRelease-{button}>", lambda _event: "break")
        self.effects = tk.BooleanVar(value=tuning.effects_enabled)
        self.checkbox = ttk.Checkbutton(
            self.body, text="Use pitch and speed", variable=self.effects, command=self._effects_changed
        )
        self.checkbox.grid(row=4, column=0, columnspan=2, sticky="w")
        self.reset = ttk.Button(self.body, text="Reset defaults", command=self._reset)
        self.reset.grid(row=4, column=2, sticky="e")
        self.caption = tk.StringVar()
        self.caption_label = ttk.Label(self.body, textvariable=self.caption, foreground="#9a5b00")
        self.warning = tk.StringVar()
        ttk.Label(self.body, textvariable=self.warning, foreground="#9a5b00").grid(
            row=6, column=0, columnspan=3, sticky="w"
        )
        self._render()

    def _wire(self, scale: ttk.Scale, knob: TuningKnob) -> None:
        def moved(_value: str) -> None:
            self._moved(knob)

        def pressed(_event: tk.Event[ttk.Scale]) -> None:
            self._press(knob)

        def released(_event: tk.Event[ttk.Scale]) -> None:
            self._release(knob, mouse=True)

        def key_released(_event: tk.Event[ttk.Scale]) -> None:
            self._release(knob)

        scale.configure(command=moved)
        scale.bind("<ButtonPress-1>", pressed, add="+")
        scale.bind("<ButtonRelease-1>", released, add="+")
        scale.bind("<KeyRelease>", key_released, add="+")

    def select(self, voice_id: VoiceId | None, name: str, *, waiting: bool = False) -> None:
        if voice_id != self._selected:
            self._selected = voice_id
            self._pending = True
            self._dragging = None
            self._last_sent.clear()
        if waiting:
            self._pending = True
            self._dragging = None
        self._voice_name = name
        self._render()

    def update_tuning(self, update: TuningUpdate) -> None:
        if update.voice_id != self._selected:
            return
        self._shown = update
        self._pending = False
        self._render()

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        if self._expanded:
            self.body.grid(row=1, column=0, sticky="ew")
        else:
            self.body.grid_remove()
        self._render()

    def _tick(self, knob: TuningKnob) -> int:
        return round(float(self.scales[knob].get()))

    def _value(self, knob: TuningKnob) -> float:
        return round(self._tick(knob) * KNOBS[knob].step, 2)

    def _moved(self, knob: TuningKnob) -> None:
        if self._rendering or self._pending:
            return
        value = self._value(knob)
        changed = value != default_for(knob, self._shown.preset)
        self.labels[knob].set(format_value(knob, value) + (" *" if changed else ""))

    def _press(self, knob: TuningKnob) -> None:
        if not self.scales[knob].instate(["disabled"]):
            self._dragging = knob

    def _release(self, knob: TuningKnob, *, mouse: bool = False) -> None:
        if mouse and self._dragging != knob:
            self._render()
            return
        if self._dragging is not None and (not mouse or self._dragging != knob):
            return
        if mouse:
            self._dragging = None
        if self._pending or self._selected is None or self.scales[knob].instate(["disabled"]):
            self._render()
            return
        tick = self._tick(knob)
        if tick != self._last_sent.get(knob):
            self._last_sent[knob] = tick
            value = self._value(knob)
            self._shown = replace(
                self._shown, tuning=set_override(self._shown.tuning, knob, value, self._shown.preset)
            )
            self._send(SetTuningValue(self._selected, knob, value))
        self._render()

    def _effects_changed(self) -> None:
        if self._selected is None or self._pending:
            return
        self._shown = replace(
            self._shown, tuning=replace(self._shown.tuning, effects_enabled=self.effects.get())
        )
        self._send(SetEffectsEnabled(self._selected, self.effects.get()))
        self._render()

    def _reset(self) -> None:
        if self._selected is not None and not self._pending:
            self._send(ResetTuning(self._selected))

    def _render(self) -> None:
        tuning, preset = self._shown.tuning, self._shown.preset
        enabled = self._selected is not None and not self._pending
        arrow = "▾" if self._expanded else "▸"
        title = (
            f"Voice tuning: {self._voice_name}"
            if self._selected is not None
            else "Voice tuning (select a voice)"
        )
        changed = tuning != NEUTRAL_TUNING and enabled
        self.header.configure(text=f"{arrow} {title}" + (" — changed" if changed else ""))
        self.effects.set(tuning.effects_enabled)
        overrides = any(override_of(tuning, knob) is not None for knob in KNOBS)
        self.checkbox.state(["!disabled" if enabled else "disabled"])
        self.reset.state(["!disabled" if enabled and overrides else "disabled"])
        self._rendering = True
        for knob, scale in self.scales.items():
            active = enabled and (tuning.effects_enabled or knob not in (TuningKnob.PITCH, TuningKnob.SPEED))
            if not active and self._dragging == knob:
                self._dragging = None  # a disabled scale gets no release; drop the half-made drag
            if knob == self._dragging:
                scale.state(["!disabled"])
                continue
            override = override_of(tuning, knob)
            value = override if override is not None else default_for(knob, preset)
            tick = round(value / KNOBS[knob].step)
            scale.state(["!disabled"])  # ttk::scale ignores `set` while disabled
            scale.set(tick)
            scale.state(["!disabled" if active else "disabled"])
            self._last_sent[knob] = tick
            off = not tuning.effects_enabled and knob in (TuningKnob.PITCH, TuningKnob.SPEED)
            label = ("off" if off else format_value(knob, value)) + (" *" if override is not None else "")
            self.labels[knob].set(label)
        self._rendering = False
        self.caption.set(
            f"* changed from the {preset.value.title()} default (similarity "
            f"{format_value(TuningKnob.SIMILARITY, default_for(TuningKnob.SIMILARITY, preset))}, "
            f"steps {format_value(TuningKnob.STEPS, default_for(TuningKnob.STEPS, preset))})"
        )
        if overrides:
            self.caption_label.grid(row=5, column=0, columnspan=3, sticky="w")
        else:
            self.caption_label.grid_remove()
        warnings = []
        if (tuning.steps or default_for(TuningKnob.STEPS, preset)) > STEPS_WARN_ABOVE:
            warnings.append(f"More than {STEPS_WARN_ABOVE} steps: slower conversion, little audible gain.")
        if tuning.effects_enabled and abs(tuning.pitch_semitones or 0) >= PITCH_WARN_SEMITONES:
            warnings.append("Large pitch shifts can sound robotic.")
        self.warning.set("\n".join(warnings))
