[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Plan,
    [Parameter(Mandatory)][string]$Python,
    [ValidateSet('Audit','Rehearse','Apply')][string]$Mode = 'Audit',
    [string]$Go = '',
    [ValidateSet('','after_migration','extension_aside','after_registration')][string]$InterruptAt = ''
)
$ErrorActionPreference = 'Stop'
$runtime = Get-Item -LiteralPath $Python
if ($runtime.PSIsContainer -or $runtime.Name -ine 'python.exe') { throw 'Python must be an explicit python.exe' }
$arguments = @((Join-Path $PSScriptRoot 'm05_switch.py'), 'switch', '--plan', $Plan, '--mode', $Mode)
if ($Go) { $arguments += @('--go', $Go) }
if ($InterruptAt) { $arguments += @('--interrupt-at', $InterruptAt) }
& $runtime.FullName @arguments
exit $LASTEXITCODE
