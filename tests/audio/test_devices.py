"""Device lookup by role."""

from __future__ import annotations

from fakes.backend import FakeBackend
from fakes.clock import FakeClock
from trace_vc.audio import devices
from trace_vc.core.roles import DeviceRole


def test_candidates_exclude_cable_output() -> None:
    names = [d.name for d in devices.list_real_mic_candidates(FakeBackend(FakeClock()))]
    assert names == ["Microphone (Fake Real Mic)"]


def test_cable_present_flag() -> None:
    assert devices.cable_present(FakeBackend(FakeClock()))
    assert not devices.cable_present(FakeBackend(FakeClock(), with_cable=False))


def test_find_roles() -> None:
    backend = FakeBackend(FakeClock())
    vm = devices.find(backend, DeviceRole.VIRTUAL_MIC)
    assert vm is not None and vm.name.startswith("CABLE Input")
    phones = devices.find(backend, DeviceRole.HEADPHONES)
    assert phones is not None and "CABLE" not in phones.name
    assert devices.find(backend, DeviceRole.REAL_MIC, "CABLE Output (VB-Audio Virtual Cable)") is None
    assert devices.find(backend, DeviceRole.VIRTUAL_MIC) is not None
    assert devices.find(FakeBackend(FakeClock(), with_cable=False), DeviceRole.VIRTUAL_MIC) is None
