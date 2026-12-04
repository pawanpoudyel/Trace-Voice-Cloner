"""Hardware tests on the real VB-Cable (acceptance 1, 3, 12). Placeholders; skip without the cable."""

from __future__ import annotations

import pytest

from trace_vc.audio.backend import SoundDeviceBackend
from trace_vc.audio.devices import cable_present

pytestmark = pytest.mark.hw


@pytest.fixture(scope="module")
def real_backend() -> SoundDeviceBackend:
    backend = SoundDeviceBackend()
    if not cable_present(backend):
        pytest.skip("VB-Cable not installed")
    return backend


def test_acceptance_1_passthrough_latency(real_backend: SoundDeviceBackend) -> None:
    """Slice 1: WavMic click train -> gate -> CABLE Input, captured from CABLE Output; measure latency."""
    pytest.skip("slice 1: needs the WavMic-to-real-mic loop on the owner's rig")


def test_acceptance_3_press_edge_leak_window(real_backend: SoundDeviceBackend) -> None:
    """Slice 1: press while a marker plays in passthrough; measure press to last marker sample."""
    pytest.skip("slice 1: needs the real cable press-edge measurement")


def test_acceptance_12_killed_mid_hold_is_silent(real_backend: SoundDeviceBackend) -> None:
    """Slice 1: kill the app while the key is held; CABLE Output must carry silence afterwards."""
    pytest.skip("slice 1: needs a child process killed mid-hold")
