"""The Tk window on a withdrawn root: pump shows updates, close sends Quit (skips if Tk cannot start)."""

from __future__ import annotations

import tkinter as tk

import pytest

from trace_vc.core.settings import RealMicRef, Settings
from trace_vc.ui.bridge import Command, Quit, UiBridge, UiContext
from trace_vc.ui.window import Window


def _root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    return root


def test_window_shows_updates_and_sends_commands() -> None:
    root = _root()
    sent: list[Command] = []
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
