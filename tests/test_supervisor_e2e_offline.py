"""Offline end-to-end supervisor path: prep → plan/execute → checks → evaluate → report.

Uses a disposable fixture project (never SubRipper / originals). No Live Send.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from cli_dispatcher.desktop_r2 import create_hello_project, ensure_sandbox_root
from cli_dispatcher.desktop_r3 import (
    list_dirty_paths,
    materialize_disposable_copy,
    resolve_safe_working_copy,
    NeedsUserWorkingCopy,
)
from cli_dispatcher.project_context import build_baseline, prepare_project
from cli_dispatcher.project_loop import MAX_TASK_RELATED_FIX_ATTEMPTS, ProjectLoopRunner
from cli_dispatcher.project_loop_store import ProjectLoopStore
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.session_store import SessionStore
from tests.test_project_loop import FakeChrome, FakeCursor


def _git_source(tmp: Path) -> Path:
    src = tmp / "fixture_app"
    src.mkdir(parents=True)
    (src / "README.md").write_text("# fixture\n", encoding="utf-8")
    (src / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (src / "check_ok.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (src / "tests").mkdir()
    (src / "tests" / "test_shared.py").write_text(
        "def test_shared_a():\n    assert False, 'baseline'\n"
        "def test_shared_b():\n    assert False, 'baseline'\n"
        "def test_shared_c():\n    assert False, 'baseline'\n",
        encoding="utf-8",
    )
    (src / "tests" / "test_task.py").write_text(
        "from app import VALUE\n\ndef test_value():\n    assert VALUE == 2\n",
        encoding="utf-8",
    )
    (src / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=src, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=src, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=src, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=src, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=src, check=True, capture_output=True)
    return src


def test_resolve_safe_working_copy_rematerializes_without_overwrite(tmp_path: Path) -> None:
    src = _git_source(tmp_path / "origin")
    root = ensure_sandbox_root(tmp_path / "sandbox")
    dirty_copy = materialize_disposable_copy(src, root)
    (dirty_copy / "wip.txt").write_text("do not lose me\n", encoding="utf-8")
    assert list_dirty_paths(dirty_copy)
    before = (dirty_copy / "wip.txt").read_text(encoding="utf-8")

    fresh, meta = resolve_safe_working_copy(
        dirty_copy, source_origin=str(src), sandbox_root=root
    )
    assert meta["rematerialized"] is True
    assert fresh.resolve() != dirty_copy.resolve()
    assert not list_dirty_paths(fresh)
    assert (dirty_copy / "wip.txt").read_text(encoding="utf-8") == before
    assert "wip.txt" in meta["dirty_paths"]


def test_repeat_hello_ignores_service_artifact_but_not_user_wip(tmp_path: Path) -> None:
    root = ensure_sandbox_root(tmp_path / "sandbox")
    project = create_hello_project(root)
    artifact = project / "hello_dispatcher.txt"
    artifact.write_bytes(b"GPT_CURSOR_BRIDGE_OK")
    fresh, meta = resolve_safe_working_copy(project, source_origin=None, sandbox_root=root)
    assert fresh.resolve() == project.resolve()
    assert meta["reused"] is True and meta["rematerialized"] is False
    assert artifact.read_bytes() == b"GPT_CURSOR_BRIDGE_OK"
    baseline = build_baseline(project, ["hello_dispatcher.txt"])
    assert "hello_dispatcher.txt" not in baseline["dirty"]

    notes = project / "notes.txt"
    notes.write_text("user wip\n", encoding="utf-8")
    before = notes.read_text(encoding="utf-8")
    with pytest.raises(NeedsUserWorkingCopy) as ei:
        resolve_safe_working_copy(project, source_origin=None, sandbox_root=root)
    assert "notes.txt" in str(ei.value)
    assert "hello_dispatcher.txt" not in ei.value.dirty_paths
    assert notes.read_text(encoding="utf-8") == before
    assert artifact.read_bytes() == b"GPT_CURSOR_BRIDGE_OK"
    assert "notes.txt" in build_baseline(project, ["hello_dispatcher.txt"])["dirty"]


def test_resolve_safe_working_copy_needs_user_without_origin(tmp_path: Path) -> None:
    src = _git_source(tmp_path / "origin")
    root = ensure_sandbox_root(tmp_path / "sandbox")
    dirty_copy = materialize_disposable_copy(src, root)
    (dirty_copy / "wip.txt").write_text("x\n", encoding="utf-8")
    with pytest.raises(NeedsUserWorkingCopy) as ei:
        resolve_safe_working_copy(dirty_copy, source_origin=None, sandbox_root=root)
    assert "wip.txt" in str(ei.value)
    assert "wip.txt" in ei.value.dirty_paths


def test_supervisor_offline_baseline_shared_failures_then_complete(tmp_path: Path) -> None:
    """Fixture suite: 3 shared red + 1 task test. Fix VALUE→2; complete despite shared red."""
    src = _git_source(tmp_path / "origin")
    root = ensure_sandbox_root(tmp_path / "sandbox")
    copy = materialize_disposable_copy(src, root)
    # Source stays untouched.
    src_app = (src / "app.py").read_text(encoding="utf-8")

    test_cmd = f'python -m pytest -q tests'
    prev = prepare_project(
        copy,
        "set VALUE to 2 so test_value passes",
        chrome_session_id="chrome-pin-test",
        test_cmd=test_cmd,
        allowed_paths=["app.py", "tests/test_task.py"],
    )
    assert not prev.error

    def edit_value(prompt: str, **kwargs):
        ws = kwargs.get("workspace")
        if ws:
            Path(ws, "app.py").write_text("VALUE = 2\n", encoding="utf-8")
        return TurnResult(text="VALUE=2", session_id="cur-1", outcome="ok", model="auto")

    chrome = FakeChrome(
        [
            {"action": "execute", "instruction": "set VALUE=2 in app.py", "reason": "fix task test"},
            {"action": "complete", "instruction": "", "reason": "task test green; shared baseline remains"},
        ]
    )
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    runner = ProjectLoopRunner(
        store,
        chrome,
        FakeCursor(handler=edit_value),
        session_store=SessionStore(tmp_path / "sessions.json"),
        wall_seconds=120,
        max_executor=MAX_TASK_RELATED_FIX_ATTEMPTS + 1,
    )
    rec = runner.run(prev, approved=True)
    assert rec.state == "complete", rec.error
    assert rec.last_task_related_passed is True
    assert rec.ready_to_promote is True
    assert (src / "app.py").read_text(encoding="utf-8") == src_app
    assert (copy / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    final = (store.read_artifact(rec.id) or {}).get("final_report") or {}
    assert final.get("ready_to_promote") is True
    assert final.get("result_path") == str(copy)
    # Shared baseline failures still reported.
    checked = final.get("checked") or {}
    assert checked.get("task_related_passed") is True
    baseline = checked.get("baseline_failures") or []
    assert any("test_shared" in str(k) for k in baseline)


def test_supervisor_caps_task_related_fix_attempts(tmp_path: Path) -> None:
    src = _git_source(tmp_path / "origin")
    # Make task test already green in source so only synthetic new failures come from executor.
    (src / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    (src / "tests" / "test_shared.py").write_text(
        "def test_shared_a():\n    assert True\n"
        "def test_shared_b():\n    assert True\n"
        "def test_shared_c():\n    assert True\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "-A"], cwd=src, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "green"], cwd=src, check=True, capture_output=True)
    root = ensure_sandbox_root(tmp_path / "sandbox")
    copy = materialize_disposable_copy(src, root)

    def always_break(prompt: str, **kwargs):
        ws = kwargs.get("workspace")
        if ws:
            # Introduce a new failing module each time.
            Path(ws, "boom.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
            Path(ws, "check_ok.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        return TurnResult(text="still broken", session_id="cur-1", outcome="ok", model="auto")

    replies = [{"action": "execute", "instruction": f"fix try {i}", "reason": "r"} for i in range(8)]
    replies.append({"action": "complete", "instruction": "", "reason": "should not reach"})
    chrome = FakeChrome(replies)
    prev = prepare_project(
        copy,
        "keep green",
        chrome_session_id="chrome-pin-test",
        test_cmd="python check_ok.py",
        allowed_paths=["app.py", "check_ok.py", "boom.py"],
    )
    store = ProjectLoopStore(tmp_path / "tasks.json")
    runner = ProjectLoopRunner(
        store,
        chrome,
        FakeCursor(handler=always_break),
        session_store=SessionStore(tmp_path / "s.json"),
        wall_seconds=180,
        max_executor=6,
    )
    rec = runner.run(prev, approved=True)
    assert rec.state == "needs_user"
    assert "fix attempts exhausted" in (rec.error or "").lower() or rec.task_related_fix_attempts >= MAX_TASK_RELATED_FIX_ATTEMPTS
    assert rec.executor_count <= MAX_TASK_RELATED_FIX_ATTEMPTS + 1
    assert rec.ready_to_promote is False
