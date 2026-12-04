"""Child process for acceptance 12: real virtual-mic stream passing a tone, optionally gate closed, then killed.

Usage (venv python, -I): kill_helper.py close|open. Prints READY once the stream runs and HELD once the
simulated hold is in effect (gate closed, or still open in `open` mode), then sleeps until killed.
Opens only CABLE Input; never the headphones or the real mic; presses no keys.
"""

# ruff: noqa: E501
from __future__ import annotations

import sys
import time

import numpy as np

from trace_vc.audio import devices
from trace_vc.audio.backend import BLOCK_FRAMES, SAMPLE_RATE, SoundDeviceBackend
from trace_vc.audio.rt.gate import VirtualMicGate
from trace_vc.audio.rt.mic import RealMicTap
from trace_vc.audio.rt.ring import Ring
from trace_vc.core.roles import DeviceRole


def main(mode: str) -> int:
    ring = Ring()
    gate = VirtualMicGate(ring)
    tap = RealMicTap(ring, gate)
    seconds = 120
    wave = (0.5 * np.sin(2 * np.pi * 1000 * np.arange(seconds * SAMPLE_RATE) / SAMPLE_RATE)).astype(
        np.float32
    )
    indata = np.zeros((BLOCK_FRAMES, 1), dtype=np.float32)
    counter = [0]

    def callback(outdata: np.ndarray, frames: int) -> None:  # type: ignore[type-arg]
        start = counter[0] * frames
        indata[:, 0] = wave[start : start + frames]
        counter[0] += 1
        tap.capture(indata, frames)
        gate.render(outdata, frames)

    backend = SoundDeviceBackend()
    endpoint = devices.find(backend, DeviceRole.VIRTUAL_MIC)
    if endpoint is None:
        print("NOCABLE", flush=True)
        return 2
    gate.open(gate.generation)
    backend.open_stream(DeviceRole.VIRTUAL_MIC, endpoint, callback)
    print("READY", flush=True)
    time.sleep(1.5)
    if mode == "close":
        gate.close()
    print("HELD", flush=True)
    time.sleep(120)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
