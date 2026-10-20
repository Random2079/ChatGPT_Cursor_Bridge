# Build BridgeLauncher.exe → launch\ (pin-friendly stub, framework-dependent).
# Needs .NET 8 runtime on the machine; does NOT bundle the runtime (keeps ~150KB).
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Proj = Join-Path $Repo "launch\BridgeLauncher\BridgeLauncher.csproj"
$Out = Join-Path $Repo "launch"

if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw "dotnet SDK not found"
}

dotnet publish $Proj -c Release --self-contained false `
    -p:PublishSingleFile=false `
    -o $Out

$Exe = Join-Path $Out "BridgeLauncher.exe"
if (-not (Test-Path $Exe)) { throw "Build failed: missing $Exe" }
Write-Host "OK: $Exe ($([math]::Round((Get-Item $Exe).Length/1KB)) KB)"
Write-Host "Next: .\tools\install_desktop_shortcut.ps1  then pin the .lnk / exe to taskbar"
