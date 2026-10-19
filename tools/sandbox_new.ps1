<#
.SYNOPSIS
  Create an isolated git worktree + branch ai/task-XXX for AI-Bridge work.

.DESCRIPTION
  - Does NOT modify main/master working files.
  - Does NOT merge, push, reset, or delete branches.
  - Worktree lives outside the main repo folder.
  - Aborts if branch or folder already exists.

.PARAMETER TaskId
  Short id, e.g. 001

.PARAMETER Title
  Slug fragment for folder name (letters/digits/dash)
#>
param(
    [Parameter(Mandatory = $true)][string]$TaskId,
    [Parameter(Mandatory = $true)][string]$Title
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

if ($TaskId -notmatch '^[A-Za-z0-9_-]+$') {
    throw "TaskId must be alphanumeric / _ / -"
}
$slug = ($Title.ToLower() -replace '[^a-z0-9]+', '-').Trim('-')
if (-not $slug) { throw "Title produced empty slug" }

$branch = "ai/task-$TaskId"
$SandboxRoot = "C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge"
$dest = Join-Path $SandboxRoot "ai-task-$TaskId-$slug"

Write-Host "Repo:    $RepoRoot"
Write-Host "Branch:  $branch"
Write-Host "Worktree:$dest"

$dirty = git status --porcelain
if ($dirty) {
    Write-Host "WARN: main tree is dirty. Worktree will be created from HEAD only:" -ForegroundColor Yellow
    git rev-parse --short HEAD
    Write-Host "Uncommitted files stay only in the main folder." -ForegroundColor Yellow
}

$existingBranch = git branch --list $branch
if ($existingBranch) {
    throw "Branch already exists: $branch (refuse recreate / reset)"
}
if (Test-Path $dest) {
    throw "Destination already exists: $dest"
}

New-Item -ItemType Directory -Path $SandboxRoot -Force | Out-Null

# Branch from current HEAD without checking it out in the main tree
git branch $branch HEAD
git worktree add $dest $branch

$taskDir = Join-Path $dest "tasks\task-$TaskId"
New-Item -ItemType Directory -Path $taskDir -Force | Out-Null
$brief = Join-Path $taskDir "BRIEF.md"
@"
# Task $TaskId — $Title

## Goal

(координатор заполняет)

## Done when

- [ ] …

## Allowed next tasks (if blocked after 4 attempts)

- …

## Attempts

| # | Summary | Result |
|---|---------|--------|
| 1 | | |

## Forbidden

- merge / push / reset / delete branch
- touch main working copy
- secrets / .env / financial accounts
"@ | Set-Content -Path $brief -Encoding UTF8

Write-Host ""
Write-Host "OK. Open this folder in Cursor for the executor:" -ForegroundColor Green
Write-Host "  $dest"
Write-Host "Brief: $brief"
Write-Host "No merge/push performed."
