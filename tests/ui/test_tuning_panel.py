"""The tuning panel routes gestures and controller updates on the Tk thread."""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Iterator
from tkinter import ttk

import pytest

from trace_vc.core.settings import Settings, VoiceTuning
from trace_vc.core.tuning import KNOBS, TuningKnob
from trace_vc.core.types import Preset, VoiceId
from trace_vc.ui.bridge import (
    ResetTuning,
    SelectVoice,
    SetEffectsEnabled,
    SetTuningValue,
    TuningUpdate,
    UiBridge,
    UiContext,
    VoicesUpdate,
)
from trace_vc.ui.window import Window

ADA = VoiceId("v_0123456789ab")
BEN = VoiceId("v_ba9876543210")
PanelFixture = tuple[tk.Tk, Window, UiBridge, list[object]]


@pytest.fixture
def panel() -> Iterator[PanelFixture]:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    sent: list[object] = []
    bridge = UiBridge()
    context = UiContext(Settings(voice_id=ADA), (), "F9", voices=((ADA, "Ada"), (BEN, "Ben")))
    window = Window(root, context, bridge, sent.append)
    yield root, window, bridge, sent
    root.destroy()


def _binding(widget: ttk.Scale, sequence: str) -> None:
    """Run the registered widget binding even while its root is withdrawn."""
    script = widget.bind(sequence)
    assert script
    script = script.replace("%W", str(widget)).replace("%K", "Right")
    script = re.sub(r"%[A-Za-z#]", "0", script)
    widget.tk.eval(script)


def _update(window: Window, bridge: UiBridge, tuning: VoiceTuning, preset: Preset = Preset.LIGHT) -> None:
    bridge.post(TuningUpdate(ADA, tuning, preset))
    window.pump_once()


def test_construction_and_no_voice(panel: PanelFixture) -> None:
    _root, window, bridge, sent = panel
    tuning = window.tuning_panel
    assert sent == []
    assert tuning.labels[TuningKnob.STEPS].get() == "10"
    window.set_voices(((ADA, "Ada"), (BEN, "Ben")), None)
    bridge.post(TuningUpdate(None, VoiceTuning(), Preset.LIGHT))
    window.pump_once()
    assert "select a voice" in tuning.header.cget("text")
    assert all(scale.instate(["disabled"]) for scale in tuning.scales.values())
    assert tuning.checkbox.instate(["disabled"]) and tuning.reset.instate(["disabled"])


def test_initial_values_from_context() -> None:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    sent: list[object] = []
    settings = Settings(voice_id=ADA, tuning=((ADA, VoiceTuning(pitch_semitones=2.0)),))
    window = Window(root, UiContext(settings, (), "F9", voices=((ADA, "Ada"),)), UiBridge(), sent.append)
    assert window.tuning_panel.labels[TuningKnob.PITCH].get() == "+2.0 st *"
    assert "changed" in window.tuning_panel.header.cget("text")
    assert sent == []
    root.destroy()


def test_release_drag_and_stale_update(panel: PanelFixture) -> None:
    _root, window, bridge, sent = panel
    tuning = window.tuning_panel
    scale = tuning.scales[TuningKnob.SIMILARITY]
    _binding(scale, "<ButtonPress-1>")
    scale.set(17.4)
    _update(window, bridge, VoiceTuning())
    assert round(scale.get()) == 17
    _binding(scale, "<KeyRelease>")
    assert sent == []
    _binding(scale, "<ButtonRelease-1>")
    _binding(scale, "<ButtonRelease-1>")
    assert sent == [SetTuningValue(ADA, TuningKnob.SIMILARITY, 0.85)]


def test_keyboard_uses_ttk_class_binding(panel: PanelFixture) -> None:
    _root, window, _bridge, sent = panel
    scale = window.tuning_panel.scales[TuningKnob.PITCH]
    script = scale.bind_class("TScale", "<<NextChar>>")
    assert script
    scale.tk.eval(script.replace("%W", str(scale)))
    _binding(scale, "<KeyRelease>")
    assert sent == [SetTuningValue(ADA, TuningKnob.PITCH, KNOBS[TuningKnob.PITCH].step)]
    _binding(scale, "<KeyRelease>")
    assert len(sent) == 1


def test_selection_ack_and_stray_update(panel: PanelFixture) -> None:
    _root, window, bridge, sent = panel
    tuning = window.tuning_panel
    window.voice_choice.set("Ben")
    window._on_voice()
    assert sent == [SelectVoice(BEN)]
    assert tuning.checkbox.instate(["disabled"])
    bridge.post(TuningUpdate(ADA, VoiceTuning(pitch_semitones=6), Preset.LIGHT))
    window.pump_once()
    assert tuning.checkbox.instate(["disabled"])
    bridge.post(VoicesUpdate(((ADA, "Ada"), (BEN, "Ben")), BEN, selection_ack=True))
    bridge.post(TuningUpdate(BEN, VoiceTuning(pitch_semitones=2), Preset.QUALITY))
    window.pump_once()
    assert not tuning.checkbox.instate(["disabled"])
    assert tuning.labels[TuningKnob.PITCH].get() == "+2.0 st *"
    assert tuning.labels[TuningKnob.STEPS].get() == "30"


def test_old_drag_cannot_commit_after_voice_switch(panel: PanelFixture) -> None:
    _root, window, bridge, sent = panel
    scale = window.tuning_panel.scales[TuningKnob.SIMILARITY]
    _binding(scale, "<ButtonPress-1>")
    window.voice_choice.set("Ben")
    window._on_voice()
    bridge.post(VoicesUpdate(((ADA, "Ada"), (BEN, "Ben")), BEN, selection_ack=True))
    bridge.post(TuningUpdate(BEN, VoiceTuning(), Preset.LIGHT))
    window.pump_once()
    scale.set(17)
    _binding(scale, "<ButtonRelease-1>")
    assert sent == [SelectVoice(BEN)]
    assert round(scale.get()) == round(0.7 / KNOBS[TuningKnob.SIMILARITY].step)


def test_queued_voice_refresh_does_not_lose_pending_selection(panel: PanelFixture) -> None:
    _root, window, bridge, sent = panel
    window.voice_choice.set("Ben")
    window._on_voice()
    bridge.post(VoicesUpdate(((ADA, "Ada"), (BEN, "Ben")), ADA))
    bridge.post(TuningUpdate(ADA, VoiceTuning(pitch_semitones=6), Preset.LIGHT))
    bridge.post(VoicesUpdate(((ADA, "Ada"), (BEN, "Ben")), BEN, selection_ack=True))
    bridge.post(TuningUpdate(BEN, VoiceTuning(pitch_semitones=2), Preset.LIGHT))
    window.pump_once()
    assert sent == [SelectVoice(BEN)]
    assert window.voice_choice.get() == "Ben"
    assert window.tuning_panel.labels[TuningKnob.PITCH].get() == "+2.0 st *"
    assert not window.tuning_panel.checkbox.instate(["disabled"])


def test_authoritative_refresh_restores_rapid_selection(panel: PanelFixture) -> None:
    _root, window, bridge, sent = panel
    cara = VoiceId("v_abcdef123456")
    window.voice_choice.set("Ben")
    window._on_voice()
    window.voice_choice.set("Ada")
    window._on_voice()
    bridge.post(TuningUpdate(ADA, VoiceTuning(steps=20), Preset.LIGHT))
    bridge.post(VoicesUpdate(((ADA, "Ada"), (BEN, "Ben")), BEN, selection_ack=True))
    bridge.post(TuningUpdate(BEN, VoiceTuning(), Preset.LIGHT))
    bridge.post(VoicesUpdate(((ADA, "Ada"), (BEN, "Ben"), (cara, "Cara")), cara))
    bridge.post(TuningUpdate(cara, VoiceTuning(pitch_semitones=6), Preset.LIGHT))
    window.pump_once()
    assert window.voice_choice.get() == "Ada"
    assert window.tuning_panel.checkbox.instate(["disabled"])
    assert all(scale.instate(["disabled"]) for scale in window.tuning_panel.scales.values())
    bridge.post(VoicesUpdate(((ADA, "Ada"), (BEN, "Ben"), (cara, "Cara")), ADA, selection_ack=True))
    bridge.post(TuningUpdate(ADA, VoiceTuning(pitch_semitones=2), Preset.LIGHT))
    window.pump_once()
    assert sent == [SelectVoice(BEN), SelectVoice(ADA)]
    assert window.voice_choice.get() == "Ada"
    assert window.tuning_panel.labels[TuningKnob.PITCH].get() == "+2.0 st *"
    assert not window.tuning_panel.checkbox.instate(["disabled"])


def test_effects_off_during_drag_and_reset(panel: PanelFixture) -> None:
    _root, window, bridge, sent = panel
    tuning = window.tuning_panel
    _update(window, bridge, VoiceTuning(pitch_semitones=2))
    scale = tuning.scales[TuningKnob.PITCH]
    _binding(scale, "<ButtonPress-1>")
    scale.set(8)
    tuning.checkbox.invoke()
    assert sent == [SetEffectsEnabled(ADA, False)]
    _binding(scale, "<ButtonRelease-1>")
    assert sent == [SetEffectsEnabled(ADA, False)]
    assert scale.instate(["disabled"]) and round(scale.get()) == 4
    assert tuning.labels[TuningKnob.PITCH].get() == "off *"
    assert tuning.labels[TuningKnob.SPEED].get() == "off"
    assert not tuning.scales[TuningKnob.SIMILARITY].instate(["disabled"])
    tuning.reset.invoke()
    assert sent[-1] == ResetTuning(ADA)
    _update(window, bridge, VoiceTuning(effects_enabled=False))
    assert not tuning.effects.get() and tuning.reset.instate(["disabled"])
    assert tuning.labels[TuningKnob.PITCH].get() == "off"
    assert "changed" in tuning.header.cget("text")


def test_caption_preset_collapse_and_warnings(panel: PanelFixture) -> None:
    _root, window, bridge, _sent = panel
    tuning = window.tuning_panel
    assert tuning.body.winfo_manager() == ""
    tuning.header.invoke()
    assert tuning.body.winfo_manager() == "grid"
    tuning.header.invoke()
    assert tuning.body.winfo_manager() == ""
    _update(window, bridge, VoiceTuning(), Preset.QUALITY)
    assert tuning.labels[TuningKnob.STEPS].get() == "30"
    assert "Quality" in tuning.caption.get() and tuning.caption_label.winfo_manager() == ""
    _update(window, bridge, VoiceTuning(steps=30, pitch_semitones=5.5))
    assert tuning.warning.get() == "" and tuning.caption_label.winfo_manager() == "grid"
    _update(window, bridge, VoiceTuning(steps=31, pitch_semitones=-6))
    assert "More than 30 steps" in tuning.warning.get() and "robotic" in tuning.warning.get()
    _update(window, bridge, VoiceTuning(steps=31, pitch_semitones=-6, effects_enabled=False))
    assert "robotic" not in tuning.warning.get()


def test_middle_and_right_buttons_block_class_binding(panel: PanelFixture) -> None:
    _root, window, _bridge, _sent = panel
    scale = window.tuning_panel.scales[TuningKnob.SPEED]
    for button in (2, 3):
        for sequence in (f"<ButtonPress-{button}>", f"<B{button}-Motion>", f"<ButtonRelease-{button}>"):
            assert "break" in scale.bind(sequence)
