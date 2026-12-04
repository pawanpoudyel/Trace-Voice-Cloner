"""Property test (I1): the gate is never open unless the session is IDLE with the key up and idle."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st
from session_helpers import S, clip

from trace_vc.core.session import (
    CloseGate,
    ConversionDone,
    ConversionFailed,
    EngineFailed,
    EngineReady,
    Event,
    KeyDown,
    KeyPhysicallyUp,
    KeyUp,
    MicLost,
    MicRestored,
    OpenGate,
    PlaybackDone,
    Session,
    Tick,
)

_CHOICES = st.lists(
    st.tuples(
        st.sampled_from(
            [
                "down",
                "up",
                "tick",
                "done",
                "failed",
                "gpufailed",
                "played",
                "miclost",
                "micback",
                "physup",
                "ready",
                "enginefailed",
                "bigjump",
            ]
        ),
        st.floats(min_value=0.0, max_value=6.0),
    ),
    max_size=80,
)


def _make(kind: str, t: float) -> Event:
    return {
        "down": KeyDown(t),
        "up": KeyUp(t),
        "tick": Tick(t),
        "done": ConversionDone(clip()),
        "failed": ConversionFailed("x"),
        "gpufailed": ConversionFailed("oom", gpu_error=True),
        "played": PlaybackDone(),
        "miclost": MicLost(),
        "micback": MicRestored(),
        "physup": KeyPhysicallyUp(),
        "ready": EngineReady(),
        "enginefailed": EngineFailed("x"),
        "bigjump": Tick(t),
    }[kind]


@settings(max_examples=500, deadline=None)
@given(_CHOICES)
def test_gate_never_open_while_busy_or_key_down(steps: list[tuple[str, float]]) -> None:
    session = Session()
    gate_open = False
    now = 0.0
    for kind, delta in steps:
        now += delta * (6.0 if kind == "bigjump" else 1.0)
        event = _make(kind, now)
        if isinstance(event, KeyDown):
            gate_open = False  # the hotkey thread closes the gate before posting KeyDown
        for effect in session.handle(event, now):
            if isinstance(effect, OpenGate):
                gate_open = True
            elif isinstance(effect, CloseGate):
                gate_open = False
        if gate_open:
            assert session.state is S.IDLE
            assert not session.key_down
            assert not (session.converting or session.playing or session.recording)
