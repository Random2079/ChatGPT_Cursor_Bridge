# Admin: allow BridgeLauncher.exe past Defender ASR (rule 01443614-…).
# Default Desktop shortcut uses wscript and does NOT need this.
#Requires -RunAsAdministrator
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Exe = Join-Path $Repo "launch\BridgeLauncher.exe"
$LaunchDir = Join-Path $Repo "launch"

if (-not (Test-Path $Exe)) {
    Write-Host "Building launcher first..."
    & (Join-Path $PSScriptRoot "build_launcher.ps1")
}

Add-MpPreference -AttackSurfaceReductionOnlyExclusions $Exe
Add-MpPreference -ExclusionPath $LaunchDir
Unblock-File $Exe -ErrorAction SilentlyContinue

Write-Host "OK: ASR exclusion for $Exe"
Write-Host "    ExclusionPath $LaunchDir"
Write-Host "Next: .\tools\install_desktop_shortcut.ps1 -UseExe"
