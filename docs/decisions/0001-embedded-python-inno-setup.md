# 0001 — Ship an embedded CPython folder with Inno Setup, not a frozen exe

Status: accepted (owner, 2026-12-04)

The app is Python + PyTorch CUDA (~3 GB). We ship an unmodified python-build-standalone CPython 3.12 with hash-locked wheels installed into it, plus models, packed by Inno Setup into one setup exe that installs one per-user folder. Shortcuts run `runtime\pythonw.exe -I -m trace_vc`. What runs installed is byte-for-byte what `uv` installed in development, it can be repaired by reinstalling, and there is no bootloader for antivirus to flag.

**Considered:** PyInstaller (onefile extracts ~4 GB on every launch; onedir bootloader is a common false positive; CUDA DLL discovery), Nuitka (fragile with torch), NSIS (2 GB limit), MSI/WiX (heavy), MSIX (cannot install a driver).
**Consequences:** Setup.exe must stay under ~4.2e9 bytes (gate at 4.0e9: SIZE001); unsigned, so SmartScreen warns once; the per-user `runtime\` is user-writable (accepted: same-user malware already has the user's rights; the elevated VB-Cable step never runs from that folder).
