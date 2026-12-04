# 0006 — Pure session state machine; one controller thread executes effects from a table

Status: accepted (owner, 2026-12-04)

All behaviour decisions (when to record, queue, play, cue, and above all when the gate may reopen) live in `core.session.handle(event, now) -> effects`, which does no I/O and is covered by an exhaustive state x event table test and a no-leak property test. One controller thread executes effects through `EFFECT_HANDLERS`, a lookup table with no logic (EFFECT001 checks completeness). Audio callbacks and the hotkey listener only move samples or post events; the listener may close the gate (LEAK003) but never open it (LEAK002).

**Considered:** a lock-guarded Session called directly from the hotkey thread (fewer hops, but policy would run on the input thread and mix with orchestration); an asyncio core (callbacks are threads anyway).
**Consequences:** one extra queue hop (≤ 50 ms tick) for non-urgent decisions; the leak-critical action (closing the gate) bypasses it.
