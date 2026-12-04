# Dev-machine cleanup list

Everything the build process put on the owner's PC **outside this repo**, and how to remove it once the app is packaged. Inside the repo, all dev installs live in gitignored folders (`.venv/`, `.cache/`, `.models/`, `.devdata/`, `build/`, `dist/`, `.scratch/`) — deleting the repo folder removes them.

Rule for every agent: add a row here the moment anything is created outside the repo.

## Installed / written outside the repo

| What | Where | Why | How to remove | Added |
|---|---|---|---|---|
| uv download cache, 4.5 GB total (includes PyTorch cu128 ~3 GB from the first design spike; may also hold older downloads from other projects) | `%LOCALAPPDATA%\uv\cache` | first spike installs, before the in-repo cache rule | `uv cache clean` — it is only a cache; other projects re-download on demand | 2026-12-04 |
| NVIDIA CUDA compute cache (4 tiny files) | `%APPDATA%\NVIDIA\ComputeCache` | CUDA JIT cache, shared by every CUDA app; folder pre-existed | leave it (shared); or delete the folder's contents | 2026-12-04 |
| Registry key for uv's in-repo Python 3.12.13 | `HKCU\Software\Python\Astral\CPython3.12.13` | `uv python install` registers by default | `reg delete "HKCU\Software\Python\Astral\CPython3.12.13" /f` (future installs use `--no-registry`) | 2026-12-04 |
| HF cache version marker rewritten (1 byte) | `%USERPROFILE%\.cache\huggingface\hub\version.txt` | transformers import before HF_HOME was set | harmless; leave it | 2026-12-04 |
| One 1.7 KB uv interpreter-info cache file (`interpreter-v4\...\bb2f25cbead3e6a6.msgpack`), written to the default uv cache by a uv command run before `cache-dir` took effect | `%LOCALAPPDATA%\uv\cache\interpreter-v4` | toolchain build | covered by the uv cache row above (`uv cache clean`) | 2026-12-04 |
| Empty uv credentials lock file | `%APPDATA%\uv\credentials\credentials.toml.lock` | created by uv | delete the file | 2026-12-04 |
| VB-Audio Virtual Cable driver (Pack46), installed by the owner via `scripts\install_vbcable.ps1` (setup exit 0; works without a reboot) | Windows driver store (devices "CABLE Input" / "CABLE Output" / "CABLE In 16ch") | the app's virtual microphone (slice 1) | Run `.scratch\tools\vbcable\pack46\VBCABLE_Setup_x64.exe` (in this repo) **as administrator** → click **Remove Driver** → reboot. Keep that folder until you have done this. If it is gone: `scripts\install_vbcable.ps1 -DownloadOnly` re-downloads and verifies the same pack. VB-Cable does not appear in "Installed apps". | 2026-12-04 |
| Windows default recording device switched to "CABLE Output" | Windows Sound settings (Recording tab) | side effect of the VB-Cable install (not done by our code) | Sound settings → Input → choose "Microphone (FDUCE SL40 Audio Device)" (or right-click it in the Recording tab → Set as Default Device) | 2026-12-04 |

## Checked and untouched (2026-12-04)
`%USERPROFILE%\.cache\torch`, `%APPDATA%\uv\python`.
