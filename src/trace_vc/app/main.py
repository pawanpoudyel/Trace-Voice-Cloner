"""`main(argv)`: startup order, CLI modes, shutdown (design sections 3.2, 3.4, 5).

Startup order: runtime env first (before anything can import torch/transformers) -> offline guard -> ENV001
(dev) -> single instance -> logging -> sweep leftovers -> build (loads settings) -> run.
Engine choice: `--engine` wins; otherwise `settings.engine` (default `seed_vc`). There is no silent fallback:
missing model files show "Model files missing - run scripts/fetch_assets.py"; `--engine identity` is the
owner's explicit dev choice.
Hidden dev flag `--fake-audio` uses the silent NullBackend (no real device is opened; the read-only Raw Input
hotkey listener is kept). Hidden dev flag `--data-root DIR` puts data, logs and the single-instance
name under DIR (used by tests).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from trace_vc.app import single_instance, wiring
from trace_vc.app.threads import ThreadSet
from trace_vc.audio.backend import SoundDeviceBackend, StreamBackend
from trace_vc.audio.devices import cable_present, list_real_mic_candidates
from trace_vc.audio.null_backend import NullBackend
from trace_vc.core.chord import Edge  # noqa: F401
from trace_vc.diag import doctor, log, offline
from trace_vc.hotkey.rawinput import HotkeyListener
from trace_vc.infer.engines import base
from trace_vc.storage import atomic, paths
from trace_vc.storage.settings import SettingsStore
from trace_vc.ui.bridge import Command, UiBridge, UiContext
from trace_vc.ui.headless import HeadlessUi

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_ENV = 4
EXIT_ALREADY_RUNNING = 5
EXIT_FORCED = 3  # a thread did not join and the os._exit fallback was used
JOIN_TIMEOUT_S = 5.0


class _SystemClock:
    def now(self) -> float:
        return time.monotonic()


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trace_vc", description="Trace Voice Cloner")
    p.add_argument(
        "--engine", choices=("fake", "identity", "seed_vc"), help="dev override of settings.engine"
    )
    p.add_argument("--convert-fixture", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--doctor", action="store_true", help="print a diagnostics report and exit")
    p.add_argument("--strict", action="store_true", help="with --doctor: warnings fail too")
    p.add_argument("--save", action="store_true", help="with --doctor: also write logs/doctor.txt")
    p.add_argument("--reset-settings", action="store_true", help="move settings.json aside, then start")
    p.add_argument("--headless-smoke", type=float, metavar="SECONDS", help=argparse.SUPPRESS)
    p.add_argument("--fake-audio", action="store_true", help=argparse.SUPPRESS)  # silent NullBackend (tests)
    p.add_argument("--data-root", type=Path, help=argparse.SUPPRESS)
    return p


def _doctor(root: Path | None, strict: bool, save: bool) -> int:
    backend = SoundDeviceBackend()
    store = SettingsStore(paths.data_dir(root))

    def settings_check() -> tuple[doctor.Status, str]:
        problem = store.check()
        return (
            (doctor.Status.OK, "settings.json fine or absent")
            if problem is None
            else (
                doctor.Status.FAIL,
                problem,
            )
        )

    def paths_check() -> tuple[doctor.Status, str]:
        problem = atomic.probe_writable(paths.data_dir(root))
        return (
            (doctor.Status.OK, f"{paths.data_dir(root)} writable")
            if problem is None
            else (
                doctor.Status.FAIL,
                problem,
            )
        )

    def gpu_check() -> tuple[doctor.Status, str]:
        from trace_vc.infer.gpu import check_gpu

        report = check_gpu()
        if report.error is not None or not report.cuda_available:
            return doctor.Status.FAIL, report.error or "CUDA is not available"
        return (
            doctor.Status.OK,
            f"{report.name}, {report.vram_gib} GiB, fp16 {'ok' if report.fp16_ok else 'NOT ok'}",
        )

    checks: list[doctor.NamedCheck] = [
        ("env001", lambda: doctor.env001_check(lambda: paths.dev_python_ok())),
        ("data folder", paths_check),
        ("settings", settings_check),
        ("engines", lambda: (doctor.Status.OK, ", ".join(base.names()))),
        ("models", lambda: _models_check(root)),
        (
            "audio devices",
            lambda: doctor.audio_devices_check(lambda: [d.name for d in list_real_mic_candidates(backend)]),
        ),
        ("vb-cable", lambda: doctor.vb_cable_check(lambda: cable_present(backend))),
        ("gpu", gpu_check),
    ]
    report = doctor.run(strict, checks)
    text = report.render()
    print(text)
    if save:
        atomic.write_bytes_atomic(paths.logs_dir(root) / "doctor.txt", (text + "\n").encode("utf-8"))
    return EXIT_OK if report.ok else 1


def _convert_fixture(root: Path | None) -> int:
    """Exercise the installed real engine with synthetic audio under the offline guard."""
    import queue

    import numpy as np

    from trace_vc.core.session import ConversionDone, ConversionFailed, EngineFailed, EngineReady, Event
    from trace_vc.core.types import Hz, Preset, Take, VoiceId
    from trace_vc.infer.worker import ConversionJob, InferenceWorker

    events: queue.Queue[Event] = queue.Queue()
    worker = InferenceWorker(lambda name: base.create(name, paths.models_dir(root)), events.put)
    threads = ThreadSet()
    threads.spawn("fixture-inference", worker.run)
    try:
        worker.load("seed_vc")
        event = events.get(timeout=120)
        if not isinstance(event, EngineReady):
            raise RuntimeError(f"engine load failed: {event}")
        rate = 48000
        rng = np.random.default_rng(42)
        t = np.arange(rate * 5, dtype=np.float32) / rate
        wave = np.asarray(
            rng.standard_normal(t.size) * (0.1 + 0.08 * np.sin(2 * np.pi * 3 * t)), dtype=np.float32
        )
        reference = np.asarray(rng.standard_normal(rate * 5 // 2) * 0.1, dtype=np.float32)
        voice = VoiceId("v_0123456789ab")
        for attempt in range(2):
            job = ConversionJob(
                Take(wave.copy(), Hz(rate)),
                voice,
                Preset.LIGHT,
                (reference, Hz(rate // 2)) if attempt == 0 else None,
            )
            started = time.perf_counter()
            if not worker.submit(job):
                raise RuntimeError("worker did not accept fixture")
            event = events.get(timeout=120)
            elapsed = time.perf_counter() - started
            print(f"LIGHT fixture conversion {attempt + 1}: {elapsed:.3f}s")
            if isinstance(event, EngineFailed | ConversionFailed) or not isinstance(event, ConversionDone):
                raise RuntimeError(f"fixture conversion failed: {event}")
            if (
                not np.all(np.isfinite(event.clip.samples))
                or float(np.max(np.abs(event.clip.samples))) <= 0.01
            ):
                raise RuntimeError("fixture conversion was silent or invalid")
        print(f"LIGHT fixture conversion: {elapsed:.3f}s (budget 1.5s)")
        if elapsed > 1.5:
            raise RuntimeError("fixture conversion exceeded LIGHT budget")
        return EXIT_OK
    except (Exception, queue.Empty) as exc:
        print(f"fixture conversion failed: {exc}", file=sys.stderr)
        return 1
    finally:
        worker.shutdown()
        if threads.join_all(30):
            print("fixture worker did not stop", file=sys.stderr)
            os._exit(EXIT_FORCED)


def _models_check(root: Path | None) -> tuple[doctor.Status, str]:
    from trace_vc.infer.engines.seed_vc import loader

    problems = loader.model_problems(paths.models_dir(root))
    if problems:
        return doctor.Status.FAIL, f"{loader.MISSING_TEXT} ({problems[0]})"
    return doctor.Status.OK, f"seed_vc model files present in {paths.models_dir(root)}"


def _instance_name(data_root: Path | None) -> str:
    if data_root is None:
        return single_instance.MUTEX_NAME
    digest = hashlib.sha256(str(data_root.resolve()).encode()).hexdigest()[:12]
    return f"{single_instance.MUTEX_NAME}.Dev{digest}"


def _open_folder(folder: Path) -> None:
    os.startfile(folder)


def _finish(app: wiring.App, started: bool) -> int:
    """Shut down; if a thread would not join, log it and force the process out (I6)."""
    not_joined = app.shutdown(JOIN_TIMEOUT_S) if started else []
    if not_joined:
        log.event("forced_exit", not_joined=not_joined)
        log.shutdown()
        os._exit(EXIT_FORCED)
    log.shutdown()
    return EXIT_OK


def _run_headless(app: wiring.App, ui: HeadlessUi, seconds: float) -> int:
    app.start()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        time.sleep(0.05)
        ui.pump()
    print(f"status: {ui.statuses[-1] if ui.statuses else ''}")
    for notice in ui.notices:
        print(f"notice: {notice}")
    return _finish(app, True)


def _run_tk(app: wiring.App, window: object) -> int:
    from trace_vc.ui.window import Window

    assert isinstance(window, Window)
    app.start()
    window.mainloop()
    return _finish(app, True)


def main(argv: Sequence[str]) -> int:
    os.environ.update(paths.runtime_env())  # FIRST: owner rule 1 and I4, before torch/transformers can load
    args = _parser().parse_args(list(argv))
    root: Path | None = args.data_root
    if args.doctor or args.convert_fixture:
        offline.install_guard()
        result = _doctor(root, args.strict, args.save) if args.doctor else EXIT_OK
        if result == EXIT_OK and args.convert_fixture:
            return _convert_fixture(root)
        return result
    offline.install_guard()
    if root is None and not paths.dev_python_ok():
        print(
            f"ENV001: this Python ({sys.base_prefix}) is outside the repo. Run `source scripts/env.sh` "
            "(or `. scripts/env.ps1`) and `uv sync --frozen`.",
            file=sys.stderr,
        )
        return EXIT_ENV
    lock = single_instance.acquire(_instance_name(root))
    if lock is None:
        print("Trace Voice Cloner is already running.", file=sys.stderr)  # TODO slice 3: focus that window
        return EXIT_ALREADY_RUNNING
    try:
        log.configure(paths.logs_dir(root), strict=False)
        atomic.sweep_leftovers(paths.data_dir(root))
        atomic.sweep_leftovers(paths.voices_dir(root))
        if args.reset_settings:
            backup = SettingsStore(paths.data_dir(root)).reset()
            print(f"settings moved to {backup}" if backup else "no settings to reset")
        return _launch(args, root)
    finally:
        lock.release()


def _launch(args: argparse.Namespace, root: Path | None) -> int:
    backend: StreamBackend = (
        NullBackend()
        if args.fake_audio
        else SoundDeviceBackend(thread_setup=single_instance.init_com_on_this_thread)
    )
    smoke: float | None = args.headless_smoke
    headless: list[HeadlessUi] = []
    ui_factory: wiring.UiFactory
    if smoke is not None:

        def make_headless(
            context: UiContext, bridge: UiBridge, commands: Callable[[Command], None]
        ) -> object:
            ui = HeadlessUi(bridge, commands)
            headless.append(ui)
            return ui

        ui_factory = make_headless
    else:
        from trace_vc.ui.window import create_window

        ui_factory = create_window
    app = wiring.build(
        engine_name=args.engine,
        backend=backend,
        hotkey_factory=HotkeyListener,
        clock=_SystemClock(),
        ui_factory=ui_factory,
        data_root=root,
        open_folder=_open_folder,
        threads=ThreadSet(),
    )
    if smoke is not None:
        return _run_headless(app, headless[0], smoke)
    return _run_tk(app, app.ui)
