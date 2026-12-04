# 0005 — VB-Audio Virtual Cable as the virtual microphone

Status: accepted (owner, 2026-12-04)

Windows cannot add a microphone without a kernel audio driver, and a self-built driver needs EV code signing. VB-CABLE is signed, free for personal use and widely used. The app writes to "CABLE Input"; Discord and games select "CABLE Output". The installer installs the official pack only if it is missing (sha256 + Authenticode check, run from Inno's temp folder, one admin prompt, non-fatal on failure); the uninstaller offers removal only if it installed it.

**Considered:** Steam Streaming Microphone/Speakers (present, but WDM-KS only and no loopback — spike), VirtualDrivers' Virtual Audio Driver (test-signing required), SysVAD (needs our own signing), Voicemeeter (heavier mixer the owner did not ask for).
**Consequences:** a driver cannot live in a folder; during development it is installed once on the owner's PC (no restore point, owner's choice) and its removal steps are in `docs/dev-cleanup.md`. Redistribution is for the owner's personal use only.
