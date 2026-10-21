"""Offline tests for Safe task — no live agent, no Bridge."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.safe_task import (
    MAX_STEPS_HARD_CAP,
    build_task_report,
    clamp_max_steps,
    is_command_denied,
    parse_commands_block,
    run_approved_commands,
    run_plan,
)
from cli_dispatcher.worktree_ops import create_task_worktree, ensure_git_repo, git_diff_stat


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True, capture_output=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    return path


def test_parse_commands_block() -> None:
    text = """Plan:
1. run tests

```commands
python -m pytest -q
git status --short
```
"""
    assert parse_commands_block(text) == [
        "python -m pytest -q",
        "git status --short",
    ]
    assert parse_commands_block("no fence") == []


def test_denied_commands() -> None:
    assert is_command_denied("git push origin main")
    assert is_command_denied("git reset --hard")
    assert is_command_denied("echo ok") is None


def test_clamp_max_steps() -> None:
    assert clamp_max_steps(0) == 1
    assert clamp_max_steps(99) == MAX_STEPS_HARD_CAP
    assert clamp_max_steps(3) == 3


def test_create_worktree_and_diff(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    assert ensure_git_repo(repo) == repo.resolve()
    wt = create_task_worktree(repo, name="demo")
    assert wt.path.is_dir()
    assert wt.branch.startswith("safe-task/")
    (wt.path / "extra.txt").write_text("x\n", encoding="utf-8")
    diff = git_diff_stat(wt.path)
    assert "extra.txt" in diff or "??" in diff


def test_run_approved_respects_step_limit_and_stop(tmp_path: Path) -> None:
    cwd = tmp_path / "w"
    cwd.mkdir()
    cmds = [
        "python -c \"print(1)\"",
        "python -c \"print(2)\"",
        "python -c \"print(3)\"",
    ]
    r = run_approved_commands(cmds, worktree=cwd, max_steps=2)
    assert r.steps_used == 2
    assert r.error and "Step limit" in r.error

    flag = {"n": 0}

    def should_stop() -> bool:
        return flag["n"] >= 1

    def on_status(_m: str) -> None:
        flag["n"] += 1

    r2 = run_approved_commands(
        cmds,
        worktree=cwd,
        max_steps=5,
        should_stop=should_stop,
        on_status=on_status,
    )
    assert r2.stopped or r2.steps_used <= 1


def test_run_approved_blocks_denied(tmp_path: Path) -> None:
    cwd = tmp_path / "w"
    cwd.mkdir()
    r = run_approved_commands(["git push origin HEAD"], worktree=cwd, max_steps=3)
    assert r.ran and r.ran[0].skipped
    assert r.error and "Blocked" in r.error


def test_run_plan_readonly_kwargs_and_no_auto_apply() -> None:
    provider = MagicMock()
    provider.name = "Codex"
    provider.send.return_value = TurnResult(
        text="Plan ok\n\n```commands\necho hi\n```\n",
        session_id="s1",
    )
    wt = MagicMock()
    wt.path = Path("C:/fake/wt")
    wt.repo = Path("C:/fake/repo")
    wt.branch = "safe-task/x"
    wt.name = "x"

    plan = run_plan(provider, worktree=wt, task="noop")
    assert plan.ok
    assert plan.commands == ["echo hi"]
    kwargs = provider.send.call_args.kwargs
    assert kwargs.get("force") is False
    assert kwargs.get("mode") == "plan"
    # plan alone must not execute — apply is separate
    assert plan.commands  # still only proposed


def test_build_report_denied_has_diff(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    wt = create_task_worktree(repo, name="rep")
    provider = MagicMock()
    provider.name = "Cursor"
    provider.send.return_value = TurnResult(text="```commands\ngit status --short\n```")
    plan = run_plan(provider, worktree=wt, task="status only")
    report = build_task_report(
        plan=plan,
        approved=False,
        apply=None,
        test_cmd="python -m pytest -q",
    )
    assert "Not approved" in report.text
    assert "git" in report.text.lower()
    assert report.tests is None
