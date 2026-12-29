# Bridge extension update: copy the staged build over the installed unpacked one.
# Only files whose SHA-256 differs are replaced. A backup is taken first and the
# copied files are re-hashed. -Rollback restores the newest backup.
#
#   .\tools\update_extension.ps1 -WhatIf        # plan only, no writes
#   .\tools\update_extension.ps1               # apply
#   .\tools\update_extension.ps1 -Rollback     # restore previous files
#
# The script never touches chrome://extensions, never reloads the extension and
# never restarts Bridge. It only writes inside the target directory.

[CmdletBinding(SupportsShouldProcess = $true)]
param(
  [string]$Source = (Join-Path $PSScriptRoot '..\work\m9137-staging\extension_test'),
  [string]$Target = (Join-Path $PSScriptRoot '..\work\bimg2b\extension_test'),
  [string]$BackupRoot = (Join-Path $PSScriptRoot '..\work\m9137-staging\backups'),
  [switch]$Rollback
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Resolve-Existing([string]$path, [string]$label) {
  if (-not (Test-Path -LiteralPath $path -PathType Container)) {
    throw "$label not found: $path"
  }
  return (Resolve-Path -LiteralPath $path).ProviderPath.TrimEnd('\')
}

function Get-Sha([string]$path) {
  if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
  # .NET instead of Get-FileHash: the cmdlet honours $WhatIfPreference and would
  # return nothing during -WhatIf, breaking the plan.
  $stream = [System.IO.File]::OpenRead($path)
  try {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try { $bytes = $sha.ComputeHash($stream) } finally { $sha.Dispose() }
  } finally { $stream.Dispose() }
  return ([System.BitConverter]::ToString($bytes)).Replace('-', '')
}

$source = Resolve-Existing $Source 'Staged build'
$target = Resolve-Existing $Target 'Installed extension'
if ($source -eq $target) { throw 'Source and target resolve to the same directory.' }
if ($source.StartsWith($target + '\') -or $target.StartsWith($source + '\')) {
  throw 'Source and target must not be nested.'
}

$sourceManifest = Join-Path $source 'manifest.json'
$targetManifest = Join-Path $target 'manifest.json'
foreach ($manifest in @($sourceManifest, $targetManifest)) {
  if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) { throw "manifest.json missing: $manifest" }
}
$sourceJson = Get-Content -LiteralPath $sourceManifest -Raw | ConvertFrom-Json
$targetJson = Get-Content -LiteralPath $targetManifest -Raw | ConvertFrom-Json
$sourcePerms = @($sourceJson.permissions) -join ','
$targetPerms = @($targetJson.permissions) -join ','
if ($sourcePerms -ne $targetPerms) {
  throw "Permission mismatch. Staged: $sourcePerms. Installed: $targetPerms. Refusing to change permissions."
}
if ($sourceJson.version -ne $targetJson.version) {
  Write-Warning "Version differs: staged $($sourceJson.version), installed $($targetJson.version)."
}

if ($Rollback) {
  if (-not (Test-Path -LiteralPath $BackupRoot -PathType Container)) { throw "No backups: $BackupRoot" }
  $latest = Get-ChildItem -LiteralPath $BackupRoot -Directory |
    Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'files') } |
    Sort-Object Name -Descending | Select-Object -First 1
  if (-not $latest) { throw "No backup set in $BackupRoot" }
  $restore = Join-Path $latest.FullName 'files'
  $names = Get-ChildItem -LiteralPath $restore -File | Select-Object -ExpandProperty Name
  if (-not $names) { throw "Backup set is empty: $($latest.FullName)" }
  Write-Host "Rollback from $($latest.Name): $($names -join ', ')"
  foreach ($name in $names) {
    $from = Join-Path $restore $name
    $to = Join-Path $target $name
    $expected = Get-Sha $from
    if ($PSCmdlet.ShouldProcess($to, 'Restore from backup')) {
      Copy-Item -LiteralPath $from -Destination $to -Force
      if ((Get-Sha $to) -ne $expected) { throw "Restore hash mismatch: $name" }
    }
  }
  Write-Host 'Rollback verified. Reload the extension in chrome://extensions and refresh the ChatGPT tab.'
  return
}

$changed = @()
foreach ($file in Get-ChildItem -LiteralPath $source -File) {
  $to = Join-Path $target $file.Name
  if ((Get-Sha $file.FullName) -ne (Get-Sha $to)) { $changed += $file.Name }
}
if (-not $changed) {
  Write-Host 'Nothing to update: installed files already match the staged build.'
  return
}
Write-Host "Files to update ($($changed.Count)): $($changed -join ', ')"

# Hash every pair before any write, so -WhatIf still reports a complete plan.
$plan = @()
foreach ($name in $changed) {
  $plan += [pscustomobject]@{
    Name     = $name
    From     = Join-Path $source $name
    To       = Join-Path $target $name
    Expected = (Get-Sha (Join-Path $source $name))
  }
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = Join-Path $BackupRoot $stamp
$backupFiles = Join-Path $backup 'files'
if ($PSCmdlet.ShouldProcess($backup, 'Create backup')) {
  New-Item -ItemType Directory -Path $backupFiles -Force | Out-Null
  foreach ($item in $plan) {
    if (Test-Path -LiteralPath $item.To -PathType Leaf) {
      Copy-Item -LiteralPath $item.To -Destination (Join-Path $backupFiles $item.Name) -Force
    }
  }
  $changed | Set-Content -LiteralPath (Join-Path $backup 'updated.txt') -Encoding UTF8
  Write-Host "Backup: $backup"
}

foreach ($item in $plan) {
  if ($PSCmdlet.ShouldProcess($item.To, 'Copy staged file')) {
    Copy-Item -LiteralPath $item.From -Destination $item.To -Force
    if ((Get-Sha $item.To) -ne $item.Expected) { throw "Post-copy hash mismatch: $($item.Name)" }
  }
}

if (-not $WhatIfPreference) {
  $mismatch = @()
  foreach ($file in Get-ChildItem -LiteralPath $source -File) {
    if ((Get-Sha $file.FullName) -ne (Get-Sha (Join-Path $target $file.Name))) { $mismatch += $file.Name }
  }
  if ($mismatch) { throw "Final verification failed: $($mismatch -join ', ')" }
  Write-Host 'Verified: installed files match the staged build.'
  Write-Host "Rollback: .\tools\update_extension.ps1 -Rollback   (backup $stamp)"
}
