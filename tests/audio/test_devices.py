"""Device lookup by role."""

from __future__ import annotations

from fakes.backend import HOST_API, FakeBackend
from fakes.clock import FakeClock
from trace_vc.audio import devices
from trace_vc.audio.backend import DeviceInfo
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


def test_virtual_mic_is_cable_input_never_the_16ch_endpoint() -> None:
    class WithSixteenChannel(FakeBackend):
        def list_devices(self) -> list[DeviceInfo]:
            sixteen = DeviceInfo(9, "CABLE In 16ch (VB-Audio Virtual Cable)", HOST_API, 0, 2, 48000.0)
            return [sixteen, *super().list_devices()]

    backend = WithSixteenChannel(FakeClock())
    virtual_mic = devices.find(backend, DeviceRole.VIRTUAL_MIC)
    assert virtual_mic is not None and virtual_mic.name == "CABLE Input (VB-Audio Virtual Cable)"
    phones = devices.find(backend, DeviceRole.HEADPHONES)
    assert phones is not None and "CABLE" not in phones.name
    only_16ch = FakeBackend(FakeClock(), with_cable=False)
    assert not devices.is_cable_render(
        DeviceInfo(9, "CABLE In 16ch (VB-Audio Virtual Cable)", HOST_API, 0, 2, 48000.0)
    )
    assert devices.find(only_16ch, DeviceRole.VIRTUAL_MIC) is None


def test_real_mic_falls_back_when_default_input_is_the_cable() -> None:
    class CableDefault(FakeBackend):
        def default_input(self) -> DeviceInfo | None:
            return self.list_devices()[3]  # CABLE Output

    real_mic = devices.find(CableDefault(FakeClock()), DeviceRole.REAL_MIC)
    assert real_mic is not None and real_mic.name == "Microphone (Fake Real Mic)"


def test_headphones_candidates_exclude_the_cable_and_inputs() -> None:
    from fakes.backend import FakeBackend
    from fakes.clock import FakeClock
    from trace_vc.audio.devices import list_headphones_candidates

    backend = FakeBackend(FakeClock())
    backend.headphones_names = ["Headphones (Fake)", "Speakers (B)"]
    assert [d.name for d in list_headphones_candidates(backend)] == ["Headphones (Fake)", "Speakers (B)"]
