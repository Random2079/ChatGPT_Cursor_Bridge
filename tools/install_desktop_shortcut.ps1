# Desktop shortcut for Bridge — ASR-safe by default (wscript), optional -UseExe.
# Defender Exploit Guard rule 01443614-… blocks fresh local BridgeLauncher.exe → Access denied.
param(
    [switch]$UseExe
)

$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Exe = Join-Path $Repo "launch\BridgeLauncher.exe"
$Vbs = Join-Path $Repo "launch.vbs"
$Ico = Join-Path $Repo "launch\app.ico"

$Desktop = [Environment]::GetFolderPath("Desktop")
$Lnk = Join-Path $Desktop "ChatGPT Cursor Bridge.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($Lnk)

$Wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
$preferExe = $UseExe -and (Test-Path $Exe)

if ($preferExe) {
    $s.TargetPath = "$Exe"
    $s.Arguments = ""
    $s.WorkingDirectory = "$Repo"
    $s.Description = "ChatGPT ↔ Cursor Bridge (exe — needs ASR exclusion)"
    Write-Host "OK: $Lnk"
    Write-Host "  → $Exe"
    Write-Host "NOTE: if Access denied — Defender ASR. Use without -UseExe, or:"
    Write-Host "      .\tools\allow_bridge_launcher.ps1  (admin)"
} else {
    if (-not (Test-Path $Vbs)) { throw "Missing launch.vbs" }
    $s.TargetPath = $Wscript
    $s.Arguments = "//nologo `"$Vbs`""
    $s.WorkingDirectory = "$Repo"
    $s.Description = "ChatGPT ↔ Cursor Bridge (wscript — pin this .lnk to taskbar)"
    if ($UseExe -and -not (Test-Path $Exe)) {
        Write-Host "WARN: -UseExe but BridgeLauncher.exe missing — using wscript."
    }
    Write-Host "OK: $Lnk"
    Write-Host "  → wscript $Vbs"
    Write-Host "Pin: ПКМ по этому ярлыку → Закрепить на панели задач"
    Write-Host "     (не по иконке python в панели — иначе общий python pin)"
}

if (Test-Path $Ico) {
    $s.IconLocation = "$Ico,0"
} else {
    Write-Host "WARN: launch\app.ico missing — default icon"
}

$s.WindowStyle = 1
$s.Save()
