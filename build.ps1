$ErrorActionPreference = "Stop"
. "$PSScriptRoot\scripts\env.ps1"
if (-not $?) { exit 1 }
uv run --frozen python "$PSScriptRoot\scripts\build.py" @args
exit $LASTEXITCODE
