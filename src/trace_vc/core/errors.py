"""Typed errors raised by the core."""

from __future__ import annotations


class TraceError(Exception):
    """Base class for every app-defined error."""


class SettingsError(TraceError):
    """settings.json is structurally unusable (missing or invalid schema version)."""


class SchemaTooNew(SettingsError):
    """settings.json was written by a newer app version (downgrade)."""


class InvalidChord(TraceError, ValueError):
    """A hotkey chord is empty, too long, or has duplicate keys."""


class InvalidVoiceId(TraceError, ValueError):
    """A voice id does not match ``v_`` plus 12 lowercase hex digits."""


class VoiceAddError(TraceError):
    """Adding a voice failed. `str(error)` is the exact message the window shows; nothing was saved."""


class ClipTooLarge(VoiceAddError):
    pass


class ClipUnreadable(VoiceAddError):
    pass


class ClipTooShort(VoiceAddError):
    pass


class BadVoiceName(VoiceAddError):
    pass
