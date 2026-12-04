"""Device enumeration by role. Refuses the cable ends as real mic or headphones."""

from __future__ import annotations

from trace_vc.audio.backend import DeviceInfo, StreamBackend
from trace_vc.core.roles import VB_CABLE_CAPTURE_NAME, VB_CABLE_RENDER_NAME, DeviceRole

PREFERRED_HOST_API = "WASAPI"


def is_cable_capture(info: DeviceInfo) -> bool:
    return VB_CABLE_CAPTURE_NAME in info.name


def is_cable_render(info: DeviceInfo) -> bool:
    return VB_CABLE_RENDER_NAME in info.name


def list_real_mic_candidates(backend: StreamBackend) -> list[DeviceInfo]:
    """WASAPI inputs that may serve as the real mic (never the cable's own capture end)."""
    return [
        d
        for d in backend.list_devices()
        if d.max_input_channels > 0 and PREFERRED_HOST_API in d.host_api and not is_cable_capture(d)
    ]


def list_headphones_candidates(backend: StreamBackend) -> list[DeviceInfo]:
    """WASAPI outputs the owner may pick as headphones (never the cable's own render end)."""
    return [
        d
        for d in backend.list_devices()
        if d.max_output_channels > 0 and PREFERRED_HOST_API in d.host_api and not is_cable_render(d)
    ]


def cable_present(backend: StreamBackend) -> bool:
    return any(is_cable_render(d) and d.max_output_channels > 0 for d in backend.list_devices())


def find(
    backend: StreamBackend, role: DeviceRole, name: str | None = None, host_api: str | None = None
) -> DeviceInfo | None:
    """Resolve a role to a device. REAL_MIC: by name and host API, or the default input if `name` is None
    (the first real mic when there is no default or it is the cable)."""
    if role is DeviceRole.REAL_MIC:
        if name is None:
            default = backend.default_input()
            if default is not None and not is_cable_capture(default):
                return default
            # No default input, or CABLE Output is the default recording device: take the first real mic.
            candidates = list_real_mic_candidates(backend)
            return candidates[0] if candidates else None
        for d in list_real_mic_candidates(backend):
            if d.name == name and (host_api is None or d.host_api == host_api):
                return d
        return None
    if role is DeviceRole.VIRTUAL_MIC:
        return next(
            (
                d
                for d in backend.list_devices()
                if is_cable_render(d) and d.max_output_channels > 0 and PREFERRED_HOST_API in d.host_api
            ),
            None,
        )
    if name is not None:  # HEADPHONES by name; None = the system default below
        return next(
            (
                d
                for d in list_headphones_candidates(backend)
                if d.name == name and (host_api is None or d.host_api == host_api)
            ),
            None,
        )
    default_out = backend.default_output()
    if default_out is not None and not is_cable_render(default_out):
        return default_out
    return next(
        (
            d
            for d in backend.list_devices()
            if d.max_output_channels > 0 and PREFERRED_HOST_API in d.host_api and not is_cable_render(d)
        ),
        None,
    )
