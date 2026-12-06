# Trace Voice Cloner — Product

How it is built: [docs/design.md](docs/design.md). Terms: [GLOSSARY.md](GLOSSARY.md). Every decision and who made it: `.scratch/design/ledger.md` (local, gitignored).

## User and outcome

- **Primary user:** the owner, a PC gamer on Windows 11 who talks in Discord and in games. Single user; personal use only; not distributed.
- **Situation:** mid-game or mid-call, the owner wants to say a line in someone else's voice without leaving the game.
- **Version-one outcome:** hold a key, say a line, release. About 1.5 s later (Light preset defaults, 10 s line), friends hear the same words and delivery in the chosen target voice. Playback uses the take's timing by default. The owner hears it in their headphones at the same time. Friends never hear the owner's real voice while the hotkey is held or while a cloned clip is converting or playing.

## Constraints

- Windows 11 x64; NVIDIA GPU required. Recommended spec = the owner's PC: RTX 5060 8 GB, Ryzen 5 3600, 32 GB RAM. Optimised for it; may run on other NVIDIA machines.
- One offline installer (≈ 3–4 GB) installs everything into **one folder**, `%LOCALAPPDATA%\Programs\Trace Voice Cloner\`, and sets up the virtual microphone driver (VB-Audio Virtual Cable) if missing. Clean uninstall from Windows "Installed apps".
- Nothing downloads at runtime. No telemetry.
- Closing the window ends the process completely: no tray, no background service, no autostart.
- Speech-to-speech voice conversion (zero-shot from an uploaded reference clip), not transcription + text-to-speech.
- Only vetted, pinned packages and model files are used (owner rule).
- The hotkey mechanism must not look like a cheat tool: read-only key notifications, no key injection, no hooks into games, no overlays.
- Licence: GPL-3.0 (Seed-VC code and weights are GPL-3.0). README states: only clone voices you have permission to use.

## Exclusions (v1)

Live conversion while the key is held, model training or fine-tuning, text-to-speech, tray or autostart, auto-update, several hotkeys, noise suppression, audio effects beyond pitch and speed, in-app reference clip recording, a third "Max" preset (44 kHz model), CPU-only or non-NVIDIA support, macOS and Linux, and sharing the installer with others.

## The window (bare minimum)

Real-mic dropdown · Voice dropdown with **Add…** and **Remove** · **Set hotkey** · **Light / Quality** · collapsible **Voice tuning** section · **Mic** slider · **Headphones** device dropdown (first option "System default", which follows the Windows default output) · **Headphones** slider · **Sounds** checkbox · **Open data folder** · status line (Loading… / Ready / Recording / Converting / Playing / errors).

## Workflows

### W1 — Install and first run
- **Actor and trigger:** the owner runs `TraceVoiceCloner-Setup-<version>.exe`.
- **Steps:**
  1. If VB-Cable is missing, a wizard page explains it; the installer downloads VB-Audio's official pack (needs internet once), verifies it, and runs VB-Audio's setup behind the single admin prompt.
  2. The installer copies the app to the install folder.
  3. Launch: status shows "Loading… (Ns)", then "Ready".
  4. Pick the real mic, add a voice clip, set the hotkey.
  5. In Discord, choose **CABLE Output** as the input device.
- **Result:** Discord hears the owner's normal voice (passthrough). Settings are saved in `data\`.
- **Failures:**
  - No NVIDIA GPU, or the driver is too old → plain message, then exit.
  - VB-Cable missing → message "VB-Cable not found — run the installer again to repair"; the virtual mic stays silent.
  - The admin prompt is declined, or the driver install fails → the app still installs and the message says how to repair.
  - Choosing CABLE Output as the real mic → refused, because it would feed back.
  - Install files damaged → "Install damaged — reinstall".

### W2 — Say a line in the target voice (core)
- **Actor and trigger:** the owner holds the hotkey while any window is focused (a fullscreen game included).
- **Steps:**
  1. **Key down.** The virtual mic goes silent at once. A soft tick plays in the headphones (if Sounds is on). Recording starts.
  2. **Key up.** The status shows "Converting".
  3. The cloned clip plays at the same time into the virtual mic (scaled by the Mic slider) and into the headphones (scaled by the Headphones slider).
  4. After the clip, passthrough resumes.
- **Result:** friends hear only the cloned clip; the owner hears it too.
- **Failures:**
  - A hold shorter than 0.3 s → discarded.
  - Conversion error or GPU out of memory → message in the window. The virtual mic stays silent for that take; it never falls back to the real voice. The app tries one model reload; if that fails: "GPU problem — restart the app".
  - Key pressed while converting → ignored, with a busy tick.

### W3 — Press again while a clip is playing (queue)
- **Steps:**
  1. The current clip keeps playing.
  2. A new recording starts; the virtual mic carries only the clip, never the real mic.
  3. On release, the new take converts.
  4. It plays right after the current clip ends.
  5. Passthrough resumes only when the key is up and nothing is queued, converting or playing.

### W4 — The 30 s cap
- **Steps:**
  1. At 25 s of holding, a ticking sound starts in the headphones and speeds up toward 30 s.
  2. At 30 s, recording stops and conversion starts immediately. The clip auto-plays as soon as it is ready, even if the key is still held.
  3. While the key stays held, the virtual mic carries the clip, then silence. The real mic stays muted until the key is released *and* nothing is converting or playing.

### W5 — Add, select, remove a voice
- **Add…** opens a file picker (WAV, MP3, FLAC, M4A, OGG; at most 100 MB). The file is decoded safely (up to 120 s) and needs at least 1 s of speech. The app cleans it automatically: rumble removed, long silences shortened, level evened out, edges faded, and a longer clip is cut to its most speech-dense 15 s. Plain-language notes appear for a clip under 10 s of speech, background noise or distortion. Any length is accepted. The owner names it; it is saved in `data\voices\` and becomes selectable.
- **Remove** asks for confirmation, then deletes the voice's files and forgets its tuning. Removing the selected voice clears the selection.
- **Failures:** unreadable, too short or too large → message, nothing saved.

### W6 — Settings and controls
- Light/Quality and **Voice tuning** apply when the next take is submitted for conversion. A change during recording applies to that take if the controller handles it before submission.
- **Voice tuning** starts collapsed and indicates when the selected voice has changes. Per-voice overrides cover Similarity (0.30–1.00, default 0.70), Steps (5–40, Light 10, Quality 30), Pitch (−12 to +12 semitones in 0.5-semitone increments, default 0), and Speed (0.70×–1.30×, default 1.00×). The window warns above 30 steps and from 6 semitones in either direction when pitch is enabled.
- **Use pitch and speed** is on by default for each voice. Turning it off temporarily uses neutral pitch and speed and keeps their stored overrides. **Reset defaults** clears the selected voice's four overrides and preserves the checkbox.
- Mic and Headphones gain sliders are 0–100 % and apply to the next playback. Clips are loudness-normalised, so 100 % is consistent.
- **Set hotkey** waits for the next key or combination (e.g. `F8`, `Ctrl+Shift+V`). The key is not blocked, so the game also sees it; pick an unbound key.
- The Sounds checkbox turns the record-start tick and busy tick off. The 25–30 s warning always plays.
- Every change is saved immediately, and is flushed on close.

### W7 — Open data folder
- **Open data folder** opens `<install folder>\data\` in Explorer. It holds `voices\`, `settings.json` and `logs\`. If the folder is missing, it is created first.

### W8 — Devices change
- The real mic is unplugged → status shows it, the virtual mic is silent, and it reconnects automatically when the mic returns.
- The Windows default output changes → with "System default" selected, the next playback goes to the new default. A named headphones device that disappears falls back to "System default" with a notice. Device re-opens are deferred while a take is converting or playing.

### W9 — Quit, upgrade, uninstall
- **Close the window** → pending settings are saved, audio stops, GPU memory is freed, the process ends.
- **Install a newer version over the old one** → the app must be closed (the installer asks). `data\` is untouched.
- **Uninstall** → removes the install folder. One checkbox, **"Keep my voices and settings"**, is unticked by default; ticked, it keeps `data\`. If this app installed VB-Cable, the uninstaller also removes it (one admin prompt; a later reboot finishes it; the uninstaller never reboots by itself). A VB-Cable that was there before is left alone.

## Acceptance examples

1. Given the app is idle with the real mic selected, when the owner speaks, then Discord on CABLE Output hears them, and the delay added by our code (gate + ring) is ≤ 10 ms over the bare WASAPI to VB-Cable route. End to end is about 100 ms (WASAPI shared mode + VB-Cable) and is accepted for now; it may be improved later.
2. Given F9 is bound, a fullscreen game has focus and the target voice uses the preset defaults, when F9 is held for 10 s and released, then the virtual mic carries silence (or a previous clip) during the hold, and the cloned clip starts ≤ 1.5 s (Light) or ≤ 3 s (Quality) after release.
3. Given a 1 kHz tone into the real mic, when the hotkey is pressed, then from (press time + the measured output latency) until passthrough reopens, the virtual mic contains no energy from that tone.
4. Given the hotkey is held for 35 s, then ticking starts at 25 s and speeds up, recording stops at 30 s, and the cloned clip plays without waiting for release. If the clip ends while the key is held, the virtual mic carries silence until release. At 0.70× speed, the 30 s take can produce a clip about 43 s long. The gate stays closed until the clip ends and the key is up.
5. Given a clip is playing, when the owner presses and holds the hotkey for 4 s and releases, then the first clip plays to its end, the second clip plays right after it, and the real mic never reaches the virtual mic in between.
6. Given Mic = 40 % and Headphones = 80 %, when a clip plays, then the virtual-mic copy is 0.4× and the headphone copy 0.8× the normalised clip amplitude.
7. Given a 0.2 s tap, then nothing plays and passthrough continues.
8. Given "narrator.mp3" with 0.5 s of speech, when added, then it is rejected with "Clip needs at least 1 second of speech". Given 3 s of speech, then it is saved with a "Short clip" note. Given a 45 s clip, then it is saved and cut to its best 15 s. Given a 150 MB file, then it is rejected as too large.
9. Given three saved voices, when the next version is installed over this one, then all three voices and the settings are present.
10. Given a corrupt `settings.json`, when the app starts, then defaults load, the bad file is kept as `settings.json.bak-<time>`, and one line explains it.
11. Given the window is closed, then within 5 s no app process remains and its GPU memory is released.
12. Given the hotkey is held and the app process is killed, then the virtual mic carries silence.
13. Given uninstall with "Keep my voices and settings" unticked, then no `Trace Voice Cloner` folder remains. Ticked, then only `data\` remains.
14. Given **Open data folder** is clicked, then Explorer opens at the folder containing `voices\`, `settings.json` and `logs\`.
15. Given the app ran a take, then no audio file exists anywhere on disk except uploaded voice clips, and the take's memory has been zero-filled.
16. Given random keys are typed while the app runs, then the log contains no key codes except the configured hotkey's name, which is logged only when it is set.
17. Given a selected voice, when Remove is confirmed, then its folder is gone and the dropdown shows no selection. When Remove is cancelled, nothing changes.

## Invariants

- **I1 No leak.** From the hotkey press (measured at the device, allowing for output latency) until passthrough reopens, no real-mic sample reaches the virtual mic. Passthrough reopens only when the key is physically up and nothing is queued, converting or playing.
- **I2 One writer.** Only the virtual-mic gate writes to the virtual mic. Cue sounds never reach it.
- **I3 Nothing recorded is kept.** Takes and cloned clips live in memory only and are zero-filled after use. The only stored audio is uploaded voice clips.
- **I4 Offline.** No network access at runtime.
- **I5 Voices kept.** Upgrades and errors never delete voices. Deletion happens only through Remove (confirmed) or an uninstall with "Keep" unticked.
- **I6 Full exit.** Closing the window ends every thread and the process.
- **I7 No keystroke capture.** Only the configured hotkey is recognised. No other key is stored, logged or blocked.
- **I8 One folder.** At runtime the app writes only inside its install folder's `data\`.
