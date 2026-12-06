"""Hardware tests on the real VB-Cable (acceptance 1, 3, 12, single instance, drift). Skip without the cable.

Nothing here opens the headphones or presses a real key. The real mic is used only by the drift test, in memory.
"""

# ruff: noqa: E501
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from cable_rig import BLOCK_S, FloatArray, Rig, find_bursts, tone

from fakes.wav_mic import WavMic
from trace_vc.app.main import EXIT_ALREADY_RUNNING, _instance_name
from trace_vc.audio import devices
from trace_vc.audio.backend import SAMPLE_RATE, SoundDeviceBackend
from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.mic import RealMicTap
from trace_vc.audio.rt.ring import Ring
from trace_vc.core.roles import DeviceRole
from trace_vc.core.session import Event
from trace_vc.core.types import Chord
from trace_vc.hotkey.rawinput import HotkeyListener

pytestmark = pytest.mark.hw

ROOT = Path(__file__).resolve().parents[2]
HELPER = Path(__file__).with_name("kill_helper.py")
ADDED_LIMIT_MS = 10.0
END_TO_END_SANITY_MS = 250.0
VK_F9 = 0x78


@pytest.fixture(scope="module")
def real_backend() -> SoundDeviceBackend:
    backend = SoundDeviceBackend()
    if not devices.cable_present(backend):
        pytest.skip("VB-Cable not installed")
    return backend


def _click_latencies_ms(real_backend: SoundDeviceBackend, bare: bool) -> tuple[list[float], Rig]:
    rng = np.random.default_rng(1)
    burst = (rng.uniform(-1, 1, 96) * 0.8).astype(np.float32)
    starts = [int((1.0 + 0.5 * k) * SAMPLE_RATE) for k in range(6)]
    signal = np.zeros(int(5 * SAMPLE_RATE), dtype=np.float32)
    for s in starts:
        signal[s : s + len(burst)] = burst
    rig = Rig(real_backend, WavMic(signal), bare=bare)
    rig.start()
    time.sleep(5.2)
    rig.stop()
    hits = find_bursts(rig.capture.samples(), burst)
    assert len(hits) == len(starts), f"expected {len(starts)} clicks in CABLE Output, found {len(hits)}"
    cap_origin = rig.capture.origin()
    out_origin = rig.out_origin()
    return [
        1000.0 * ((cap_origin + h / SAMPLE_RATE) - (out_origin + s / SAMPLE_RATE))
        for h, s in zip(hits, starts, strict=True)
    ], rig


def test_acceptance_1_passthrough_latency(real_backend: SoundDeviceBackend) -> None:
    """Our gate+ring add <= 10 ms (median) over the bare WASAPI -> VB-Cable route (D38).

    The end-to-end value (~100 ms, the WASAPI shared + VB-Cable floor) is recorded, bounded only by a sanity limit.
    """
    gated, rig = _click_latencies_ms(real_backend, bare=False)
    bare, _ = _click_latencies_ms(real_backend, bare=True)
    added = float(np.median(gated)) - float(np.median(bare))
    print(f"ACCEPTANCE1 end_to_end_ms per click={[round(x, 1) for x in gated]} median={np.median(gated):.1f}")
    print(f"ACCEPTANCE1 bare_median={np.median(bare):.1f} added_ms={added:.1f} (limit {ADDED_LIMIT_MS:.0f})")
    print(
        f"ACCEPTANCE1 ring underruns={rig.ring.underruns} overflows={rig.ring.overflows} trimmed={rig.ring.trimmed}"
    )
    assert added <= ADDED_LIMIT_MS
    assert float(np.median(gated)) < END_TO_END_SANITY_MS


class _Clock:
    def now(self) -> float:
        return time.perf_counter()


def _energy_windows(cap: FloatArray, win: int = 48) -> FloatArray:
    n = len(cap) // win
    rms: FloatArray = np.sqrt(np.mean(cap[: n * win].reshape(n, win) ** 2, axis=1))
    return rms


def test_acceptance_3_press_edge_leak_window(real_backend: SoundDeviceBackend) -> None:
    """1 kHz tone in passthrough; the real HotkeyListener.handle_key (F9) closes the gate; measure the leak window."""
    rig = Rig(real_backend, WavMic(tone(1000.0, 8.0)))
    events: list[tuple[Event, int | None]] = []
    listener = HotkeyListener(
        Chord.from_vks((VK_F9,)), rig.gate, lambda e, g: events.append((e, g)), _Clock()
    )
    rig.start()
    time.sleep(2.5)
    t_before = time.perf_counter()
    listener.handle_key(VK_F9, True)
    t_after = time.perf_counter()
    time.sleep(1.5)
    rig.stop()
    assert events and events[0][1] == 1
    rms = _energy_windows(rig.capture.samples())
    loud = np.flatnonzero(rms > 0.02)
    assert len(loud) > 0, "no tone reached CABLE Output"
    cap_origin = rig.capture.origin()
    win_s = 48 / SAMPLE_RATE
    t_on = cap_origin + loud[0] * win_s
    t_last = cap_origin + (loud[-1] + 1) * win_s
    output_latency = t_on - rig.out_origin()  # tone starts at output sample 0
    window_ms = 1000.0 * (t_last - t_after - output_latency)
    print(
        f"ACCEPTANCE3 output_latency_ms={1000 * output_latency:.1f} handle_key_ms={1000 * (t_after - t_before):.2f} "
        f"leak_window_ms={window_ms:.1f} (block={1000 * BLOCK_S:.0f} ms)"
    )
    late = [p for stamp, p in zip(rig.out_stamps, rig.passing, strict=True) if stamp > t_after]
    assert late and not any(late), "a block rendered after the press still passed the real mic"
    jitter = np.asarray(rig.out_stamps) - rig.out_origin() - np.arange(len(rig.out_stamps)) * BLOCK_S
    print(f"ACCEPTANCE3 callback_phase_jitter_ms min={1000 * jitter.min():.1f} max={1000 * jitter.max():.1f}")
    phase_span = float(jitter.max() - jitter.min())
    # one block already rendered at the press, one block of slack, plus the measured callback-phase span (latency drifts)
    assert t_last <= t_after + output_latency + 2 * BLOCK_S + phase_span, (
        f"tone energy {window_ms:.1f} ms after press (callback phase span {1000 * phase_span:.1f} ms)"
    )


@pytest.mark.parametrize("mode", ["close", "open"])
def test_acceptance_12_killed_mid_hold_is_silent(real_backend: SoundDeviceBackend, mode: str) -> None:
    """Child holds the virtual mic with a tone, is TerminateProcess-killed; CABLE Output must go silent."""
    rig = Rig(real_backend, WavMic(np.zeros(1, np.float32)))
    child = subprocess.Popen(
        [sys.executable, "-I", str(HELPER), mode], stdout=subprocess.PIPE, text=True, cwd=str(ROOT)
    )
    try:
        rig.capture_only_start()
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "READY"
        assert child.stdout.readline().strip() == "HELD"
        time.sleep(0.5)
        t_kill = time.perf_counter()
        child.kill()  # TerminateProcess
        child.wait(timeout=5)
        time.sleep(1.5)
    finally:
        if child.poll() is None:
            child.kill()
        rig.stop()
    cap = rig.capture.samples()
    origin = rig.capture.origin()
    rms = _energy_windows(cap)
    times = origin + (np.arange(len(rms)) + 1) * 48 / SAMPLE_RATE
    loud = np.flatnonzero(rms > 0.02)
    last_tone = float(times[loud[-1]] - t_kill) if len(loud) else float("nan")
    print(f"ACCEPTANCE12 mode={mode} last_tone_relative_to_kill_ms={1000 * last_tone:.1f}")
    if mode == "close":
        assert len(loud) > 0 and float(times[loud[0]]) < t_kill - 0.2, "tone never played before the hold"
    assert not len(loud) or last_tone <= 0.25, f"tone energy {last_tone * 1000:.0f} ms after the kill"


def test_single_instance_second_launch_exits(tmp_path: Path) -> None:
    """Holder owns the dev mutex for the data root; the real CLI launched with the same root exits 'already running'."""
    name = _instance_name(tmp_path)
    holder = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys,time;from trace_vc.app import single_instance as s;l=s.acquire(sys.argv[1]);"
            "print('HELD' if l else 'FAIL',flush=True);time.sleep(30)",
            name,
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "HELD"
        second = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "trace_vc",
                "--headless-smoke",
                "3",
                "--engine",
                "identity",
                "--data-root",
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            cwd=str(ROOT),
        )
    finally:
        holder.kill()
    assert second.returncode == EXIT_ALREADY_RUNNING
    assert "already running" in second.stderr


def test_drift_real_mic_to_cable(real_backend: SoundDeviceBackend) -> None:
    """R7: real mic -> tap -> ring -> CABLE Input for ~75 s; the audio is never stored (I3)."""
    candidates = devices.list_real_mic_candidates(
        real_backend
    )  # the Windows default input may be CABLE Output
    real_mic = candidates[0] if candidates else None
    virtual_mic = devices.find(real_backend, DeviceRole.VIRTUAL_MIC)
    if real_mic is None or virtual_mic is None:
        pytest.skip("no real microphone for the drift run")
    ring = Ring()
    gate = VirtualMicGate(ring)
    tap = RealMicTap(ring, gate)
    gate.open(gate.generation)
    streams = [
        real_backend.open_stream(DeviceRole.REAL_MIC, real_mic, tap.capture),
        real_backend.open_stream(DeviceRole.VIRTUAL_MIC, virtual_mic, gate.render),
    ]
    samples: list[tuple[float, int, int, int]] = []
    try:
        start = time.perf_counter()
        while time.perf_counter() - start < 75.0:
            time.sleep(5.0)
            samples.append((time.perf_counter() - start, ring.underruns, ring.overflows, ring.trimmed))
    finally:
        for stream in streams:
            stream.close()
    minutes = samples[-1][0] / 60.0
    print(f"DRIFT mic={real_mic.name!r} seconds={samples[-1][0]:.0f}")
    for row in samples:
        print(f"DRIFT t={row[0]:.0f}s underruns={row[1]} overflows={row[2]} trimmed={row[3]}")
    print(
        f"DRIFT per_minute underruns={samples[-1][1] / minutes:.1f} overflows={samples[-1][2] / minutes:.1f} "
        f"trimmed={samples[-1][3] / minutes:.1f}"
    )
    assert samples[-1][2] == 0, "ring overflowed"
