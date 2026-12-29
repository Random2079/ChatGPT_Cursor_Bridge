[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Plan,
    [Parameter(Mandatory)][string]$Python,
    [ValidateSet('Audit','Rehearse','Apply')][string]$Mode = 'Audit',
    [string]$Go = ''
)
$ErrorActionPreference = 'Stop'
$runtime = Get-Item -LiteralPath $Python
if ($runtime.PSIsContainer -or $runtime.Name -ine 'python.exe') { throw 'Python must be an explicit python.exe' }
$arguments = @((Join-Path $PSScriptRoot 'm05_switch.py'), 'rollback', '--plan', $Plan, '--mode', $Mode)
if ($Go) { $arguments += @('--go', $Go) }
& $runtime.FullName @arguments
exit $LASTEXITCODE
