# 0003 — One per-user install folder holding app, models and user data

Status: accepted (owner, 2026-12-04)

The owner wants the app "neatly in one location with a clean uninstall". Everything installs to `%LOCALAPPDATA%\Programs\Trace Voice Cloner\`; voices, settings and logs live in its `data\` subfolder (opened by the "Open data folder" button). Installs are per-user (`PrivilegesRequired=lowest`), so the folder is writable without admin; only the VB-Cable step elevates. Upgrades replace `runtime\` and `models\` and never touch `data\` (check INSTALL001). Uninstall removes the whole folder unless "Keep my voices and settings" (unticked by default) is ticked.

**Considered:** Program Files + `%APPDATA%` (the conventional split; two locations, admin for every install — rejected by the owner's one-location rule).
**Consequences:** `storage/paths.py` is the only place that knows locations (PATH001); a bug in an installer delete rule could hit voices, hence INSTALL001 and installer tests; data backups before migrations go to `data\_backup\`.
