"""Offline tests for Safe-task patch validate/apply — no live agent."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.safe_patch import (
    apply_unified_diff,
    extract_paths_from_diff,
    parse_diff_block,
    resolve_inside_worktree,
    validate_unified_diff,
)
from cli_dispatcher.safe_task import apply_approved_plan, run_plan
from cli_dispatcher.worktree_ops import create_task_worktree


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "t@t.t"], cwd=path, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "t"], cwd=path, check=True, capture_output=True
    )
    (path / "README.md").write_text("hello\n", encoding="utf-8")
    (path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True
    )
    return path


SAMPLE_DIFF = """diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1 +1,2 @@
 hello
+safe-task-marker
"""


def test_parse_diff_block() -> None:
    text = "plan\n\n```diff\n" + SAMPLE_DIFF + "```\n"
    assert "safe-task-marker" in (parse_diff_block(text) or "")
    assert parse_diff_block("nope") is None


def test_extract_paths() -> None:
    assert extract_paths_from_diff(SAMPLE_DIFF) == ["README.md"]


def test_path_escape_blocked(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    bad = """diff --git a/../../evil.txt b/../../evil.txt
--- a/../../evil.txt
+++ b/../../evil.txt
@@ -0,0 +1 @@
+x
"""
    v = validate_unified_diff(bad, worktree=wt, main_repo=tmp_path / "main")
    assert not v.ok
    assert v.error
    assert any(x in v.error for x in ("escapes", "invalid", ".."))


def test_absolute_path_blocked(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    bad = """diff --git a/C:/Windows/note.txt b/C:/Windows/note.txt
--- a/C:/Windows/note.txt
+++ b/C:/Windows/note.txt
@@ -0,0 +1 @@
+x
"""
    v = validate_unified_diff(bad, worktree=wt)
    assert not v.ok


def test_env_file_blocked(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    bad = """diff --git a/.env b/.env
--- a/.env
+++ b/.env
@@ -0,0 +1 @@
+SECRET=1
"""
    v = validate_unified_diff(bad, worktree=wt)
    assert not v.ok
    assert "blocked" in (v.error or "")


def test_resolve_inside_worktree(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    assert resolve_inside_worktree(wt, "a/b.py") is not None
    assert resolve_inside_worktree(wt, "../x.py") is None
    assert resolve_inside_worktree(wt, "C:/x.py") is None


def test_apply_patch_only_in_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    wt = create_task_worktree(repo, name="patch")
    main_readme = (repo / "README.md").read_text(encoding="utf-8")
    v = validate_unified_diff(SAMPLE_DIFF, worktree=wt.path, main_repo=repo)
    assert v.ok
    ret = apply_unified_diff(SAMPLE_DIFF, worktree=wt.path, main_repo=repo)
    assert ret.ok, ret.error
    assert "safe-task-marker" in (wt.path / "README.md").read_text(encoding="utf-8")
    # main copy unchanged
    assert (repo / "README.md").read_text(encoding="utf-8") == main_readme


def test_refuse_apply_on_main_repo(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    ret = apply_unified_diff(SAMPLE_DIFF, worktree=repo, main_repo=repo)
    assert not ret.ok
    assert "main" in (ret.error or "").lower()


def test_run_plan_parses_and_validates_patch() -> None:
    provider = MagicMock()
    provider.name = "Codex"
    provider.send.return_value = TurnResult(
        text=(
            "Plan\n\n```diff\n"
            + SAMPLE_DIFF
            + "```\n\n```commands\ngit status --short\n```\n"
        )
    )
    wt = MagicMock()
    wt.path = Path("C:/fake/wt")
    wt.repo = Path("C:/fake/repo")
    # validate will fail path resolve on fake C: — use real tmp via monkeypatch in next test
    plan = run_plan(provider, worktree=wt, task="add marker")
    assert plan.patch_text is not None
    # fake paths → validation error expected on Windows resolve of C:/fake
    # Either ok or patch_error set; commands still parsed
    assert plan.commands == ["git status --short"]


def test_apply_approved_plan_with_real_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    wt_info = create_task_worktree(repo, name="ap")
    provider = MagicMock()
    provider.name = "Codex"
    provider.send.return_value = TurnResult(
        text=(
            "Plan\n\n```diff\n"
            + SAMPLE_DIFF
            + "```\n\n```commands\ngit status --short\n```\n"
        )
    )
    plan = run_plan(provider, worktree=wt_info, task="marker")
    assert plan.has_valid_patch, plan.patch_error
    assert plan.can_approve
    main_before = (repo / "README.md").read_text(encoding="utf-8")
    apply = apply_approved_plan(plan, max_steps=3, test_cmd="")
    assert apply.patch and apply.patch.ok, apply.error
    assert "safe-task-marker" in (wt_info.path / "README.md").read_text(encoding="utf-8")
    assert (repo / "README.md").read_text(encoding="utf-8") == main_before
    assert apply.ran and apply.ran[0].exit_code == 0


def test_invalid_patch_blocks_approve_flag(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    wt_info = create_task_worktree(repo, name="bad")
    provider = MagicMock()
    provider.name = "Codex"
    provider.send.return_value = TurnResult(
        text=(
            "```diff\n"
            "diff --git a/../outside.txt b/../outside.txt\n"
            "--- a/../outside.txt\n"
            "+++ b/../outside.txt\n"
            "@@ -0,0 +1 @@\n"
            "+x\n"
            "```\n"
        )
    )
    plan = run_plan(provider, worktree=wt_info, task="evil")
    assert plan.patch_error
    assert not plan.can_approve
    apply = apply_approved_plan(plan)
    assert apply.error and "invalid patch" in apply.error.lower() or "Blocked" in (apply.error or "")
