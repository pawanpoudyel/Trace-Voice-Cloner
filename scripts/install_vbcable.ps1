<#
.SYNOPSIS
  Slice 1, owner present: download, verify and install VB-Audio Virtual Cable (the app's virtual mic).

.DESCRIPTION
  Run from the repo root in a NORMAL (non-admin) PowerShell:
      powershell -ExecutionPolicy Bypass -File scripts\install_vbcable.ps1               # download, verify, install
      powershell -ExecutionPolicy Bypass -File scripts\install_vbcable.ps1 -DownloadOnly # verify only, no admin
      powershell -ExecutionPolicy Bypass -File scripts\install_vbcable.ps1 -Verify       # after the reboot

  What it does:
    1. Downloads the official pack into <repo>\.scratch\tools\vbcable\ (gitignored). Nothing else is downloaded.
    2. Checks the zip's sha256 against the pinned value, then checks that VBCABLE_Setup_x64.exe carries a VALID
       Authenticode signature from VB-Audio (Vincent Burel). Stops on any mismatch.
    3. Starts ONLY that setup program elevated (one UAC prompt). In its window, click "Install Driver".
       No restore point, no other admin action.
    4. Writes INSTALL_LOG.txt next to the pack and adds the driver to docs\dev-cleanup.md ("Installed" table).
    5. VB-Audio says: reboot after installation. After rebooting, run with -Verify.

  The pack folder is also how you REMOVE the driver later: run VBCABLE_Setup_x64.exe as administrator,
  click "Remove Driver", reboot. Keep .scratch\tools\vbcable\ until then.
#>
[CmdletBinding()]
param(
    [switch]$DownloadOnly,
    [switch]$Verify,
    # Experimental: VB-Audio documents no silent mode. '-i -h' is unconfirmed (design spike R6).
    [switch]$TrySilent
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$PackUrl = 'https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip'
$PackSha256 = 'bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90'  # pinned 2026-12-04, signer BUREL VINCENT (valid)
$Dir = Join-Path $Repo '.scratch\tools\vbcable'
$Zip = Join-Path $Dir 'VBCABLE_Driver_Pack46.zip'
$Unpacked = Join-Path $Dir 'pack46'
$Setup = Join-Path $Unpacked 'VBCABLE_Setup_x64.exe'
$Log = Join-Path $Dir 'INSTALL_LOG.txt'
$Cleanup = Join-Path $Repo 'docs\dev-cleanup.md'

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Stop-With([string]$Text) { Write-Host "STOPPED: $Text" -ForegroundColor Red; exit 1 }
function Add-LogLine([string]$Text) {
    $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    Add-Content -Path $Log -Value "$stamp  $Text" -Encoding UTF8
}
function Test-CablePresent {
    $found = Get-CimInstance Win32_SoundDevice | Where-Object { $_.Name -like '*VB-Audio Virtual Cable*' }
    return [bool]$found
}

if ($Verify) {
    Write-Step 'Checking that Windows sees VB-Cable'
    if (Test-CablePresent) { Write-Host 'Windows: VB-Audio Virtual Cable present.' } else { Write-Host 'Windows: not found (rebooted yet?).' }
    Write-Step 'Checking with the app (python -m trace_vc.tools.has_cable)'
    Push-Location $Repo
    try {
        . (Join-Path $Repo 'scripts\env.ps1')
        & uv run --frozen python -m trace_vc.tools.has_cable
        $code = $LASTEXITCODE
        if ($code -eq 0) { Write-Host 'App: CABLE Input / CABLE Output found.' -ForegroundColor Green }
        else { Write-Host "App: cable NOT found (exit $code)." -ForegroundColor Yellow }
        Write-Step 'Hardware tests (they should run now instead of skipping)'
        & uv run --frozen pytest tests/hw -m hw -rs -q
    } finally { Pop-Location }
    exit $code
}

$elevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if ($elevated) { Stop-With 'Run this from a normal PowerShell. It asks for admin only for the VB-Audio setup itself.' }

if (Test-CablePresent) {
    Write-Host 'VB-Audio Virtual Cable is already installed. Nothing to do. (Run with -Verify to test it.)' -ForegroundColor Green
    exit 0
}

New-Item -ItemType Directory -Force -Path $Dir | Out-Null

if (-not (Test-Path $Zip)) {
    Write-Step "Downloading $PackUrl"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $PackUrl -OutFile $Zip -UseBasicParsing
}

$hash = (Get-FileHash -Algorithm SHA256 -Path $Zip).Hash.ToLowerInvariant()
Write-Step "sha256 $hash"
if ($PackSha256 -ne '__PIN_ME__' -and $hash -ne $PackSha256) {
    Stop-With "sha256 mismatch: expected $PackSha256. Delete $Zip and re-run, or tell Claude the new hash."
}

if (Test-Path $Unpacked) { Remove-Item -Recurse -Force $Unpacked }
Expand-Archive -Path $Zip -DestinationPath $Unpacked
if (-not (Test-Path $Setup)) { Stop-With "VBCABLE_Setup_x64.exe not found in the pack" }

$sig = Get-AuthenticodeSignature -FilePath $Setup
$signer = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '(none)' }
Write-Step "Signature: $($sig.Status) / $signer"
if ($sig.Status -ne 'Valid') { Stop-With "signature is $($sig.Status), not Valid" }
if ($signer -notmatch 'Burel|VB-Audio') { Stop-With "unexpected signer: $signer" }
Add-LogLine "verified pack46 sha256=$hash signer=$signer"

if ($DownloadOnly) { Write-Host 'Download and checks OK. Not installing (-DownloadOnly).' -ForegroundColor Green; exit 0 }

Write-Step 'Starting VB-Audio setup as administrator (one UAC prompt). In its window click "Install Driver".'
$params = @{ FilePath = $Setup; Verb = 'RunAs'; Wait = $true; PassThru = $true; WorkingDirectory = $Unpacked }
if ($TrySilent) { $params.ArgumentList = @('-i', '-h') }
try { $proc = Start-Process @params } catch { Add-LogLine 'UAC declined or setup failed to start'; Stop-With 'admin prompt declined; nothing was installed.' }
Add-LogLine "setup exit code $($proc.ExitCode) (silent=$TrySilent)"
Write-Host "Setup finished with exit code $($proc.ExitCode)."

$row = "| VB-Audio Virtual Cable driver (Pack46) | Windows driver store (devices ""CABLE Input"" / ""CABLE Output"") | the app's virtual mic (slice 1) | Run ``.scratch\tools\vbcable\pack46\VBCABLE_Setup_x64.exe`` as administrator -> **Remove Driver** -> reboot | $((Get-Date).ToString('yyyy-MM-dd')) |"
$lines = [System.Collections.Generic.List[string]](Get-Content -Path $Cleanup -Encoding UTF8)
$plannedAt = $lines.FindIndex([Predicate[string]] { param($l) $l -like '## Planned*' })
$installedPart = if ($plannedAt -ge 0) { $lines.GetRange(0, $plannedAt) } else { $lines }
if (-not ($installedPart | Where-Object { $_ -like '| VB-Audio Virtual Cable driver (Pack46)*' })) {
    $at = if ($plannedAt -ge 0) { $plannedAt } else { $lines.Count }
    while ($at -gt 0 -and $lines[$at - 1].Trim() -eq '') { $at-- }
    $lines.Insert($at, $row)
    [IO.File]::WriteAllLines($Cleanup, $lines, (New-Object Text.UTF8Encoding($false)))
    Write-Host 'Added the driver to docs\dev-cleanup.md.'
}

Write-Host ''
Write-Host 'NEXT: reboot Windows (VB-Audio requires it), then run:' -ForegroundColor Green
Write-Host '  powershell -ExecutionPolicy Bypass -File scripts\install_vbcable.ps1 -Verify'
