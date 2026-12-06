# Voice tuning: window and controller design

Status: proposal (designer, 2026-12-05). Scope: the UI and controller half of per-voice tuning. Settings
(UNIT 1, schema v3) is done; the engine plumbing (UNIT 2) is being built at the same time and is only
described here as assumptions (section 3.4), which the orchestrator must check against the finished code.

Line references are to the working tree on 2026-12-05. UNIT 2 is editing `app/controller.py` right now, so
check the line numbers in that file again before use.

---

## 1. Goals, non-goals, terms

**Goals**
- G1. The window has four per-voice controls: Similarity, Steps, Pitch and Speed. They are remembered per
  target voice in `settings.tuning`. Ranges and defaults come only from `core/settings.py:18-26`.
- G2. A per-voice **Use pitch and speed** checkbox (`VoiceTuning.effects_enabled`). Off means pitch 0 and
  speed 1.0 are used and the DSP is skipped. Similarity and Steps stay active (`effective_values`,
  `core/settings.py:224-236`).
- G3. **Reset defaults** clears the four overrides of the selected voice only.
- G4. Values apply to the next conversion. A conversion already submitted is never changed.
- G5. The Tk thread never blocks. Saving happens on the controller thread through the existing
  `_apply` -> `flush_settings` -> `SettingsStore.save` path (`app/controller.py:341-351`, WRITE001).
- G6. A confirmed Remove forgets the voice's tuning (`without_voice`, `core/settings.py:219`, I5).

**Non-goals**
- No settings schema change. v3 already holds everything (`Settings.tuning`, `core/settings.py:78`).
- No change to the session state machine, no new Effect, no new thread.
- No engine work: pitch DSP, length adjust and cfg/steps wiring belong to UNIT 2.
- No live preview or "play sample" button. No global (all-voice) tuning.
- The expanded/collapsed state of the section is not saved, because saving it would need schema v4.

**Contradictions with existing docs (the orchestrator must fix them)**
- `PRODUCT.md:24` excludes "noise suppression or effects" from v1. Pitch and speed are effects, so the
  owner's request overrides this line and it must be reworded.
- `PRODUCT.md:28` ("The window (bare minimum)") and W6 (`PRODUCT.md:80-85`) need the new controls.
- `docs/design.md:186` still shows the old `convert` signature without `params`.
- The brief mentions a "10 s latency budget". No such budget exists. The budgets are ≤ 1.5 s for Light and
  ≤ 3 s for Quality, for a 10 s take (`PRODUCT.md:102`, `docs/design.md:191-194`). A Steps override
  breaks acceptance 2 on purpose. Section 5.6 covers this.

**Terms** (proposed GLOSSARY.md additions; the orchestrator owns the glossary)

| Term | Meaning | Code name | Avoid |
|---|---|---|---|
| Voice tuning | The four per-target-voice values plus the effects switch | `VoiceTuning`, `settings.tuning` | profile, voice settings |
| Override | A stored tuning value; `None` means "use the preset default" | `VoiceTuning.similarity` etc. | custom value |
| Effective value | The value a conversion actually uses (override, else the preset default; pitch and speed neutral when the switch is off) | `effective_values(...)` | current value |
| Similarity | Guidance (cfg) rate: how strongly the cloned clip follows the target voice | `similarity` | strength, cfg (in UI) |
| Steps | Diffusion steps of the conversion | `steps` | quality, iterations |
| Pitch | Semitone shift of the cloned clip after conversion | `pitch_semitones` | key, tone |
| Speed | Length factor; > 1.0 is faster and shorter | `speed` | tempo, rate |
| Use pitch and speed | The per-voice switch for pitch and speed | `effects_enabled` | bypass, FX |

Identifiers follow NAME001/002: `real_mic`, `virtual_mic`, `headphones`, `target_voice`, `take`. New names in
this design are `tuning`, `knob`, `voice_id` and `effects_enabled`. None of them is a bare `mic`, `input`,
`output` or `device`.

---

## 2. Window layout

### 2.1 Placement and mockup

The window has a fixed size (`root.resizable(False, False)`, `ui/window.py:70`) and a 3-column grid
(`ui/window.py:71-101`): label | widget (scale `length=240`, `ui/window.py:176`) | value label (`width=6`).
The new section is a sub-frame that spans all 3 columns. It goes directly under the **Quality** row
(currently row 5, `ui/window.py:84`), because Steps depends on Light/Quality. Mic, Headphones device,
Headphones and Sounds move down by one row.

Collapsed (the default at every start):
```
 Ready
 (notice line)
 Real mic          [(Windows default)                         v]
 Voice             [Ada                  v]   [ Add… ] [Remove]
 Hotkey            F9                                [Set hotkey]
 Quality           (•) Light   ( ) Quality
 [▸ Voice tuning: Ada — changed]
 Mic               [=========================o]        100 %
 Headphones device [System default                            v]
 Headphones        [====================o-----]         80 %
 [x] Sounds                                  [Open data folder]
```
Expanded:
```
 Quality           (•) Light   ( ) Quality
 [▾ Voice tuning: Ada — changed]
   Similarity      [==========o-------------]      0.85 *
   Steps           [==o---------------------]        10
   Pitch           [===========o------------]   +2.0 st *
   Speed           [-----------o------------]     1.00×
   [x] Use pitch and speed                 [Reset defaults]
   * changed from the Light default (similarity 0.70, steps 10)
   Large pitch shifts can sound robotic.          (only when |pitch| ≥ 6)
 Mic               [=========================o]        100 %
```
- The header is a `ttk.Button` with style `Toolbutton`, text `"▸ Voice tuning: <name>"`. It reads `▾` when
  expanded. It adds `" — changed"` when the shown tuning is not `NEUTRAL_TUNING`, so a hidden change is
  still visible while the section is collapsed. With no voice selected the text is
  `"▸ Voice tuning (select a voice)"`.
- Expand and collapse use `grid()` / `grid_remove()` on the sub-frame. Tk geometry propagation still grows
  and shrinks a non-resizable toplevel to its requested size, because no `wm geometry` is ever set. The
  section adds about 6 rows (about 170 px) when expanded and one row when collapsed. No scrolling is
  needed. The screen-height risk is in section 8.
- Column widths match the existing rows: label in column 0, `ttk.Scale(length=240)` in column 1, value
  label in column 2. The value label is `width=8`, wider than the gain sliders' 6, to fit `+12.0 st *`.
- The caption line under the controls appears only when at least one row is overridden. It names the
  current preset and its defaults (Light or Quality), so the default of Steps is visible without a
  per-row marker.

### 2.2 Control types

| Row | Widget | Tick domain (integer) | Value = ticks × step | Label format | Default shown |
|---|---|---|---|---|---|
| Similarity | `ttk.Scale` | 6..20 | × 0.05 → 0.30..1.00 | `0.85` | 0.70 |
| Steps | `ttk.Scale` | 5..40 | × 1 | `30` | 10 (Light) / 30 (Quality) |
| Pitch | `ttk.Scale` | -24..24 | × 0.5 → -12.0..+12.0 | `+2.0 st`, `0 st` | 0 |
| Speed | `ttk.Scale` | 14..26 | × 0.05 → 0.70..1.30 | `1.10×` | 1.00× |

- The scale runs over integer ticks, so the keyboard moves exactly one step. In Tk 8.6, `ttk::scale::Increment`
  changes the value by ±1 for arrow keys and ±10 for Ctrl+arrow; Home and End jump to the ends
  (`.cache/python/.../tcl/tk8.6/ttk/scale.tcl:26-36`). A mouse drag gives a float; it is rounded to the
  nearest tick for both the label and the command.
- The tick ranges and steps are not literals in `ui/window.py`. They are derived from a `KNOBS` table
  (section 4.2): `round(lo / step)`..`round(hi / step)`.
- An overridden row shows ` *` after its value. A row at its default shows the plain value.
- Rejected: `ttk.Spinbox`. It is exact, but too wide and unlike the Mic and Headphones sliders. A Spinbox
  also fires on every keystroke, so it would need its own validation.

### 2.3 Enable and disable rules

| Condition | Similarity, Steps | Pitch, Speed | Checkbox | Reset | Header |
|---|---|---|---|---|---|
| No voice selected (`voice_id is None`) | disabled, preset defaults shown | disabled, neutral | disabled | disabled | enabled (can expand) |
| Voice selected; waiting for its `TuningUpdate` after a switch (section 3) | disabled | disabled | disabled | disabled | enabled |
| Voice selected, switch on | enabled | enabled | enabled | enabled when not neutral | enabled |
| Voice selected, switch off | enabled | disabled; stored values stay visible, labels read `off` | enabled | enabled when not neutral | enabled |
| A take is recording, converting or playing | no change: stays enabled | same | same | same | same |

- During a take, the controls stay enabled. This matches Light/Quality, which is never disabled
  (`ui/window.py:157-169`). Values are read once, when the take is submitted (section 3.3).
- Disabling uses `widget.state(["disabled"])` / `["!disabled"]`, as the Remove button does
  (`ui/window.py:211`).

### 2.4 No blocking on the Tk thread

A drag only updates the value label (the scale `command=`), as `_build_slider` already does
(`ui/window.py:181-188`). A command is sent only on `<ButtonRelease-1>` or `<KeyRelease>`
(`ui/window.py:189-190`), and only when the snapped tick differs from the last value sent for that row and
voice. Without that check, a Tab key release would also send a command. `Controller.command` is a
`put_nowait` (`app/controller.py:130-131`); the file write happens on T-ctl.

### 2.5 Accessibility

- Each scale has a visible `ttk.Label` in column 0. The checkbox and buttons have text, not icons; the
  header arrow is decorative and the words carry the meaning.
- Tab order follows creation order. Build the widgets top to bottom: header, the four scales, checkbox,
  Reset. All of them take focus; the value labels do not.
- Keyboard: Space toggles the header, checkbox and Reset. Arrows step a scale. Ctrl+arrow moves 10 ticks.
  Home and End go to the range ends.
- Units are spelled out in the labels (`st`, `×`). The warning texts are plain words, not colour alone.
  The caption uses the same `#9a5b00` colour as the notice line (`ui/window.py:78`).

---

## 3. Event flow and threads

### 3.1 New messages (`ui/bridge.py`)

Commands (UI → controller). All are frozen dataclasses and are added to `COMMAND_TYPES`
(`ui/bridge.py:110-127`).
```python
@dataclass(frozen=True)
class SetTuningValue(Command):      # one slider released
    voice_id: VoiceId
    knob: TuningKnob               # core.tuning.TuningKnob
    value: float                   # snapped by the window; the controller snaps, clamps and normalises again

@dataclass(frozen=True)
class SetEffectsEnabled(Command):   # the "Use pitch and speed" checkbox
    voice_id: VoiceId
    enabled: bool

@dataclass(frozen=True)
class ResetTuning(Command):         # Reset defaults
    voice_id: VoiceId
```
Update (controller → UI):
```python
@dataclass(frozen=True)
class TuningUpdate(Update):
    voice_id: VoiceId | None        # the selected voice the values belong to
    tuning: VoiceTuning             # its stored overrides (NEUTRAL_TUNING when none)
    preset: Preset                  # so the window can show the preset defaults
```
Each command changes one value and names its voice, instead of sending a whole `VoiceTuning`. A whole
tuning sent from the window could overwrite a value the window has not caught up with yet: a reset still
in the queue, or another voice's values just after a switch. The window has no copy of the tuning map. It
holds only the `TuningUpdate` it last received.

### 3.2 Controller handling (`app/controller.py`, `_on_command` at 298-339)

```python
elif isinstance(command, bridge.SetTuningValue):
    self._tune(command.voice_id, lambda t: set_override(t, command.knob, command.value, settings.preset))
elif isinstance(command, bridge.SetEffectsEnabled):
    self._tune(command.voice_id, lambda t: dataclasses.replace(t, effects_enabled=command.enabled))
elif isinstance(command, bridge.ResetTuning):
    self._tune(command.voice_id, reset_overrides)     # see owner decision D1
```
- `_tune(voice_id, change)` does nothing when `voice_id` is not in `self.voices.list_voices()`. This
  prevents orphan entries from a command that was queued before a Remove. Otherwise it calls
  `self._apply(with_tuning(settings, voice_id, change(tuning_for(settings, voice_id))))`, which saves at
  once, then `self._post_tuning()`. `with_tuning` clamps and drops neutral entries
  (`core/settings.py:210-216`).
- `_post_tuning()` posts `TuningUpdate(sel, tuning_for(settings, sel) if sel else NEUTRAL_TUNING, settings.preset)`.
  It is also called after `SelectVoice` (`_select_voice`, 273-277), `SetPreset` (325-326), `VoiceAdded`
  (`_voice_added`, 252-259, after its `VoicesUpdate`) and `RemoveVoice` (266-271).
- Persistence: every command is saved at once, like the gain sliders today (`_apply`, 341-343, which saves
  through `storage.atomic`, WRITE001). The window sends a command only on release, so there is no
  debouncing and no timer, and THREAD001 is unaffected. If save frequency ever matters, coalescing goes in
  the controller, not in Tk.
- **EFFECT001: no new Effect.** Tuning is not key-press behaviour. It is a settings field read when the
  controller builds the job in `submit_conversion` (`app/controller.py:354-379`), as `preset` is read today
  (`core/session.py:358`, `SubmitConversion(self.settings.preset)`). `core/session.py`,
  `tests/unit/test_session_table.py` and `EFFECT_HANDLERS` do not change.
- **THREAD001: no new threads.** Commands run on T-ctl, Tk code runs on T-ui, and `app/threads.py` is
  unchanged.

### 3.3 When values take effect

`Session._submit` emits `EndTake` and `SubmitConversion` in the same `handle` call (`core/session.py:356-359`).
The controller runs both effects at once. `submit_conversion` reads `self.settings` and freezes the values
into `ConversionParams` on the job (`app/controller.py:373`). `ConversionJob` is a frozen dataclass
(`infer/worker.py:29-35`).
- A change processed before the KeyUp is in the next job, including a change made while the key is still
  held. Light/Quality works the same way.
- A change processed after the KeyUp never affects that job. Nothing reaches a job that is already
  converting.

### 3.4 Assumptions about UNIT 2 (check them against the finished code)

| # | Assumption | Seen in the working tree now |
|---|---|---|
| A1 | `ConversionParams(similarity, steps, pitch_semitones, speed)` in `core/types.py`, in the same order as `effective_values` returns | `core/types.py` diff, `ConversionParams` dataclass |
| A2 | The controller builds the params at submit time from `tuning_for(self.settings, voice)` and the preset carried by `SubmitConversion` | `app/controller.py:373` |
| A3 | `ConversionJob.params` is frozen, and the worker passes it unchanged to `engine.convert(..., params)` | `infer/worker.py:35`, worker diff |
| A4 | The engine skips the pitch DSP when `pitch_semitones == 0.0` and leaves the length alone when `speed == 1.0`, so switching pitch and speed off costs nothing | `infer/pitch.py` docstring: "only when the shift is not 0"; speed not yet seen |
| A5 | `speed > 1.0` gives a shorter clip; `speed < 1.0` gives a longer one | `ConversionParams` docstring |
| A6 | Changing params needs no engine reload and no new `prepare_voice` | params are per call |
| A7 | The `fake` and `identity` engines accept `params` and ignore it | `infer/engines/fake.py` diff |
| A8 | `PLACEHOLDER_VOICE_ID` (identity/fake with no voice) always gets neutral tuning | `tuning_for` returns `NEUTRAL_TUNING` for an id with no entry |
| A9 | The engine trusts the ranges from `core/settings.py` and does not clamp to different limits | to check |
| A10 | Pitch is applied to the cloned clip **after** conversion (model-rate output, after BigVGAN; changed from "before" after R1 was measured) | `infer/pitch.py:1` and the engine docstring. Risk R1 in section 8 |

### 3.5 Flows

**F1: change a slider (Similarity on voice Ada)**
1. T-ui: the drag moves the scale; `command=` sets the label to `0.85 *` (snapped). Nothing is sent.
2. T-ui `<ButtonRelease-1>`: the tick (17) differs from the last tick sent, so
   `SetTuningValue(ada, SIMILARITY, 0.85)` goes to `Controller.command` (`put_nowait`).
3. T-ctl: `set_override` snaps, clamps and turns a value equal to the default into `None`. Then
   `with_tuning` → `_apply` → `session.update_settings` + `store.save` (atomic) → `TuningUpdate`.
4. T-ui pump (≤ 30 ms, `ui/window.py:264-277`): the `TuningUpdate` is for the shown voice, so the window
   shows the stored values. It skips any scale the mouse button is still pressed on (`_dragging`).
5. Next KeyUp: the job carries similarity 0.85.

**F2: switch voice (Ada → Ben)**
1. T-ui `_on_voice` (`ui/window.py:213-215`): the window sends `SelectVoice(ben)`, marks tuning pending
   (`_tuning_voice = None`) and disables the tuning controls.
2. T-ctl `_select_voice` → `_apply` → `_post_tuning()` → `TuningUpdate(ben, tuning_for(ben), preset)`.
3. T-ui: the window loads Ben's values, enables the controls and sets the header to "Voice tuning: Ben".

The controls stay disabled for about 30-80 ms (one pump plus at most one controller tick), so the user
cannot edit Ben with Ada's values on screen.

**F3: Reset defaults**
1. T-ui: Reset sends `ResetTuning(ada)`. The window changes nothing yet.
2. T-ctl: `reset_overrides(tuning)` gives `VoiceTuning(effects_enabled=tuning.effects_enabled)` (owner
   decision D1). `with_tuning` drops the entry if it is now neutral. Then save and `TuningUpdate`.
3. T-ui: all rows show their defaults without `*`, and Reset is disabled if the tuning is neutral.

**F4: toggle "Use pitch and speed"**
1. T-ui: the checkbox sends `SetEffectsEnabled(ada, False)` and greys out Pitch and Speed at once (local
   state only).
2. T-ctl: `replace(t, effects_enabled=False)` → `with_tuning` → save → `TuningUpdate`. The stored pitch and
   speed are kept.
3. Next take: `effective_values` gives pitch 0.0 and speed 1.0, so the DSP is skipped (A4). Turning it back
   on restores the stored values.

This is instant (one queue hop, no reload) and safe: no in-flight job changes, and I1 is not involved.

**F5: change Light → Quality**
1. T-ui: the radio sends `SetPreset(QUALITY)` (unchanged, `ui/window.py:168`).
2. T-ctl: `_apply(preset=QUALITY)` → `_post_tuning()` with the new preset.
3. T-ui: a Steps row with no override now shows `30`. An override (for example `20 *`) is kept. The caption
   reads "changed from the Quality default (similarity 0.70, steps 30)". Overrides never change with the
   preset.

**F6: add a voice**
1. The flow is unchanged up to `_voice_added` (`app/controller.py:252-259`), which selects the new voice and
   posts `VoicesUpdate`.
2. Then `_post_tuning()` posts `TuningUpdate(new_id, NEUTRAL_TUNING, preset)`. A new voice has no entry. If
   the add failed (`VoiceAddFailed`), no tuning update is sent.

**F7: remove a voice (I5)**
1. T-ui `on_remove` (`ui/window.py:228-233`): `RemoveVoice` is sent only after `confirm_remove` returns
   True. Cancel sends nothing.
2. T-ctl `_remove_voice`: `self.voices.remove(id)` runs first. If it raises, `_guarded` logs it and the
   tuning stays, because the voice still exists. On success, a single `_apply` both clears `voice_id` if it
   was selected and calls `without_voice(settings, id)`, so one save covers both changes. Then
   `VoicesUpdate` and `_post_tuning()`.
3. T-ui: if the removed voice was selected, the section shows "(select a voice)" and is disabled.

`without_voice` is called only here. It is not called in `_drop_missing_voice` (`app/controller.py:221-225`)
or for broken voices (`storage/voices.py:50-79` lists them as broken and never deletes them). A voice that
is only unreadable for a while keeps its tuning.

**F8: first start after upgrading from schema v2**
1. `SETTINGS_MIGRATIONS[2]` adds `"tuning": {}` (`storage/migrations.py`, `_settings_v2_to_v3`). The
   existing backup-before-migrate rule applies (`docs/design.md:246`).
2. `validate` gives `tuning=()`. The window is built from `UiContext.settings` (`app/wiring.py:197-203`), so
   `tuning_for` is neutral for every voice. The section shows the defaults and has no "changed" mark.
3. No notice is shown, and nothing is written until the first change. `flush_settings` at shutdown writes
   v3.

---

## 4. State model

### 4.1 What the window holds and reads
- At construction, the window reads `context.settings` and calls
  `tuning_for(context.settings, context.settings.voice_id)` and `context.settings.preset`. After that it
  reads only `TuningUpdate`.
- Window fields: `_tuning_shown: TuningUpdate | None`, `_last_sent: dict[TuningKnob, int]` (ticks, cleared
  on every `TuningUpdate` for a different voice), `_dragging: TuningKnob | None` and `_expanded: bool`.
- The window never stores tuning for voices that are not shown. It never writes settings and never
  computes clamps or defaults itself.

### 4.2 One source for defaults and ranges: new pure module `core/tuning.py`

Nothing in it is a dataclass in `core/settings.py`. SCHEMA001 snapshots **every** dataclass in
`core/settings.py` (`scripts/checks/schema_snapshot.py:17-46`), so a new dataclass there would require a
schema bump. Hence a new module:
```python
class TuningKnob(Enum):
    SIMILARITY = "similarity"; STEPS = "steps"; PITCH = "pitch_semitones"; SPEED = "speed"

@dataclass(frozen=True)
class KnobSpec:
    label: str            # "Similarity", "Steps", "Pitch", "Speed"
    bounds: tuple[float, float]   # from core.settings *_RANGE
    step: float           # 0.05, 1, 0.5, 0.05
    unit: str             # "", "", " st", "×"

KNOBS: dict[TuningKnob, KnobSpec]
PITCH_WARN_SEMITONES = 6.0      # owner decision D4
STEPS_WARN_ABOVE = PRESET_STEPS[Preset.QUALITY]   # owner decision D3

def default_for(knob, preset) -> float             # DEFAULT_SIMILARITY / PRESET_STEPS[preset] / NEUTRAL_*
def override_of(tuning, knob) -> float | None
def effective_of(tuning, knob, preset) -> float    # one element of effective_values(...)
def set_override(tuning, knob, value, preset) -> VoiceTuning   # snap to step, clamp, == default -> None
def reset_overrides(tuning) -> VoiceTuning         # keeps effects_enabled (D1)
def format_value(knob, value) -> str               # "0.85", "30", "+2.0 st", "0 st", "1.10×"
```
- `set_override` stores `None` when the snapped value equals the current preset's default. For example,
  dragging Steps to 10 on Light stores no override, so switching to Quality later gives 30. Owner decision
  D2.
- `effective_of` must agree with `effective_values` (`core/settings.py:224`), and a unit test proves it.
  The window labels use `effective_of`. The engine path uses `effective_values`.

### 4.3 What is shown

| Stored | Switch | Row shows | Mark |
|---|---|---|---|
| `None` | any (similarity/steps) | `default_for(knob, preset)` | none |
| value | any (similarity/steps) | value | ` *` |
| `None` | on (pitch/speed) | neutral (0 st / 1.00×) | none |
| value | on (pitch/speed) | value | ` *` |
| any | off (pitch/speed) | greyed; scale at the stored value or neutral; label `off` | ` *` if a stored value exists |

The header shows "— changed" when `tuning != NEUTRAL_TUNING`, which includes switch off with no stored
values. Reset is enabled when any of the four overrides is set.

---

## 5. Edge cases and failure modes

1. **Out-of-range or broken stored values.** `validate` already repairs them on load: clamp, non-numbers to
   `None`, bad ids dropped (`core/settings.py:174-199`). The window shows what is stored. `ttk.Scale` would
   also clamp an out-of-range `set`. Nothing new is needed.
2. **Corrupt settings file.** The existing rule applies: rename to `.bak-<utc>`, load defaults, one notice
   (`docs/design.md:247`). All tuning is lost along with everything else. A newer schema means in-memory
   defaults that are never written (`docs/design.md:248`), so tuning changes in that session are not saved.
   That is already the behaviour for every setting.
3. **Voice deleted while selected.**
   - Through Remove: flow F7.
   - Folder removed outside the app: at start, `_drop_missing_voice` clears the selection and the tuning
     entry stays as an orphan (harmless; ids are random 12-hex).
   - While running: a later `SetTuningValue` for that id is ignored by the `_tune` existence check. A take
     fails with "the selected voice could not be read" (`app/controller.py:369-371`), as today.
4. **Conversion in flight when values change.** The job's params are frozen (section 3.3), so the change
   applies to the next take. No warning is needed.
5. **identity / fake / headless engines.** The controls are shown, are active and are saved. The engines
   ignore them (A7). The window does not know the engine name: `UiContext` has none
   (`ui/bridge.py:130-138`), and adding it just to hide controls is not worth it. `HeadlessUi`
   (`ui/headless.py`) records the last `TuningUpdate` in a new field `tuning` so system tests can assert on
   it. `--headless-smoke` is unaffected, because unknown updates are already ignored by the `isinstance`
   chain.
6. **High Steps and latency.** Measured on a 10 s take: 10 steps 1.36 s, 30 steps 2.76 s
   (`docs/design.md:430`). That is about 0.07 s per step plus about 0.66 s fixed. Estimates: 40 steps ≈ 3.5 s
   for a 10 s take, and about 10 s for a 30 s capped take (a 30 s Light take reached the cable 2.89 s after
   the cap, `docs/design.md:462`). Proposal: no new cap (40 is already the maximum), and no numeric estimate
   in the UI, because the figures depend on the GPU. When steps > 30 (the Quality default), the caption
   says "More than 30 steps: slower conversion, little audible gain." The gpu budget tests keep using
   neutral tuning; the budgets in acceptance 2 apply to preset defaults only. Owner decision D3.
7. **Pitch at the extremes.** `infer/pitch.py` documents phase-vocoder smearing and formant shift beyond
   about ±7 semitones. When `|pitch| ≥ PITCH_WARN_SEMITONES` (6) and the switch is on, the caption says
   "Large pitch shifts can sound robotic." Owner decision D4.
8. **Speed and the 30 s cap.**
   - The cap limits the **take**: `max_take_s=30` (`core/policy.py:11`, `core/session.py:368-370`). It does
     not limit the cloned clip.
   - `ClipQueue.put` accepts a clip of any length (`audio/rt/clips.py:29-37`). So a 30 s take at speed 0.70
     gives a clip of about 42.9 s, and it plays to the end.
   - The gate stays closed while the clip plays (PLAYING), so I1 holds. Passthrough comes back later and
     conversion takes longer (more frames), but nothing breaks.
   - Acceptance 4 (`PRODUCT.md:104`) says "the 30 s clip"; with speed < 1 that clip is longer. Keep this
     behaviour and note it in the user docs. Owner decision D5.
9. **Two quick changes on different voices.** Each command names its voice and T-ctl handles them in order.
   A `TuningUpdate` for a voice that is not shown is ignored by the window.
10. **Save fails** (`OSError`): the existing "Could not save settings" notice (`app/controller.py:345-351`).
    The value stays in memory and applies to the next take.

---

## 6. Test plan

No real sleeps over 50 ms. Fakes only at boundaries: the existing `rig.py` (FakeBackend, FakeClock,
FakeKeyboard, HeadlessUi) and `tests/ui` on a withdrawn Tk root that skips when Tk is missing
(`tests/ui/test_window.py:33-39`). New test files need unique basenames. These already exist:
`test_voice_tuning.py`, `test_conversion_params.py`, `test_conversion_params_job.py`,
`test_pitch_shift.py`.

### 6.1 Unit: `tests/unit/test_tuning_knobs.py` (new; covers `core/tuning.py`)

| Test | Setup | Expected |
|---|---|---|
| `test_knobs_match_settings_ranges` | `KNOBS` | bounds equal `SIMILARITY_RANGE`, `STEPS_RANGE`, `PITCH_RANGE`, `SPEED_RANGE`; steps 0.05/1/0.5/0.05 |
| `test_default_for_each_preset` | both presets | 0.7; 10 or 30; 0.0; 1.0 |
| `test_effective_of_agrees_with_effective_values` | hypothesis or parametrised tunings × presets × switch | `tuple(effective_of(t,k,p) for k in order) == effective_values(t,p)` |
| `test_set_override_snaps_and_clamps` | similarity 0.83, pitch 2.26, steps 41.6, speed 0.1 | 0.85, 2.5, 40, 0.7 |
| `test_set_override_equal_to_default_is_none` | steps 10 on LIGHT; steps 10 on QUALITY | `None`; `10` |
| `test_reset_overrides_keeps_switch` | `TUNED` (switch off) | `VoiceTuning(effects_enabled=False)` |
| `test_format_value` | each knob | `"0.85"`, `"30"`, `"+2.0 st"`, `"0 st"`, `"-12.0 st"`, `"1.10×"` |

### 6.2 System: `tests/system/test_tuning_commands.py` (new; `make_rig`, identity engine)

Voices are added with a local `_add` helper copied from `tests/system/test_voices_and_hotkey.py:48-52` (real
decode child, as existing tests do). Jobs are captured by wrapping `rig.app.worker.submit` and calling the
original, as in `tests/system/test_voices_and_hotkey.py:195-202`.

| Test | Setup | Expected |
|---|---|---|
| `test_slider_value_reaches_the_next_job_and_disk` **(fails without the feature)** | add Ada; `SetTuningValue(ada, SIMILARITY, 0.85)`; press 1 s, release | job `params.similarity == 0.85`; `settings.json["tuning"][ada]["similarity"] == 0.85`; `rig.ui.tuning == TuningUpdate(ada, VoiceTuning(similarity=0.85), LIGHT)` |
| `test_tuning_is_per_voice_and_reloads_on_switch` | add Ada, Ben; set Ada pitch 2.0; `SelectVoice(ben)` then `SelectVoice(ada)` | updates show Ben neutral, then Ada pitch 2.0; a take on Ben has pitch 0.0 |
| `test_change_during_conversion_applies_to_next_take` | engine `gated`; release (job 1 is held), then `SetTuningValue(steps=20)`, set `GatedEngine.RELEASE`, play out, take 2 | job 1 steps 10, job 2 steps 20 |
| `test_reset_clears_only_selected_voice` | Ada and Ben tuned; `ResetTuning(ada)` | Ada has no entry on disk, Ben is unchanged, the switch is kept (D1) |
| `test_effects_switch_neutralises_pitch_and_speed_only` | Ada pitch 3, speed 1.2, similarity 0.5; `SetEffectsEnabled(ada, False)`; take | params `(0.5, 10, 0.0, 1.0)`; stored pitch and speed kept |
| `test_preset_change_keeps_overrides_and_moves_defaults` | Ada steps override 20; `SetPreset(QUALITY)` | update preset QUALITY, `tuning.steps == 20`; Ben (no override) takes steps 30 |
| `test_confirmed_remove_forgets_tuning` | Ada tuned; `RemoveVoice(ada)` | `"tuning"` on disk has no Ada; update `voice_id is None` |
| `test_tuning_for_unknown_voice_is_ignored` | `SetTuningValue(v_ffffffffffff, ...)` | `settings.tuning == ()`, no save error |
| `test_tuning_persists_across_two_builds` | set on Ada, shutdown, `make_rig` again on the same root | second build `tuning_for(settings, ada)` is the same; `UiContext.settings` has it |
| `test_v2_settings_start_with_empty_tuning` | write a v2 `settings.json` (copy of `tests/fixtures/settings/settings_v2_full.json`) | starts; `settings.tuning == ()`; no notice besides the existing ones |

### 6.3 UI: `tests/ui/test_tuning_panel.py` (new; withdrawn root; `sent` list as in `tests/ui/test_window.py:60-70`)

| Test | Setup | Expected |
|---|---|---|
| `test_panel_disabled_without_voice` | context with no `voice_id` | the 4 scales, checkbox and Reset are `instate(["disabled"])`; header says "(select a voice)" |
| `test_initial_values_from_context` | `Settings(voice_id=ada, tuning=((ada, VoiceTuning(pitch_semitones=2.0)),))` | pitch label `"+2.0 st *"`; header contains "changed" |
| `test_release_sends_one_snapped_command` | `scale.set(17.4 ticks)`; generate `<ButtonRelease-1>` twice | exactly one `SetTuningValue(ada, SIMILARITY, 0.85)` |
| `test_keyboard_arrow_moves_one_step` | focus Pitch; `event_generate("<<NextChar>>")`, then `<KeyRelease>` | `SetTuningValue(ada, PITCH, 0.5)` |
| `test_switch_voice_disables_until_update` | `_on_voice` to Ben | controls disabled; after `TuningUpdate(ben, …)` and `pump_once`, enabled with Ben's values |
| `test_update_for_other_voice_is_ignored` | shown Ada; post `TuningUpdate(ben, …)` | labels unchanged |
| `test_effects_off_greys_pitch_and_speed` | click the checkbox | `SetEffectsEnabled(ada, False)` sent; Pitch and Speed disabled, labels `off`; Similarity and Steps enabled |
| `test_reset_sends_reset_and_shows_defaults_after_update` | click Reset; post neutral `TuningUpdate` | `ResetTuning(ada)`; no `*`; Reset disabled |
| `test_preset_update_changes_steps_default_label` | post `TuningUpdate(ada, NEUTRAL, QUALITY)` | steps label `"30"`; caption mentions Quality |
| `test_collapse_expand_toggles_section` | invoke the header twice | sub-frame `winfo_manager()` goes `""` → `"grid"` → `""` |
| `test_warnings_appear_at_thresholds` | update with pitch 6.0; then steps 31 | the matching caption text appears; at 5.5 and 30 it does not |

### 6.4 Structure: `tests/structure/test_tuning_single_source.py` (new)

| Test | Expected |
|---|---|
| `test_window_has_no_tuning_number_literals` | AST of `src/trace_vc/ui/window.py` (or a new `ui/tuning_panel.py`) contains none of the numbers 0.7, 0.3, 1.3, 0.05, 40, 12, 0.5 (as int or float) except in `PUMP_MS`. Defaults and ranges come from `core.tuning` and `core.settings`. |

### 6.5 Existing tests to update
- `tests/ui/test_window.py`: none of its assertions break. Check that `test_window_shows_updates_and_sends_commands`
  still gets only `[Quit()]`; the tuning panel must not send anything during construction.
- `tests/system/test_voices_and_hotkey.py::test_acceptance_17_remove_clears_selection_and_files`: add
  `saved["tuning"] == {}`.
- `tests/unit/test_voice_tuning.py:44`: the comment "effects back on" contradicts D1 if the owner keeps the
  recommended answer. Change the comment. The assertion itself (`with_tuning(..., VoiceTuning())` is
  neutral) stays true.
- No change to `tests/unit/test_session_table.py`: there is no new event or effect.

---

## 7. Work breakdown (dependency order)

The orchestrator owns all docs: `docs/design.md` (sections 4, 5 and 6 row 12, plus the `convert`
signature), `PRODUCT.md` (window, W6, exclusions, acceptance 4 note), `GLOSSARY.md` terms (section 1),
README user docs and an ADR if wanted (section 8). No unit edits `core/settings.py`, `core/session.py` or
any `infer/` file.

### U3: pure tuning helpers
- **Owns:** `src/trace_vc/core/tuning.py` (new), `tests/unit/test_tuning_knobs.py` (new).
- **Steps:** implement section 4.2. Import ranges and defaults from `core.settings`; no literals beyond the
  step sizes and warning thresholds. Do not put any dataclass in `core/settings.py` (SCHEMA001). stdlib only.
- **Tests:** section 6.1.
- **Done when:** `scripts/check.py` is green, and `effective_of` provably agrees with `effective_values`.

### U4: bridge messages and controller handling (needs U3; starts after UNIT 2 lands in `app/controller.py`)
- **Owns:** `src/trace_vc/ui/bridge.py` (3 commands, `TuningUpdate`, `COMMAND_TYPES`),
  `src/trace_vc/ui/headless.py` (`tuning: TuningUpdate | None`), `src/trace_vc/app/controller.py` (`_tune`,
  `_post_tuning`, `_on_command` branches, `_remove_voice` + `without_voice`, posts after
  select/add/preset), `tests/system/test_tuning_commands.py` (new), the edit to
  `tests/system/test_voices_and_hotkey.py` (acceptance 17).
- **Steps:** follow sections 3.1, 3.2 and flows F1-F8. Make one `_apply` per command. Call `without_voice`
  only after `self.voices.remove` returns.
- **Tests:** section 6.2.
- **Done when:** check is green, `test_slider_value_reaches_the_next_job_and_disk` fails when the
  `SetTuningValue` branch is deleted, and no file outside "Owns" changed.

### U5: window panel (needs U4)
- **Owns:** `src/trace_vc/ui/window.py`, optionally a new `src/trace_vc/ui/tuning_panel.py` (a
  `TuningPanel(ttk.Frame)` keeps `window.py` small), `tests/ui/test_tuning_panel.py` (new),
  `tests/structure/test_tuning_single_source.py` (new).
- **Steps:** section 2 layout under the Quality row; tick-domain scales from `KNOBS`; send on release only
  when the value changed; `_dragging` guard; pending state on voice switch (F2); `TuningUpdate` in
  `pump_once`; local greying for the checkbox; captions; header with "changed". Every widget is created on
  the Tk thread only.
- **Tests:** sections 6.3 and 6.4. Run the window manually (`--engine identity`) and check that the window
  grows and shrinks and that keyboard-only operation works.
- **Done when:** check is green, the window fits at 100 % and 150 % Windows scaling with the section
  expanded, and nothing is sent during construction.

### Orchestrator after U5
Docs as listed above. Re-check A1-A10 against UNIT 2's final code. Run `scripts/check.py`, then
`--verify` on the owner's machine (gpu budgets with neutral tuning).

---

## 8. Risks, owner decisions, rejected alternatives

### Risks
- **R1. Pitch may barely change the output.** The model is the f0-free `seed-uvit-whisper-small-wavenet`
  (`length_regulator(..., f0=None)`, `infer/engines/seed_vc/engine.py`). Its Whisper content features are
  largely pitch-invariant, and the DiT takes timbre and pitch mostly from the target voice. So a shift
  applied to the take before conversion may give a weak or uneven pitch change in the cloned clip.
  **Measured on the GPU: it did.** Requested -6 st gave +1.22 st and +6 st gave +0.15 st. **Decision:** the
  shift is applied to the cloned clip after BigVGAN at model rate (A10; speed stays before conversion, so the
  length is still source/speed). **Result after the change:** -12/-6/-3/+3/+6/+12 st measured
  -12.00/-5.98/-2.97/+3.05/+6.02/+11.64 st; pitched Light about 1.0 s of 1.5 s, Quality about 2.27 s of 3.0 s.
  The orchestrator should have UNIT 2 measure the output F0 shift (gpu test, ±6 st). If it is weak, shift
  the cloned clip after conversion instead. The UI design does not change either way.
- R2. The window may not fit on a 768 px high screen at 150 % scaling with the section expanded.
  Mitigations: the section is collapsed by default, and U5 checks both scalings. Fallback: put the section
  in a `Toplevel` "Voice tuning…" dialog (see the alternatives below).
- R3. Owners may treat Steps 40 as "better" and accept 3-10 s delays without knowing why. The caption from
  D3 addresses this.
- R4. Every slider release writes and fsyncs `settings.json`. This is the same as the gain sliders today
  and fine at human speed.

### Owner decisions (with recommendations)

| # | Question | Recommendation |
|---|---|---|
| D1 | Does Reset defaults also turn "Use pitch and speed" back on? | **No.** Reset clears the four values only, matching "resets ONLY those values". The switch is a separate control. |
| D2 | A slider moved exactly to the preset default: save it as an override, or as "default"? | **As default (`None`).** Steps then follows Light/Quality again, and the `*` mark disappears. |
| D3 | Steps above 30: cap it, warn, or show a time estimate? | **Warn only** (a caption above 30). Keep the 5-40 range and show no seconds, because they depend on the GPU. |
| D4 | Pitch warning threshold and text? | **From \|6\| semitones:** "Large pitch shifts can sound robotic." |
| D5 | Speed < 1 can make a capped 30 s take play for about 43 s. Allow it? | **Allow it.** The gate stays closed (I1 holds). Document it next to acceptance 4. |
| D6 | Section collapsed or expanded at start (it is not saved)? | **Collapsed**, with "— changed" in the header. Saving the state would need schema v4. |
| D7 | Checkbox wording? | **"Use pitch and speed"**, on by default. A positive label is clearer than "Bypass…". |
| D8 | Pitch and speed may now be effects that `PRODUCT.md:24` excluded from v1. Confirm the exclusion is lifted for these two only. | Yes: lift it for pitch and speed only; keep noise suppression excluded. |
| D9 | Should a change made while the hotkey is held apply to that take? | **Yes**, as Light/Quality does today. Snapshotting at KeyDown would need a session change for no practical gain. |

### Alternatives rejected
- **A global tuning (one set for all voices).** The owner asked for per-voice.
- **A `Toplevel` "Voice tuning…" dialog.** It keeps the main window untouched, but the values are hidden
  and it adds a second window to manage at close (I6). It stays as the fallback for R2.
- **A scrollable main window.** Tk has no native scroll frame (it needs a Canvas), and a scrolled window
  in mid-game is worse than collapsing.
- **`ttk.Spinbox`.** See section 2.2.
- **Sending a whole `VoiceTuning` from the window (`SetTuning(voice, tuning)`).** It can overwrite values
  across a switch or a reset (section 3.1).
- **Debouncing with `after()` timers during a drag.** Sending on release is simpler, matches the gain
  sliders, and needs no timer state.
- **A session Effect or Event for tuning.** It is not key-press behaviour. The controller reads settings
  at submit time, as it does for the preset (EFFECT001 unchanged).
- **Hiding the controls for identity/fake.** It needs the engine name in `UiContext` for a dev-only case.
  Inert but visible controls are honest enough.
- **Pruning orphan tuning entries at startup.** A voice that is temporarily broken would lose its tuning,
  which goes against the spirit of I5. Orphans cost a few bytes.
- **`KnobSpec` in `core/settings.py`.** It would trip SCHEMA001 without a real schema change.
