"""The session state machine (design section 6): Session.handle(event, now) -> effects. Pure.

Design notes (how the pieces fit):
- The visible `SessionState` is *derived* from a few flags (loading, fatal, mic_lost, recording,
  converting, playing, key_down). Handlers only change flags and emit effects; `_settle` derives the
  new state and emits OpenGate / CloseGate / Status on a change. So OpenGate has exactly one source:
  the derived state becoming IDLE, which requires key up, nothing recording/converting/playing (I1).
- Settings are a field: the controller calls `update_settings`. Gains, preset and sounds are read at
  the moment an effect is produced.
- Watchdog: on every Tick while key_down the session emits PollKey. The controller feeds the
  physical answer to `KeyWatchdog.observe`; after `watchdog_ticks` consecutive "up" answers the
  controller posts KeyPhysicallyUp, which the session treats as a synthetic KeyUp.
- PlaybackDone means every enqueued clip has finished (the controller sends it when
  `AudioPort.clips_idle()` turns true). The session then emits ZeroFillClips.
- The hotkey thread (not the session) closes the gate on every KeyDown before posting it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.settings import DEFAULTS, Settings
from trace_vc.core.types import ClonedClip, CueKind, Gain, Preset


class SessionState(Enum):
    LOADING = "loading"
    IDLE = "idle"  # gate open (passthrough)
    RECORDING = "recording"
    RECORDING_OVER_CLIP = "recording_over_clip"
    CONVERTING = "converting"
    CONVERTING_OVER_CLIP = "converting_over_clip"
    PLAYING = "playing"
    HELD_SILENT = "held_silent"  # nothing left to play, key still down
    MIC_LOST = "mic_lost"
    FATAL = "fatal"


# --------------------------------------------------------------------------- events


class Event:
    """Base class of everything posted to the controller queue."""


@dataclass(frozen=True)
class EngineReady(Event):
    """The engine finished (re)loading."""


@dataclass(frozen=True)
class EngineFailed(Event):
    reason: str


@dataclass(frozen=True)
class KeyDown(Event):
    t: float


@dataclass(frozen=True)
class KeyUp(Event):
    t: float


@dataclass(frozen=True)
class Tick(Event):
    now: float


@dataclass(frozen=True)
class ConversionDone(Event):
    clip: ClonedClip


@dataclass(frozen=True)
class ConversionFailed(Event):
    reason: str
    gpu_error: bool = False  # CUDA error / out of memory: worth one engine reload
    verbatim: bool = False  # `reason` is the whole status text (no "Conversion failed:" prefix)


@dataclass(frozen=True)
class PlaybackDone(Event):
    """All enqueued clips finished."""


@dataclass(frozen=True)
class MicLost(Event):
    pass


@dataclass(frozen=True)
class MicRestored(Event):
    pass


@dataclass(frozen=True)
class KeyPhysicallyUp(Event):
    """Watchdog verdict: the hotkey is no longer physically down although no KeyUp arrived."""


# --------------------------------------------------------------------------- effects


class Effect:
    """Base class of everything the controller executes (one handler each, EFFECT001)."""


@dataclass(frozen=True)
class OpenGate(Effect):
    """Passthrough on. Emitted only on a transition to IDLE (key up, nothing busy)."""


@dataclass(frozen=True)
class CloseGate(Effect):
    """Gate silent; emitted when leaving IDLE for LOADING, MIC_LOST or FATAL."""


@dataclass(frozen=True)
class ArmRecorder(Effect):
    """Start filling the take buffer."""


@dataclass(frozen=True)
class EndTake(Effect):
    """Stop recording, copy the take out, zero-fill the take buffer."""


@dataclass(frozen=True)
class DiscardTake(Effect):
    """Stop recording and zero-fill without converting."""


@dataclass(frozen=True)
class SubmitConversion(Effect):
    """Send the take just ended to the inference worker."""

    preset: Preset


@dataclass(frozen=True)
class EnqueueClip(Effect):
    clip: ClonedClip
    virtual_mic_gain: Gain
    headphones_gain: Gain


@dataclass(frozen=True)
class PlayCue(Effect):
    kind: CueKind
    rate: float = 1.0


@dataclass(frozen=True)
class Status(Effect):
    text: str


@dataclass(frozen=True)
class ReloadEngine(Effect):
    """Unload and load the engine; the controller posts EngineReady or EngineFailed."""


@dataclass(frozen=True)
class ZeroFillClips(Effect):
    """Zero-fill finished clip buffers (I3)."""


@dataclass(frozen=True)
class PollKey(Effect):
    """Watchdog request: check whether the hotkey is physically down."""


EVENT_TYPES: tuple[type[Event], ...] = (
    EngineReady,
    EngineFailed,
    KeyDown,
    KeyUp,
    Tick,
    ConversionDone,
    ConversionFailed,
    PlaybackDone,
    MicLost,
    MicRestored,
    KeyPhysicallyUp,
)
EFFECT_TYPES: tuple[type[Effect], ...] = (
    OpenGate,
    CloseGate,
    ArmRecorder,
    EndTake,
    DiscardTake,
    SubmitConversion,
    EnqueueClip,
    PlayCue,
    Status,
    ReloadEngine,
    ZeroFillClips,
    PollKey,
)

GPU_FATAL_TEXT = "GPU problem — restart the app"
_STATE_TEXT: dict[SessionState, str] = {
    SessionState.LOADING: "Loading…",
    SessionState.IDLE: "Ready",
    SessionState.RECORDING: "Recording",
    SessionState.RECORDING_OVER_CLIP: "Recording",
    SessionState.CONVERTING: "Converting",
    SessionState.CONVERTING_OVER_CLIP: "Converting",
    SessionState.PLAYING: "Playing",
    SessionState.HELD_SILENT: "Release the hotkey to resume",
    SessionState.MIC_LOST: "Real mic disconnected",
    SessionState.FATAL: GPU_FATAL_TEXT,
}


def state_text(state: SessionState) -> str:
    """The status line a state shows by default."""
    return _STATE_TEXT[state]


class KeyWatchdog:
    """Counts consecutive 'not physically down' answers to PollKey."""

    def __init__(self, ticks: int = DEFAULT_POLICY.watchdog_ticks) -> None:
        self._ticks = ticks
        self._misses = 0

    def observe(self, is_down: bool) -> bool:
        """Feed one poll answer; True when KeyPhysicallyUp should be posted."""
        self._misses = 0 if is_down else self._misses + 1
        if self._misses >= self._ticks:
            self._misses = 0
            return True
        return False


class Session:
    def __init__(self, policy: Policy = DEFAULT_POLICY, settings: Settings = DEFAULTS) -> None:
        self.policy = policy
        self.settings = settings
        self.key_down = False
        self._loading = True
        self._fatal = False
        self._mic_lost = False
        self._recording = False
        self._converting = False
        self._playing = False
        self._reload_used = False
        self._down_t = 0.0
        self._warn_next: float | None = None
        self._fx: list[Effect] = []
        self._status_set = False
        self.state = SessionState.LOADING

    # -- read-only views used by tests and the controller
    @property
    def converting(self) -> bool:
        return self._converting

    @property
    def playing(self) -> bool:
        """A clip is playing or queued."""
        return self._playing

    @property
    def recording(self) -> bool:
        return self._recording

    def update_settings(self, settings: Settings) -> None:
        """Controller calls this on any settings change; applies to the next effect."""
        self.settings = settings

    # -- main entry
    def handle(self, event: Event, now: float) -> list[Effect]:
        self._fx = []
        self._status_set = False
        previous = self.state
        if isinstance(event, EngineReady):
            self._loading = False
        elif isinstance(event, EngineFailed):
            self._on_engine_failed(event)
        elif isinstance(event, KeyDown):
            self._on_key_down(event.t)
        elif isinstance(event, KeyUp):
            self._on_key_up(event.t)
        elif isinstance(event, KeyPhysicallyUp):
            self._on_key_up(now)
        elif isinstance(event, Tick):
            self._on_tick(event.now)
        elif isinstance(event, ConversionDone):
            self._on_conversion_done(event)
        elif isinstance(event, ConversionFailed):
            self._on_conversion_failed(event)
        elif isinstance(event, PlaybackDone):
            if self._playing:
                self._playing = False
                self._fx.append(ZeroFillClips())
        elif isinstance(event, MicLost):
            self._on_mic_lost()
        elif isinstance(event, MicRestored):
            self._mic_lost = False
        self._settle(previous)
        return self._fx

    # -- handlers
    def _status(self, text: str) -> None:
        self._fx.append(Status(text))
        self._status_set = True

    def _on_engine_failed(self, event: EngineFailed) -> None:
        if self._fatal:
            return
        self._fatal = True
        self._loading = False
        self._drop_recording()
        self._status(f"Engine failed: {event.reason}")

    def _drop_recording(self) -> None:
        if self._recording:
            self._recording = False
            self._fx.append(DiscardTake())

    def _on_key_down(self, t: float) -> None:
        if self.key_down:
            return  # auto-repeat
        self.key_down = True
        self._down_t = t
        self._warn_next = None
        if self._loading or self._fatal or self._mic_lost:
            return
        if self._converting:
            if self.settings.sounds:
                self._fx.append(PlayCue(CueKind.BUSY))
            return
        self._recording = True
        self._fx.append(ArmRecorder())
        if self.settings.sounds:
            self._fx.append(PlayCue(CueKind.TICK))

    def _on_key_up(self, t: float) -> None:
        if not self.key_down:
            return
        self.key_down = False
        if not self._recording:
            return
        self._recording = False
        if t - self._down_t < self.policy.min_hold_s:
            self._fx.append(DiscardTake())
        else:
            self._submit()

    def _submit(self) -> None:
        self._fx.append(EndTake())
        self._fx.append(SubmitConversion(self.settings.preset))
        self._converting = True

    def _on_tick(self, now: float) -> None:
        if self.key_down:
            self._fx.append(PollKey())
        if not self._recording:
            return
        elapsed = now - self._down_t
        p = self.policy
        if elapsed >= p.max_take_s:
            self._recording = False
            self._submit()  # key_down stays True
        elif elapsed >= p.warn_from_s and (self._warn_next is None or now >= self._warn_next):
            frac = (elapsed - p.warn_from_s) / (p.max_take_s - p.warn_from_s)
            rate = 1.0 + (p.warn_max_rate - 1.0) * frac
            self._fx.append(PlayCue(CueKind.WARN, rate))  # always, even with sounds off
            self._warn_next = now + p.warn_base_interval_s / rate

    def _on_conversion_done(self, event: ConversionDone) -> None:
        if not self._converting:
            return
        self._converting = False
        if self._fatal:
            return
        self._reload_used = False
        self._playing = True
        self._fx.append(
            EnqueueClip(event.clip, self.settings.gain.virtual_mic, self.settings.gain.headphones)
        )

    def _on_conversion_failed(self, event: ConversionFailed) -> None:
        if not self._converting:
            return
        self._converting = False
        if not event.gpu_error:
            self._status(event.reason if event.verbatim else f"Conversion failed: {event.reason}")
        elif self._reload_used:
            self._fatal = True
            self._status(GPU_FATAL_TEXT)
        else:
            self._reload_used = True
            self._loading = True
            self._fx.append(ReloadEngine())
            self._status("Reloading the engine…")

    def _on_mic_lost(self) -> None:
        self._mic_lost = True
        self._drop_recording()

    # -- state derivation
    def _derive(self) -> SessionState:
        if self._fatal:
            return SessionState.FATAL
        if self._loading:
            return SessionState.LOADING
        if self._mic_lost:
            return SessionState.MIC_LOST
        if self._recording:
            return SessionState.RECORDING_OVER_CLIP if self._playing else SessionState.RECORDING
        if self._converting:
            return SessionState.CONVERTING_OVER_CLIP if self._playing else SessionState.CONVERTING
        if self._playing:
            return SessionState.PLAYING
        if self.key_down:
            return SessionState.HELD_SILENT
        return SessionState.IDLE

    def _settle(self, previous: SessionState) -> None:
        new = self._derive()
        self.state = new
        if new is previous:
            return
        if new is SessionState.IDLE:
            self._fx.append(OpenGate())
        elif previous is SessionState.IDLE and new in (
            SessionState.LOADING,
            SessionState.MIC_LOST,
            SessionState.FATAL,
        ):
            self._fx.append(CloseGate())
        if not self._status_set:
            self._fx.append(Status(_STATE_TEXT[new]))
