# 0005 — VB-Audio Virtual Cable as the virtual microphone

Status: accepted (owner, 2026-12-04)

Windows cannot add a microphone without a kernel audio driver, and a self-built driver needs EV code signing. VB-CABLE is signed, free for personal use and widely used. The app writes to "CABLE Input"; Discord and games select "CABLE Output". The installer installs the official pack only if it is missing (sha256 + Authenticode check, run from Inno's temp folder, one admin prompt, non-fatal on failure); the uninstaller offers removal only if it installed it.

**Considered:** Steam Streaming Microphone/Speakers (present, but WDM-KS only and no loopback — spike), VirtualDrivers' Virtual Audio Driver (test-signing required), SysVAD (needs our own signing), Voicemeeter (heavier mixer the owner did not ask for).
**Consequences:** a driver cannot live in a folder; during development it is installed once on the owner's PC (no restore point, owner's choice). To remove it, run VB-Audio's `VBCABLE_Setup_x64.exe` as administrator, click Remove Driver and reboot. Redistribution is for the owner's personal use only.

**Amended 2026-12-04 (owner):** VB-Cable's licence forbids integrating its package into another installer without the author's agreement, so the installer does not bundle it. When VB-Cable is missing, the installer downloads the official pack, verifies sha256 + signer, keeps it unmodified in `{app}\redist\vbcable\` and runs VB-Audio's own setup. The uninstaller removes VB-Cable automatically if this app installed it (it never reboots by itself); a pre-existing VB-Cable is left alone.
