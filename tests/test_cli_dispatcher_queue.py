"""Offline tests for sequential task queue — no live agent, no Bridge."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.queue_runner import QueueRunner
from cli_dispatcher.task_queue import ACTIVE_STATES, TaskQueueStore


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "t@t.t"], cwd=path, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "t"], cwd=path, check=True, capture_output=True
    )
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    return path


def _plan_text_with_patch() -> str:
    return """Plan:
1. add marker

```diff
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1,1 +1,2 @@
 hi
+queue-marker
```

```commands
git status --short
```
"""


def test_store_persist_and_order(tmp_path: Path) -> None:
    path = tmp_path / "task_queue.json"
    store = TaskQueueStore(path)
    a = store.add_task("first", str(tmp_path / "p"), title="A")
    b = store.add_task("second", str(tmp_path / "p"), title="B")
    assert a.state == "waiting"
    assert store.next_waiting().id == a.id  # type: ignore[union-attr]
    store2 = TaskQueueStore(path)
    titles = [t.title for t in store2.list_tasks()]
    assert titles == ["A", "B"]
    assert store2.get(b.id) is not None


def test_recover_midflight_pauses(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    store = TaskQueueStore(path)
    t = store.add_task("x", str(tmp_path), title="mid")
    t.state = "executing"
    store.update_task(t)
    store.set_active(t.id)
    notes = store.recover_after_restart()
    assert any("failed" in n for n in notes)
    assert store.is_paused()
    assert store.get(t.id).state == "failed"  # type: ignore[union-attr]
    assert not store.has_active()


def test_recover_keeps_awaiting_approve(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    store = TaskQueueStore(path)
    t = store.add_task("x", str(tmp_path), title="gate")
    t.state = "awaiting_approve"
    t.plan_text = "plan"
    t.worktree = str(tmp_path)
    store.update_task(t)
    store.set_active(t.id)
    notes = store.recover_after_restart()
    assert notes == []
    assert store.get(t.id).state == "awaiting_approve"  # type: ignore[union-attr]
    assert store.active_id() == t.id


def test_full_cycle_with_fakes(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "repo")
    store = TaskQueueStore(tmp_path / "q.json")
    store.add_task("add marker to README", str(repo), title="marker")

    codex = MagicMock()
    codex.name = "Codex"
    cursor = MagicMock()
    cursor.name = "Cursor"

    # plan → review → plan for waiting task
    codex.send.side_effect = [
        TurnResult(text=_plan_text_with_patch(), session_id="codex-1", outcome="ok"),
        TurnResult(
            text="PASS\n- marker added\n- low risk",
            session_id="codex-1",
            outcome="ok",
        ),
        TurnResult(text=_plan_text_with_patch(), session_id="codex-2", outcome="ok"),
    ]
    cursor.send.return_value = TurnResult(
        text="Looks like README gained queue-marker.",
        session_id="cur-1",
        outcome="ok",
    )

    # Keep worktrees under tmp
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    from cli_dispatcher import worktree_ops

    monkeypatch.setattr(
        worktree_ops,
        "task_worktrees_root",
        lambda: tmp_path / "wts",
    )

    runner = QueueRunner(store, codex=codex, cursor=cursor)
    step1 = runner.start_next_waiting()
    assert step1 is not None
    assert step1.need_approve
    assert step1.task.state == "awaiting_approve"
    assert store.has_active()

    # Second task stays waiting while first is active
    store.add_task("other", str(repo), title="wait2")
    assert runner.start_next_waiting() is None
    waiting = [t for t in store.list_tasks() if t.state == "waiting"]
    assert len(waiting) == 1

    plan = runner.get_pending_plan()
    assert plan is not None and plan.can_approve
    step2 = runner.approve_and_continue(step1.task, plan)
    assert step2.ok
    assert step2.task.state == "done"
    assert step2.advance_next
    assert "queue-marker" in (step2.task.report or "")
    assert not store.has_active()
    assert not store.is_paused()

    # Next waiting can start
    step3 = runner.start_next_waiting()
    assert step3 is not None
    assert step3.task.title == "wait2"


def test_fail_stops_queue_no_advance(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "repo")
    store = TaskQueueStore(tmp_path / "q.json")
    store.add_task("bad", str(repo), title="bad")
    store.add_task("later", str(repo), title="later")

    codex = MagicMock()
    codex.name = "Codex"
    cursor = MagicMock()
    cursor.name = "Cursor"
    codex.send.return_value = TurnResult(
        text="", error="stalled", outcome="stalled", session_id="c1"
    )

    monkeypatch.setattr(
        "cli_dispatcher.worktree_ops.task_worktrees_root",
        lambda: tmp_path / "wts",
    )

    runner = QueueRunner(store, codex=codex, cursor=cursor)
    step = runner.start_next_waiting()
    assert step is not None
    assert not step.ok
    assert step.task.state == "failed"
    assert not step.advance_next
    assert store.is_paused()
    assert runner.start_next_waiting() is None  # paused
    later = store.get([t.id for t in store.list_tasks() if t.title == "later"][0])
    assert later and later.state == "waiting"


def test_active_states_constant() -> None:
    assert "awaiting_approve" in ACTIVE_STATES
    assert "done" not in ACTIVE_STATES
