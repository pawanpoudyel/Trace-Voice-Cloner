Read [AGENTS.md](AGENTS.md); it is the single source of rules for this repo.

Claude-specific:
- Bash tool: `source scripts/env.sh` at the start of every command that runs uv (shell state does not persist between calls, so chain it: `source scripts/env.sh && uv run --frozen ...`).
- PowerShell tool: `. .\scripts\env.ps1; uv run --frozen ...`.
- Prefer the Read, Grep and Edit tools over shell equivalents; run from the repo root.
