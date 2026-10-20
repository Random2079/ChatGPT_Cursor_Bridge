# Desktop shortcut → BridgeLauncher.exe (taskbar-pin friendly), fallback wscript launch.vbs.
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Exe = Join-Path $Repo "launch\BridgeLauncher.exe"
$Vbs = Join-Path $Repo "launch.vbs"

$Desktop = [Environment]::GetFolderPath("Desktop")
$Lnk = Join-Path $Desktop "ChatGPT Cursor Bridge.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($Lnk)

if (Test-Path $Exe) {
    $s.TargetPath = "$Exe"
    $s.Arguments = ""
    $s.WorkingDirectory = "$Repo"
    $s.Description = "ChatGPT ↔ Cursor Bridge (pin this to taskbar)"
    Write-Host "OK: $Lnk"
    Write-Host "  → $Exe"
    Write-Host "Pin: right-click taskbar icon while running → Pin to taskbar"
    Write-Host "     or right-click this .lnk → Show more → Pin to taskbar"
} else {
    if (-not (Test-Path $Vbs)) { throw "Missing BridgeLauncher.exe and launch.vbs. Run tools\build_launcher.ps1 first." }
    $Wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
    $s.TargetPath = $Wscript
    $s.Arguments = "//nologo `"$Vbs`""
    $s.WorkingDirectory = "$Repo"
    $s.Description = "ChatGPT ↔ Cursor Bridge GUI (vbs fallback — not ideal for taskbar pin)"
    Write-Host "WARN: BridgeLauncher.exe missing — using wscript fallback (bad for taskbar pin)."
    Write-Host "      Run: .\tools\build_launcher.ps1"
    Write-Host "OK: $Lnk → wscript $Vbs"
}

$s.WindowStyle = 1
$s.Save()
