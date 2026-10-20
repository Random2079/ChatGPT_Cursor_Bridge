# Create Desktop shortcut → launch.vbs (no console), like YouTube_Translator / HH.
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Vbs = Join-Path $Repo "launch.vbs"
if (-not (Test-Path $Vbs)) { throw "Missing launch.vbs: $Vbs" }

$Desktop = [Environment]::GetFolderPath("Desktop")
$Lnk = Join-Path $Desktop "ChatGPT Cursor Bridge.lnk"
$Wscript = Join-Path $env:SystemRoot "System32\wscript.exe"

$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($Lnk)
$s.TargetPath = $Wscript
$s.Arguments = "//nologo `"$Vbs`""
$s.WorkingDirectory = "$Repo"
$s.Description = "ChatGPT ↔ Cursor Bridge GUI"
$s.WindowStyle = 1
$s.Save()

Write-Host "OK: $Lnk"
Write-Host "  → $Wscript //nologo `"$Vbs`""
