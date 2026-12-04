# 0007 — The gate carries a press generation; a late OpenGate cannot reopen it during a new press

Status: accepted (owner, 2026-12-04)

Race found while building the core: the hotkey thread closes the gate for press N+1 while the controller is still handling an `OpenGate` effect that belongs to press N. Without a guard that stale open would reopen the gate mid-press and leak the real mic (I1). Fix: `gate.close()` returns a **press generation** (a counter bumped on each close). The hotkey edge handler posts it with `KeyDown`; the controller calls `audio.note_press_generation(generation)` *before* `session.handle(KeyDown)`; `gate.open(token)` takes effect only while `token == generation`, so an open requested before the newest press is ignored.

**Proof:** mutation testing. Weakening the open condition (ignoring the token) fails 7 tests across the gate, no-leak property and controller tests.
**Considered:** a lock around close/open (puts a lock on the hotkey fast path, which must stay one store); having the controller re-check `key_down` (still racy between the check and the open).
**Consequences:** any change to gate open/close, `KeyDown` posting or `note_press_generation` must keep the ordering "close, then post with generation, then note, then handle". Tests in `tests/audio/test_gate.py` and `tests/audio/test_no_leak.py` guard it. See [design §6](../design.md) steps 1 and 11 and the I1 row in §5.
