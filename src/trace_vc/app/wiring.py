"""Composition: `build(...)` wires the core, the adapters and the controller from injected boundaries.

System tests pass FakeBackend, a FakeKeyboard-driven listener, FakeClock and a headless UI; `app.main` passes
the real ones. `App.start()` opens the streams and spawns the threads; `App.shutdown()` is the I6 sequence.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from trace_vc.app.controller import Controller
from trace_vc.app.threads import ThreadSet
from trace_vc.audio.backend import StreamBackend
from trace_vc.audio.devices import list_headphones_candidates, list_real_mic_candidates
from trace_vc.audio.engine import AudioEngine
from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.ports import Clock, HotkeyPort
from trace_vc.core.session import EngineFailed, EngineReady, Event, Session
from trace_vc.core.settings import HeadphonesRef, RealMicRef, Settings
from trace_vc.core.types import Chord
from trace_vc.diag import log
from trace_vc.hotkey.rawinput import EdgeSink, GateCloser
from trace_vc.infer.engines import base, fake  # noqa: F401  (importing `fake` registers fake and identity)
from trace_vc.infer.worker import InferenceWorker
from trace_vc.storage import paths
from trace_vc.storage.settings import SettingsStore
from trace_vc.storage.voices import VoiceLibrary
from trace_vc.ui.bridge import Command, UiBridge, UiContext

HotkeyFactory = Callable[[Chord, GateCloser, EdgeSink, Clock], HotkeyPort]
UiFactory = Callable[[UiContext, UiBridge, Callable[[Command], None]], object]

FALLBACK_ENGINE = (
    "identity"  # only for an unknown engine name; seed_vc never falls back (missing models are shown)
)
SLOW_LOAD_ENGINES = frozenset({"seed_vc"})  # engines whose load shows "Loading… (Ns)"
LOADING_TICK_S = 1.0


class _LoadingStatus:
    """Posts "Loading… (Ns)" every second while a slow engine loads; silent once it is ready or failed."""

    def __init__(self, bridge: UiBridge) -> None:
        self._bridge = bridge
        self._lock = threading.Lock()
        self._stopped = threading.Event()

    def run(self) -> None:
        started = time.monotonic()
        while not self._stopped.wait(LOADING_TICK_S):
            with self._lock:
                if self._stopped.is_set():
                    return
                self._bridge.post_status(f"Loading… ({int(time.monotonic() - started)}s)")

    def stop(self) -> None:
        with self._lock:
            self._stopped.set()


class _Inbox:
    """Lets the hotkey listener and the worker post to a controller that is created after them."""

    def __init__(self) -> None:
        self.target: Controller | None = None
        self.loading: _LoadingStatus | None = None

    def edge(self, event: Event, generation: int | None) -> None:
        if self.target is not None:
            self.target.post(event, generation)

    def result(self, event: Event) -> None:
        if self.loading is not None and isinstance(event, EngineReady | EngineFailed):
            self.loading.stop()  # before the controller posts Ready or the failure
        if self.target is not None:
            self.target.post(event)


def _noop_open_folder(folder: Path) -> None:
    log.event("open_folder_ignored")


@dataclass
class App:
    controller: Controller
    audio: AudioEngine
    worker: InferenceWorker
    hotkey: HotkeyPort
    store: SettingsStore
    bridge: UiBridge
    ui: object
    threads: ThreadSet
    engine_name: str
    data_dir: Path
    notices: list[str]
    _controller_thread: threading.Thread | None = None
    _shut_down: bool = False
    loading: _LoadingStatus | None = None

    def start(self, drive_controller: bool = True) -> None:
        """Open the streams, spawn the worker, hotkey and controller threads, start loading the engine.

        Tests pass `drive_controller=False` and call `pump()` themselves for deterministic stepping.
        """
        self.bridge.post_status("Loading…")
        for notice in self.notices:
            self.bridge.post_notice(notice)
            log.event("notice", text=notice[:190])
        self.audio.start(self.controller.settings.real_mic)
        self.controller.report_audio()
        self.threads.spawn("inference", self.worker.run)
        self.threads.spawn("hotkey", self.hotkey.run)
        if self.loading is not None:
            self.threads.spawn("loading-status", self.loading.run)
        self.worker.load(self.engine_name)
        if drive_controller:
            self._controller_thread = self.threads.spawn("controller", self.controller.run)
        log.event("app_started", engine=self.engine_name)

    def pump(self) -> None:
        """Run the controller synchronously once (only when started with `drive_controller=False`)."""
        self.controller.drain()

    def shutdown(self, timeout_s: float = 5.0) -> list[str]:
        """I6: cancel decode, flush settings, stop listener and worker, close streams, join."""
        if self._shut_down:
            return []
        self._shut_down = True
        deadline = time.monotonic() + timeout_s
        self.controller.voices.cancel_adds()
        self.controller.flush_settings()
        if self.loading is not None:
            self.loading.stop()
        self.hotkey.stop()
        self.worker.shutdown()
        self.controller.request_stop()
        if self._controller_thread is not None:
            self.threads.join(self._controller_thread, max(0.0, deadline - time.monotonic()))
        self.audio.stop()
        not_joined = self.threads.join_all(max(0.0, deadline - time.monotonic()))
        log.event("shutdown", not_joined=not_joined)
        return not_joined


def build(
    *,
    engine_name: str | None,
    backend: StreamBackend,
    hotkey_factory: HotkeyFactory,
    clock: Clock,
    ui_factory: UiFactory,
    data_root: Path | None = None,
    policy: Policy = DEFAULT_POLICY,
    open_folder: Callable[[Path], None] = _noop_open_folder,
    threads: ThreadSet | None = None,
    models_dir: Path | None = None,
) -> App:
    """Compose everything. `engine_name=None` means "use settings.engine" (falling back when unregistered)."""
    data_dir = paths.data_dir(data_root)
    store = SettingsStore(data_dir)
    loaded = store.load()
    settings: Settings = loaded.settings
    notices = [] if loaded.notice is None else [loaded.notice]
    name = engine_name or settings.engine
    if name not in base.names():
        notices.append(f"Unknown engine {name!r}; using identity.")
        name = FALLBACK_ENGINE
    models = models_dir if models_dir is not None else paths.models_dir(data_root)
    thread_set = threads if threads is not None else ThreadSet()
    inbox = _Inbox()
    bridge = UiBridge()
    loading = _LoadingStatus(bridge) if name in SLOW_LOAD_ENGINES else None
    inbox.loading = loading
    audio = AudioEngine(backend)
    hotkey = hotkey_factory(settings.hotkey, audio.gate, inbox.edge, clock)
    worker = InferenceWorker(lambda engine: base.create(engine, models), inbox.result, policy)
    controller = Controller(
        session=Session(policy, settings),
        audio=audio,
        worker=worker,
        hotkey=hotkey,
        store=store,
        ui=bridge,
        clock=clock,
        policy=policy,
        engine_name=name,
        data_dir=data_dir,
        open_folder=open_folder,
        voices=VoiceLibrary(paths.voices_dir(data_root), policy),
        spawn=thread_set.spawn,
    )
    inbox.target = controller
    context = UiContext(
        settings=controller.settings,
        real_mics=tuple(RealMicRef(d.name, d.host_api) for d in list_real_mic_candidates(backend)),
        hotkey_name=settings.hotkey.display_name(),
        headphones=tuple(HeadphonesRef(d.name, d.host_api) for d in list_headphones_candidates(backend)),
        voices=tuple(controller.voices.list_voices()),
    )
    ui = ui_factory(context, bridge, controller.command)
    return App(
        controller=controller,
        audio=audio,
        worker=worker,
        hotkey=hotkey,
        store=store,
        bridge=bridge,
        ui=ui,
        threads=thread_set,
        engine_name=name,
        data_dir=data_dir,
        notices=notices,
        loading=loading,
    )
