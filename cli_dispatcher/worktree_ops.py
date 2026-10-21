"""Isolated git worktrees for Safe task — never touches Bridge SQLite/CDP."""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from cli_dispatcher.session_store import default_data_dir


def task_worktrees_root() -> Path:
    d = default_data_dir() / "task_worktrees"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class WorktreeInfo:
    repo: Path
    path: Path
    branch: str
    name: str


def _run_git(args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def ensure_git_repo(path: Path) -> Path:
    path = path.resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"Project path not found: {path}")
    probe = _run_git(["rev-parse", "--show-toplevel"], cwd=path)
    if probe.returncode != 0:
        raise ValueError(f"Not a git repository: {path}")
    return Path(probe.stdout.strip()).resolve()


def _safe_slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", text.strip())[:40].strip("-")
    return s or "task"


def create_task_worktree(
    project: Path,
    *,
    name: str | None = None,
    base_ref: str = "HEAD",
) -> WorktreeInfo:
    """Create a new linked worktree under ~/.cli_chat_dispatcher/task_worktrees/."""
    repo = ensure_git_repo(project)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    slug = _safe_slug(name or repo.name)
    wt_name = f"{slug}-{stamp}"
    branch = f"safe-task/{wt_name}"
    path = task_worktrees_root() / wt_name
    if path.exists():
        raise FileExistsError(f"Worktree path already exists: {path}")

    # New branch from base_ref, then worktree
    br = _run_git(["branch", branch, base_ref], cwd=repo)
    if br.returncode != 0:
        raise RuntimeError(br.stderr.strip() or br.stdout.strip() or "git branch failed")

    add = _run_git(["worktree", "add", str(path), branch], cwd=repo)
    if add.returncode != 0:
        _run_git(["branch", "-D", branch], cwd=repo)
        raise RuntimeError(add.stderr.strip() or add.stdout.strip() or "git worktree add failed")

    return WorktreeInfo(repo=repo, path=path.resolve(), branch=branch, name=wt_name)


def git_diff_stat(worktree: Path) -> str:
    parts: list[str] = []
    for args in (
        ["status", "--short"],
        ["diff", "--stat"],
        ["diff"],
    ):
        r = _run_git(args, cwd=worktree)
        label = " ".join(args)
        body = (r.stdout or r.stderr or "").strip()
        parts.append(f"## git {label}\n{body or '(empty)'}")
    return "\n\n".join(parts)


def remove_task_worktree(info: WorktreeInfo) -> None:
    """Best-effort cleanup (optional; manual test can leave worktree)."""
    rm = _run_git(["worktree", "remove", "--force", str(info.path)], cwd=info.repo)
    if rm.returncode != 0 and info.path.exists():
        # fallback: detach registry then delete folder not implemented — leave for user
        pass
    _run_git(["branch", "-D", info.branch], cwd=info.repo)
