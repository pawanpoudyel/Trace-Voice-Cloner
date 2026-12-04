"""Device-role vocabulary. The only place the VB-Cable endpoint names appear."""

from __future__ import annotations

from enum import Enum


class DeviceRole(Enum):
    """The three audio endpoints the app uses."""

    REAL_MIC = "real_mic"
    VIRTUAL_MIC = "virtual_mic"
    HEADPHONES = "headphones"


# The app writes to the cable's render end; other apps read its capture end.
VB_CABLE_RENDER_NAME = "CABLE Input"
VB_CABLE_CAPTURE_NAME = "CABLE Output"
