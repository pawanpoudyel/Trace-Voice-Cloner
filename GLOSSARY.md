# Trace Voice Cloner

A Windows app that turns what the owner says while holding a hotkey into the same words in another person's voice, and sends that to a virtual microphone other apps listen to.

## Language

**Real mic**:
The owner's physical microphone, picked in the app's dropdown. Code name `real_mic` / `DeviceRole.REAL_MIC`.
_Avoid_: mic, input, input device, source

**Virtual mic**:
The microphone other apps (Discord, games) select: VB-Cable's "CABLE Output". The app writes to its other end, "CABLE Input". Code name `virtual_mic` / `DeviceRole.VIRTUAL_MIC`.
_Avoid_: app mic, output, cable (alone), CABLE Input vs CABLE Output used interchangeably

**Headphones**:
The Windows default output device, where the owner hears cloned clips and cues. Code name `headphones` / `DeviceRole.HEADPHONES`.
_Avoid_: speakers, output, monitor

**Passthrough**:
The idle state where the real mic is copied to the virtual mic, so friends hear the owner's normal voice.
_Avoid_: reroute, forwarding, monitoring

**Gate**:
The single component that decides what the virtual mic carries: passthrough, silence, or a cloned clip. Closing it is instant; only the controller opens it.
_Avoid_: mute, switch, router

**Hotkey**:
The key or key combination the owner holds to record. Detected through Raw Input; never blocked, so the game also sees it.
_Avoid_: push-to-talk (that is Discord's own feature), shortcut, bind

**Take**:
One recording of the owner's real voice, made while the hotkey is held (at most 30 s). Lives only in memory and is zero-filled after use.
_Avoid_: recording (ambiguous with voice clip), capture, input, source audio

**Target voice**:
A saved voice the owner wants to sound like, made from an uploaded voice clip.
_Avoid_: voice (alone), speaker, profile, model

**Voice clip**:
The audio file the owner uploads to create a target voice (10–30 s recommended, at least 5 s of speech). Stored as `reference.wav` under `data\voices\`.
_Avoid_: reference (alone), sample, recording

**Cloned clip**:
A take converted into the target voice; what friends hear.
_Avoid_: output, result, converted audio, clone

**Conversion**:
Turning a take into a cloned clip with the voice-conversion engine.
_Avoid_: cloning, synthesis, TTS, inference (fine in code, not in UI)

**Engine**:
The voice-conversion implementation behind the `VoiceConverter` port (Seed-VC by default).
_Avoid_: model (a model is the engine's weight file), backend (that is the audio backend)

**Preset**:
Light (10 diffusion steps, faster) or Quality (30 steps, more faithful). Same model and GPU memory for both.
_Avoid_: mode, quality level, profile

| Term | Meaning | Code name | Avoid |
|---|---|---|---|
| **Voice tuning** | Four overrides and an effects switch saved per target voice. | `VoiceTuning`, `settings.tuning` | profile, voice settings |
| **Override** | A saved tuning value. `None` uses the preset default. | `VoiceTuning.similarity` and other tuning fields | custom value |
| **Effective value** | The value used for a conversion, resolved from the override, preset and effects switch. | `effective_values(...)`, `effective_of(...)` | current value |
| **Similarity** | Guidance rate controlling how strongly the cloned clip follows the target voice. | `similarity` | strength, cfg in UI |
| **Steps** | Number of diffusion steps used for conversion. | `steps` | quality, iterations |
| **Pitch** | Semitone shift applied to the cloned clip after conversion. | `pitch_semitones` | key, tone |
| **Speed** | Length factor. Values above 1.00× produce a shorter cloned clip. | `speed` | tempo, rate |
| **Use pitch and speed** | Per-voice switch that enables the saved pitch and speed values. When off, the engine uses neutral pitch and speed. | `effects_enabled` | bypass, FX |

**Press generation**:
A counter the gate bumps on every `close()`. The open that follows a press is honoured only while its token equals the newest generation, so a late open can never reopen the gate during a new press. See ADR 0007.
_Avoid_: press id, epoch, sequence number

**Cue**:
A short sound played only in the headphones: record-start tick, busy tick, or the 25–30 s accelerating warning.
_Avoid_: beep, notification, alert

**Mic slider / Headphones slider**:
The loudness of the cloned clip in the virtual mic (`gain.virtual_mic`) and in the headphones (`gain.headphones`). Neither changes passthrough.
_Avoid_: volume (alone), voice slider

**Data folder**:
`<install folder>\data\`: settings, voices, logs. Opened by the "Open data folder" button; kept on upgrade.
_Avoid_: AppData, user folder, profile

## Look-alikes

- **CABLE Input vs CABLE Output**: the app *writes to* CABLE Input; other apps *read from* CABLE Output. Only `core/roles.py` names them.
- **Take vs voice clip**: a take is the owner's own speech (temporary); a voice clip is someone else's voice (stored).
- **Engine vs audio backend**: the engine converts voices; the audio backend opens sound-card streams.
- **Mic slider vs real mic**: the Mic slider changes the cloned clip's loudness in the *virtual* mic, never the real mic.
