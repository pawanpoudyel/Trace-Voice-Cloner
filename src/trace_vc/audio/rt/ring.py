"""Preallocated single-producer single-consumer float32 ring with a drift policy.

Producer (real-mic callback) calls `write`. Consumer (virtual-mic callback) calls `read_into` and `drain`.
Counters only grow; each is written by exactly one side. Drift policy: on underrun the rest of the block is
zeros; when the consumer finds more than `high_water` samples queued it drops the oldest down to `trim_to`.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float32]


class Ring:
    def __init__(self, capacity: int = 8192, high_water: int = 1920, trim_to: int = 960) -> None:
        if not 0 < trim_to <= high_water < capacity:
            raise ValueError("need 0 < trim_to <= high_water < capacity")
        self._buf: FloatArray = np.zeros(capacity, dtype=np.float32)
        self._cap = capacity
        self._high = high_water
        self._trim = trim_to
        self._w = 0  # total samples written (producer only)
        self._r = 0  # total samples consumed or dropped (consumer only)
        self.underruns = 0
        self.overflows = 0
        self.trimmed = 0

    @property
    def available(self) -> int:
        return self._w - self._r

    def write(self, samples: FloatArray) -> int:
        """Producer. Returns samples stored; excess beyond free space is dropped (counted as overflow)."""
        n = len(samples)
        w = self._w
        free = self._cap - (w - self._r)
        if n > free:
            self.overflows += 1
            n = free
        if n <= 0:
            return 0
        start = w % self._cap
        first = min(n, self._cap - start)
        self._buf[start : start + first] = samples[:first]
        if n > first:
            self._buf[: n - first] = samples[first:n]
        self._w = w + n
        return n

    def read_into(self, out: FloatArray) -> int:
        """Consumer. Fill `out` (1-D); zeros for any shortfall. Returns real samples copied."""
        n = len(out)
        w = self._w
        r = self._r
        if w - r > self._high:
            r = w - self._trim
            self.trimmed += 1
        avail = w - r
        m = n if n < avail else avail
        if m > 0:
            start = r % self._cap
            first = min(m, self._cap - start)
            out[:first] = self._buf[start : start + first]
            if m > first:
                out[first:m] = self._buf[: m - first]
        if m < n:
            out[m:] = 0.0
            self.underruns += 1
        self._r = r + m
        return m

    def drain(self) -> None:
        """Consumer. Discard everything queued (the gate does this on every callback while closed)."""
        self._r = self._w
