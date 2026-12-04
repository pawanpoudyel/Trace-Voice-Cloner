"""The controller (T-ctl): queue -> Session -> effects -> ports. Every decision lives in `core.session`.

One thread owns a `queue.Queue` of envelopes (core events from the hotkey listener, the worker and itself;
commands from the window). Per loop it also emits `Tick(clock.now())`, turns `AudioPort.clips_idle()` into
`PlaybackDone`, turns the real-mic stream state into `MicLost`/`MicRestored`, and feeds the key watchdog.
A KeyDown envelope carries the press generation from `gate.close()`; it is noted on the audio engine BEFORE
`Session.handle`, so an `OpenGate` computed from older state can never reopen the gate (see audio.rt.gate).
`EFFECT_HANDLERS` is a plain lookup table (EFFECT001): one handler per Effect, each just calls a port.
"""

from __future__ import annotations

import dataclasses
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trace_vc.audio.engine import AudioEngine
from trace_vc.core.policy import Policy
from trace_vc.core.ports import Clock, HotkeyPort, SettingsStore
from trace_vc.core.session import (
    ArmRecorder,
    CloseGate,
    ConversionFailed,
    DiscardTake,
    Effect,
    EndTake,
    EnqueueClip,
    Event,
    KeyDown,
    KeyPhysicallyUp,
    KeyWatchdog,
    MicLost,
    MicRestored,
    OpenGate,
    PlaybackDone,
    PlayCue,
    PollKey,
    ReloadEngine,
    Session,
    Status,
    SubmitConversion,
    Tick,
    ZeroFillClips,
)
from trace_vc.core.settings import Gains, Settings
from trace_vc.core.types import Preset, Take, VoiceId, parse_voice_id
from trace_vc.diag import log
from trace_vc.infer.worker import ConversionJob, InferenceWorker
from trace_vc.storage import atomic
from trace_vc.ui import bridge
from trace_vc.ui.bridge import Command, UiBridge

PLACEHOLDER_VOICE_ID: VoiceId = parse_voice_id("v_000000000000")  # fake/identity engines need no real voice
ENGINES_WITHOUT_VOICE = frozenset({"fake", "identity"})
MIC_RETRY_S = 2.0  # design section 6: MicLost -> retry every 2 s
LOG_TEXT_MAX = 190


@dataclass(frozen=True)
class Envelope:
    item: Event | Command
    generation: int | None = None


class Controller:
    def __init__(
        self,
        *,
        session: Session,
        audio: AudioEngine,
        worker: InferenceWorker,
        hotkey: HotkeyPort,
        store: SettingsStore,
        ui: UiBridge,
        clock: Clock,
        policy: Policy,
        engine_name: str,
        data_dir: Path,
        open_folder: Callable[[Path], None],
    ) -> None:
        self.session = session
        self.audio = audio
        self.worker = worker
        self.hotkey = hotkey
        self.store = store
        self.ui = ui
        self.clock = clock
        self.policy = policy
        self.engine_name = engine_name
        self.data_dir = data_dir
        self.open_folder = open_folder
        self.take: Take | None = None
        self.engines_without_voice = ENGINES_WITHOUT_VOICE  # engines that need no target voice (dev/test)
        self.watchdog = KeyWatchdog(policy.watchdog_ticks)
        self._queue: queue.Queue[Envelope] = queue.Queue()
        self._stop = threading.Event()
        self._last_tick: float | None = None
        self._last_retry = 0.0
        self._mic_ok = True
        self._last_notices: tuple[str, ...] = ()
        self._state = session.state

    @property
    def settings(self) -> Settings:
        return self.session.settings

    # ------------------------------------------------------------------ posting (any thread)
    def post(self, event: Event, generation: int | None = None) -> None:
        self._queue.put_nowait(Envelope(event, generation))

    def command(self, command: Command) -> None:
        self._queue.put_nowait(Envelope(command))

    def request_stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ loop (controller thread)
    def run(self) -> None:
        while not self._stop.is_set():
            self.run_once(self.policy.tick_s)

    def run_once(self, timeout_s: float = 0.0) -> None:
        """Handle one queued envelope (waiting up to `timeout_s`), then the periodic housekeeping."""
        try:
            envelope: Envelope | None = (
                self._queue.get(timeout=timeout_s) if timeout_s else self._queue.get_nowait()
            )
        except queue.Empty:
            envelope = None
        if envelope is not None:
            self._guarded(self._dispatch, envelope)
        self._guarded(self._housekeeping)

    def drain(self) -> None:
        """Handle everything queued right now, then housekeeping once (synchronous driving for tests)."""
        while not self._queue.empty():
            self.run_once()
        self.run_once()

    def _guarded(self, step: Callable[..., None], *args: Any) -> None:
        try:
            step(*args)
        except Exception as exc:  # the loop must survive a bug; the gate stays closed or as it was
            log.event("controller_error", error=type(exc).__name__, text=str(exc)[:LOG_TEXT_MAX])
            self.ui.post_notice(f"Internal error: {type(exc).__name__}")

    def _dispatch(self, envelope: Envelope) -> None:
        item = envelope.item
        if isinstance(item, Command):
            self._on_command(item)
            return
        if isinstance(item, KeyDown):
            if envelope.generation is not None:
                self.audio.note_press_generation(envelope.generation)  # BEFORE Session.handle
            self.watchdog = KeyWatchdog(self.policy.watchdog_ticks)
        self.handle(item)

    def handle(self, event: Event) -> None:
        for effect in self.session.handle(event, self.clock.now()):
            EFFECT_HANDLERS[type(effect)](self, effect)
        if self.session.state is not self._state:
            self._state = self.session.state
            log.event("state", state=self._state.value)
            self.ui.post_state(self._state)

    @property
    def busy(self) -> bool:
        return self.session.converting or self.session.playing or self.session.recording

    def _housekeeping(self) -> None:
        now = self.clock.now()
        if self._last_tick is None or now - self._last_tick >= self.policy.tick_s - 1e-3:
            self._last_tick = now
            self.handle(Tick(now))
        if self.session.playing and self.audio.clips_idle():
            self.handle(PlaybackDone())
        self._poll_real_mic(now)
        if not self.busy and self.audio.apply_deferred_reopen():
            self.report_audio()

    def _poll_real_mic(self, now: float) -> None:
        active = self.audio.real_mic_active()
        if active != self._mic_ok:
            self._mic_ok = active
            self.handle(MicRestored() if active else MicLost())
        if not active and now - self._last_retry >= MIC_RETRY_S:
            self._last_retry = now
            if not self.busy:
                self.audio.reopen(self.settings.real_mic)
                self.report_audio()

    def report_audio(self) -> None:
        """Show what the audio engine could not open (VB-Cable missing, ...) once per change."""
        messages = self.audio.stats().messages
        if messages != self._last_notices:
            self._last_notices = messages
            for message in messages:
                self.ui.post_notice(message)
            log.event("audio_opened", notes="; ".join(messages)[:LOG_TEXT_MAX])

    # ------------------------------------------------------------------ commands
    def _on_command(self, command: Command) -> None:
        settings = self.settings
        if isinstance(command, bridge.SetRealMic):
            self._apply(dataclasses.replace(settings, real_mic=command.real_mic))
            self.audio.reopen(command.real_mic, busy=self.busy or self.session.key_down)
            self.report_audio()
        elif isinstance(command, bridge.SetPreset):
            self._apply(dataclasses.replace(settings, preset=command.preset))
        elif isinstance(command, bridge.SetVirtualMicGain):
            gains = Gains(virtual_mic=command.gain, headphones=settings.gain.headphones)
            self._apply(dataclasses.replace(settings, gain=gains))
        elif isinstance(command, bridge.SetHeadphonesGain):
            gains = Gains(virtual_mic=settings.gain.virtual_mic, headphones=command.gain)
            self._apply(dataclasses.replace(settings, gain=gains))
        elif isinstance(command, bridge.SetSounds):
            self._apply(dataclasses.replace(settings, sounds=command.enabled))
        elif isinstance(command, bridge.OpenDataFolder):
            atomic.make_dir(self.data_dir)
            self.open_folder(self.data_dir)
        elif isinstance(command, bridge.Quit):
            self._stop.set()

    def _apply(self, settings: Settings) -> None:
        self.session.update_settings(settings)
        self.flush_settings()

    def flush_settings(self) -> None:
        """Save now (every change is saved immediately, and again at shutdown)."""
        try:
            self.store.save(self.settings)
        except OSError as exc:
            log.event("settings_save_failed", error=type(exc).__name__)
            self.ui.post_notice("Could not save settings")

    # ------------------------------------------------------------------ conversion
    def submit_conversion(self, preset: Preset) -> None:
        """Send the take from the preceding EndTake to the worker; any refusal becomes ConversionFailed."""
        take, self.take = self.take, None
        voice = self.settings.voice_id
        if voice is None and self.engine_name in self.engines_without_voice:
            voice = PLACEHOLDER_VOICE_ID
        refusal = None
        if take is None:
            refusal = "no take to convert"
        elif voice is None:
            refusal = "no voice selected"
        elif not self.worker.submit(ConversionJob(take, voice, preset)):
            refusal = "the converter is busy"
        if refusal is not None:
            if take is not None:
                take.samples[:] = 0.0
            self.post(ConversionFailed(refusal))

    def poll_physical_key(self) -> None:
        if self.watchdog.observe(self.hotkey.is_physically_down(self.settings.hotkey.vks)):
            self.post(KeyPhysicallyUp())


# --------------------------------------------------------------------------- the effect table (EFFECT001)


def _open_gate(c: Controller, e: OpenGate) -> None:
    c.audio.open_gate()


def _close_gate(c: Controller, e: CloseGate) -> None:
    c.audio.close_gate()


def _arm_recorder(c: Controller, e: ArmRecorder) -> None:
    c.audio.begin_take()


def _end_take(c: Controller, e: EndTake) -> None:
    c.take = c.audio.end_take()


def _discard_take(c: Controller, e: DiscardTake) -> None:
    c.audio.discard_take()


def _submit_conversion(c: Controller, e: SubmitConversion) -> None:
    c.submit_conversion(e.preset)


def _enqueue_clip(c: Controller, e: EnqueueClip) -> None:
    c.audio.enqueue_clip(e.clip, e.virtual_mic_gain, e.headphones_gain)


def _play_cue(c: Controller, e: PlayCue) -> None:
    c.audio.cue(e.kind, e.rate)


def _status(c: Controller, e: Status) -> None:
    c.ui.post_status(e.text)
    log.event("status", text=e.text[:LOG_TEXT_MAX])


def _reload_engine(c: Controller, e: ReloadEngine) -> None:
    c.worker.load(c.engine_name)


def _zero_fill_clips(c: Controller, e: ZeroFillClips) -> None:
    c.audio.zero_fill_clips()


def _poll_key(c: Controller, e: PollKey) -> None:
    c.poll_physical_key()


EFFECT_HANDLERS: dict[type[Effect], Callable[[Controller, Any], None]] = {
    OpenGate: _open_gate,
    CloseGate: _close_gate,
    ArmRecorder: _arm_recorder,
    EndTake: _end_take,
    DiscardTake: _discard_take,
    SubmitConversion: _submit_conversion,
    EnqueueClip: _enqueue_clip,
    PlayCue: _play_cue,
    Status: _status,
    ReloadEngine: _reload_engine,
    ZeroFillClips: _zero_fill_clips,
    PollKey: _poll_key,
}

__all__ = ["EFFECT_HANDLERS", "PLACEHOLDER_VOICE_ID", "Controller"]
