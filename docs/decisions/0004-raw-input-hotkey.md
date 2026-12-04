# 0004 — Detect the hotkey with Windows Raw Input, not a low-level keyboard hook

Status: accepted (owner, 2026-12-04)

The owner asked to avoid anything that could look like cheating. A WH_KEYBOARD_LL hook works (spike: 200/200 events under GPU load) but is the technique macro tools and keyloggers use, sits in the system input chain and can block keys. Raw Input with `RIDEV_INPUTSINK` on a hidden window is a read-only notification — the same API games use — that cannot block or alter keys; a spike received background key down/up with another window focused. The listener ignores every key that is not part of the configured chord (I7) and logs nothing but the hotkey's name when it is set.

**Considered:** `RegisterHotKey` (no key-up), `keyboard` package (unmaintained), pynput (LGPL, hook-based), WH_KEYBOARD_LL (works; higher anti-cheat and privacy profile).
**Consequences:** input to an elevated foreground window is likely not delivered (UIPI) — README explains running the app as admin for such games, and a `GetAsyncKeyState` watchdog ends a hold whose key-up was missed. The key is never swallowed, so the owner picks a key unbound in games.
