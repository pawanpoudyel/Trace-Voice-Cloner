# 0008 — Store tuning overrides per target voice

Status: accepted (owner, 2026-12-05)

Light and Quality set the conversion defaults. Each target voice can override Similarity, Steps, Pitch and Speed in settings schema v3. A missing override uses the preset default, and moving a slider to that default clears its override. Changing presets keeps stored overrides. Reset defaults clears the four values for the selected voice and preserves the effects switch.

Turning off **Use pitch and speed** makes the next conversion use 0 semitones and 1.00× speed. The stored pitch and speed values stay available when the switch is turned back on. Similarity and Steps stay active in either switch state.

The window queues a voice-specific command when a slider is released. The controller saves the edit through the existing settings store. It resolves effective values when it submits a conversion and freezes them in the job. Changing tuning takes effect for the next submitted job and reuses the prepared target voice. A confirmed Remove forgets tuning after the voice library successfully deletes the voice. Schema v2 migrates with an empty tuning map.

The 30 s cap applies to the take. At 0.70× speed the cloned clip can last about 43 s, with the gate closed through playback. The preset latency budgets apply at defaults.

Pitch is applied to the cloned clip after conversion, not to the take. Shifting the take before conversion barely moved the output on the GPU (requested -6 st measured +1.22 st; requested +6 st measured +0.15 st), because the model is f0-free and takes pitch from the reference voice. Shifting the clip measured within 0.4 st of the request at -12, -6, -3, +3, +6 and +12. See [the R1 question](../open-questions.md).
