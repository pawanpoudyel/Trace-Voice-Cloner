"""The Tk window on a withdrawn root: pump shows updates, close sends Quit (skips if Tk cannot start)."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import pytest

from trace_vc.core.settings import HeadphonesRef, RealMicRef, Settings
from trace_vc.core.types import VoiceId
from trace_vc.ui.bridge import (
    AddVoice,
    CancelHotkeyCapture,
    CaptureHotkey,
    ErrorUpdate,
    HotkeyUpdate,
    Quit,
    RemoveVoice,
    SelectVoice,
    SetHeadphones,
    UiBridge,
    UiContext,
    VoicesUpdate,
)
from trace_vc.ui.window import Window


def _last(sent: list[object]) -> object:
    return sent[-1]


def _root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    return root


def test_window_shows_updates_and_sends_commands() -> None:
    root = _root()
    sent: list[object] = []
    bridge = UiBridge()
    context = UiContext(Settings(), (RealMicRef("Mic A", "Windows WASAPI"),), "F9")
    window = Window(root, context, bridge, sent.append)
    bridge.post_status("Ready")
    bridge.post_notice("VB-Cable not installed")
    window.pump_once()
    assert window.status.get() == "Ready"
    assert window.notice.get() == "VB-Cable not installed"
    assert window.hotkey_label.get() == "F9"
    window.sounds.set(False)
    root.update()
    window.close()
    assert sent == [Quit()]


def _window(sent: list[object], context: UiContext | None = None) -> tuple[tk.Tk, UiBridge, Window]:
    root = _root()
    bridge = UiBridge()
    ctx = context or UiContext(
        Settings(),
        (),
        "F9",
        headphones=(HeadphonesRef("Speakers (A)", "Windows WASAPI"),),
        voices=((VoiceId("v_0123456789ab"), "Ada"),),
    )
    return root, bridge, Window(root, ctx, bridge, sent.append)


def test_headphones_dropdown_starts_with_system_default() -> None:
    sent: list[object] = []
    root, _bridge, window = _window(sent)
    assert list(window.headphones_box["values"]) == ["System default", "Speakers (A)"]
    assert window.headphones_choice.get() == "System default"
    window.headphones_choice.set("Speakers (A)")
    window._on_headphones()
    window.headphones_choice.set("System default")
    window._on_headphones()
    assert sent == [SetHeadphones(HeadphonesRef("Speakers (A)", "Windows WASAPI")), SetHeadphones(None)]
    root.destroy()


def test_voice_add_remove_confirm_and_cancel() -> None:
    sent: list[object] = []
    root, bridge, window = _window(sent)
    assert list(window.voice_box["values"]) == ["Ada"] and window.remove_button.instate(["disabled"])
    window.voice_choice.set("Ada")
    window._on_voice()
    assert _last(sent) == SelectVoice(VoiceId("v_0123456789ab"))
    window.confirm_remove = lambda name: False  # cancelled: nothing changes
    window.on_remove()
    assert sent == [SelectVoice(VoiceId("v_0123456789ab"))] and window.voice_choice.get() == "Ada"
    window.confirm_remove = lambda name: True
    window.on_remove()
    assert _last(sent) == RemoveVoice(VoiceId("v_0123456789ab"))
    bridge.post(VoicesUpdate((), None))  # the controller's answer: no selection left
    window.pump_once()
    assert window.voice_choice.get() == "" and list(window.voice_box["values"]) == []
    window.ask_open_file = lambda: "C:/clips/narrator.mp3"
    window.ask_name = lambda suggestion: suggestion.upper()
    window.on_add()
    assert _last(sent) == AddVoice("NARRATOR", Path("C:/clips/narrator.mp3"))
    window.ask_open_file = lambda: ""
    window.on_add()
    assert len(sent) == 3
    shown: list[str] = []
    window.show_error = shown.append
    bridge.post(ErrorUpdate("Clip needs at least 5 seconds of speech"))
    window.pump_once()
    assert shown == ["Clip needs at least 5 seconds of speech"]
    root.destroy()


def test_set_hotkey_dialog_flow() -> None:
    sent: list[object] = []
    root, bridge, window = _window(sent)
    window.on_set_hotkey()
    assert sent == [CaptureHotkey()] and window._dialog is not None
    assert "Press the key" in window._dialog.text.get()
    bridge.post(HotkeyUpdate("Ctrl+Shift+V", captured=True))
    window.pump_once()
    assert window.hotkey_label.get() == "Ctrl+Shift+V"
    assert window._dialog.text.get() == "Hotkey set to Ctrl+Shift+V"
    window._dialog.close()
    window.on_set_hotkey()
    window._dialog.cancel()
    assert _last(sent) == CancelHotkeyCapture() and window._dialog.closed
    root.destroy()
