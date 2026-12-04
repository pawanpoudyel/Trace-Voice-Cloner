"""``python -m trace_vc.tools.has_cable``: exit 0 if VB-Cable is installed, 1 otherwise (installer helper)."""

from __future__ import annotations

import sys

from trace_vc.audio.backend import SoundDeviceBackend
from trace_vc.audio.devices import cable_present


def main() -> int:
    try:
        present = cable_present(SoundDeviceBackend())
    except Exception as exc:  # no audio stack at all counts as "not present"
        print(f"VB-Cable check failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print("VB-Cable present" if present else "VB-Cable not installed")
    return 0 if present else 1


if __name__ == "__main__":
    raise SystemExit(main())
