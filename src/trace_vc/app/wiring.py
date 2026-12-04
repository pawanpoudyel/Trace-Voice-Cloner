"""Composition: `build(...)` wires the core, the adapters and the controller from injected boundaries.

System tests pass FakeBackend, a FakeKeyboard-driven listener, FakeClock and a headless UI; `app.main` passes
the real ones. `App.start()` opens the streams and spawns the threads; `App.shutdown()` is the I6 sequence.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from trace_vc.app.controller import Controller
from trace_vc.app.threads import ThreadSet
from trace_vc.audio.backend import StreamBackend
from trace_vc.audio.devices import list_real_mic_candidates
from trace_vc.audio.engine import AudioEngine
from trace_vc.core.policy import DEFAULT_POLICY, Policy
from trace_vc.core.ports import Clock, HotkeyPort
from trace_vc.core.session import Event, Session
from trace_vc.core.settings import RealMicRef, Settings
from trace_vc.core.types import Chord
from trace_vc.diag import log
from trace_vc.hotkey.rawinput import EdgeSink, GateCloser
from trace_vc.infer.engines import base, fake  # noqa: F401  (importing `fake` registers fake and identity)
from trace_vc.infer.worker import InferenceWorker
from trace_vc.storage import paths
from trace_vc.storage.settings import SettingsStore
from trace_vc.ui.bridge import Command, UiBridge, UiContext

HotkeyFactory = Callable[[Chord, GateCloser, EdgeSink, Clock], HotkeyPort]
UiFactory = Callable[[UiContext, UiBridge, Callable[[Command], None]], object]

FALLBACK_ENGINE = "identity"
SEED_VC_PENDING_NOTICE = (
    "Seed-VC engine arrives in slice 2; using the identity engine (your voice, unchanged)."
)


class _Inbox:
    """Lets the hotkey listener and the worker post to a controller that is created after them."""

    def __init__(self) -> None:
        self.target: Controller | None = None

    def edge(self, event: Event, generation: int | None) -> None:
        if self.target is not None:
            self.target.post(event, generation)

    def result(self, event: Event) -> None:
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
        self.worker.load(self.engine_name)
        if drive_controller:
            self._controller_thread = self.threads.spawn("controller", self.controller.run)
        log.event("app_started", engine=self.engine_name)

    def pump(self) -> None:
        """Run the controller synchronously once (only when started with `drive_controller=False`)."""
        self.controller.drain()

    def shutdown(self, timeout_s: float = 5.0) -> list[str]:
        """I6 order: flush settings, stop listener, stop worker, close streams, unload model, join."""
        if self._shut_down:
            return []
        self._shut_down = True
        self.controller.flush_settings()
        self.hotkey.stop()
        self.worker.shutdown()
        self.controller.request_stop()
        if self._controller_thread is not None:
            self.threads.join(self._controller_thread, timeout_s)
        self.audio.stop()
        not_joined = self.threads.join_all(timeout_s)  # the worker thread unloads the model as it ends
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
) -> App:
    """Compose everything. `engine_name=None` means "use settings.engine" (falling back when unregistered)."""
    data_dir = paths.data_dir(data_root)
    store = SettingsStore(data_dir)
    loaded = store.load()
    settings: Settings = loaded.settings
    notices = [] if loaded.notice is None else [loaded.notice]
    name = engine_name or settings.engine
    if name not in base.names():
        notices.append(
            SEED_VC_PENDING_NOTICE if name == "seed_vc" else f"Unknown engine {name!r}; using identity."
        )
        name = FALLBACK_ENGINE
    models_dir = paths.models_dir(data_root)
    inbox = _Inbox()
    bridge = UiBridge()
    audio = AudioEngine(backend)
    hotkey = hotkey_factory(settings.hotkey, audio.gate, inbox.edge, clock)
    worker = InferenceWorker(lambda engine: base.create(engine, models_dir), inbox.result, policy)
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
    )
    inbox.target = controller
    context = UiContext(
        settings=settings,
        real_mics=tuple(RealMicRef(d.name, d.host_api) for d in list_real_mic_candidates(backend)),
        hotkey_name=settings.hotkey.display_name(),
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
        threads=threads if threads is not None else ThreadSet(),
        engine_name=name,
        data_dir=data_dir,
        notices=notices,
    )
