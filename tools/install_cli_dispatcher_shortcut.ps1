# Desktop shortcut → pythonw launch_gui.py (no console)
$ErrorActionPreference = "Stop"
$wt = Split-Path $PSScriptRoot -Parent
$pyw = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\pythonw.exe"
if (-not (Test-Path $pyw)) {
  $cmd = Get-Command pythonw -ErrorAction SilentlyContinue
  if ($cmd) { $pyw = $cmd.Source }
}
if (-not $pyw -or -not (Test-Path $pyw)) {
  throw "pythonw.exe not found"
}
$launch = Join-Path $wt "launch_gui.py"
$desktop = [Environment]::GetFolderPath("Desktop")
$lnkPath = Join-Path $desktop "CLI Chat Dispatcher.lnk"
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($lnkPath)
$lnk.TargetPath = $pyw
$lnk.Arguments = "`"$launch`""
$lnk.WorkingDirectory = $wt
$lnk.WindowStyle = 7
$lnk.Description = "CLI Chat Dispatcher (Codex/Cursor)"
$lnk.Save()
Write-Host "OK: $lnkPath"
Write-Host "Target: $pyw `"$launch`""
