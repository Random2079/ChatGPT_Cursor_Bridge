# Shows main-repo cleanliness and existing AI sandboxes. No mutations.
$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

Write-Host "=== Repo: $RepoRoot ===" -ForegroundColor Cyan
git status -sb
Write-Host ""
Write-Host "=== Worktrees ===" -ForegroundColor Cyan
git worktree list
Write-Host ""

$SandboxRoot = "C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge"
if (Test-Path $SandboxRoot) {
    Write-Host "=== Sandbox folders ===" -ForegroundColor Cyan
    Get-ChildItem $SandboxRoot -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName }
} else {
    Write-Host "Sandbox root not created yet: $SandboxRoot"
}

$dirty = git status --porcelain
if ($dirty) {
    Write-Host ""
    Write-Host "WARN: main working tree has uncommitted changes." -ForegroundColor Yellow
    Write-Host "New worktrees attach to HEAD commit only (not unstaged files)." -ForegroundColor Yellow
}
