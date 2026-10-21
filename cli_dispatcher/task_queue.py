"""Durable sequential task queue — Codex plans/reviews, Cursor assists execute.

One active task at a time. Survives GUI restart via task_queue.json.
No auto-retry on error/uncertain. File writes only after manual Approve.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cli_dispatcher.session_store import default_data_dir

QUEUE_HISTORY_KEY = "Queue"

# Sequential lifecycle for one task
STATES = (
    "waiting",
    "planning",          # Codex plan
    "awaiting_approve",  # human gate
    "applying",          # validated patch/commands in worktree
    "executing",         # Cursor post-apply check (ask/plan, no yolo)
    "reviewing",         # Codex review
    "done",
    "failed",
    "stopped",
)

ACTIVE_STATES = frozenset(
    {"planning", "awaiting_approve", "applying", "executing", "reviewing"}
)
TERMINAL_STATES = frozenset({"done", "failed", "stopped"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class QueueTask:
    id: str
    title: str
    prompt: str
    project: str
    state: str = "waiting"
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    worktree: str | None = None
    branch: str | None = None
    codex_session_id: str | None = None
    cursor_session_id: str | None = None
    plan_text: str | None = None
    patch_text: str | None = None
    patch_files: list[str] = field(default_factory=list)
    patch_error: str | None = None
    commands: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)  # short log lines
    report: str | None = None
    error: str | None = None
    test_cmd: str = "git status --short"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> QueueTask:
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        data = {k: v for k, v in raw.items() if k in known}
        data.setdefault("id", str(uuid.uuid4()))
        data.setdefault("title", (data.get("prompt") or "task")[:48])
        data.setdefault("prompt", "")
        data.setdefault("project", "")
        data.setdefault("state", "waiting")
        data.setdefault("actions", [])
        data.setdefault("commands", [])
        data.setdefault("patch_files", [])
        data.setdefault("test_cmd", "git status --short")
        return cls(**data)


class TaskQueueStore:
    """JSON persistence for the queue (separate from sessions.json)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "task_queue.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = {
            "version": 1,
            "tasks": [],
            "active_id": None,
            "paused": False,
        }
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = raw
                self._data.setdefault("tasks", [])
                self._data.setdefault("active_id", None)
                self._data.setdefault("paused", False)
                self._data.setdefault("version", 1)
        except (OSError, json.JSONDecodeError):
            self._data = {
                "version": 1,
                "tasks": [],
                "active_id": None,
                "paused": False,
            }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    def list_tasks(self) -> list[QueueTask]:
        return [QueueTask.from_dict(t) for t in self._data.get("tasks") or [] if isinstance(t, dict)]

    def get(self, task_id: str) -> QueueTask | None:
        for t in self._data.get("tasks") or []:
            if isinstance(t, dict) and t.get("id") == task_id:
                return QueueTask.from_dict(t)
        return None

    def active_id(self) -> str | None:
        aid = self._data.get("active_id")
        return str(aid) if aid else None

    def set_paused(self, paused: bool) -> None:
        self._data["paused"] = bool(paused)
        self.save()

    def is_paused(self) -> bool:
        return bool(self._data.get("paused"))

    def add_task(
        self,
        prompt: str,
        project: str,
        *,
        test_cmd: str = "git status --short",
        title: str | None = None,
    ) -> QueueTask:
        text = (prompt or "").strip()
        if not text:
            raise ValueError("empty task prompt")
        proj = (project or "").strip()
        if not proj:
            raise ValueError("empty project path")
        task = QueueTask(
            id=str(uuid.uuid4()),
            title=(title or text.replace("\n", " ")[:48]),
            prompt=text,
            project=proj,
            state="waiting",
            test_cmd=(test_cmd or "git status --short").strip() or "git status --short",
        )
        task.actions.append(f"{_utc_now()} · queued")
        self._data.setdefault("tasks", []).append(task.to_dict())
        self.save()
        return task

    def update_task(self, task: QueueTask) -> None:
        task.updated_at = _utc_now()
        tasks = self._data.setdefault("tasks", [])
        for i, raw in enumerate(tasks):
            if isinstance(raw, dict) and raw.get("id") == task.id:
                tasks[i] = task.to_dict()
                self.save()
                return
        tasks.append(task.to_dict())
        self.save()

    def set_active(self, task_id: str | None) -> None:
        self._data["active_id"] = task_id
        self.save()

    def append_action(self, task_id: str, line: str) -> QueueTask | None:
        task = self.get(task_id)
        if not task:
            return None
        task.actions.append(f"{_utc_now()} · {line}")
        if len(task.actions) > 200:
            task.actions = task.actions[-200:]
        self.update_task(task)
        return task

    def next_waiting(self) -> QueueTask | None:
        for t in self.list_tasks():
            if t.state == "waiting":
                return t
        return None

    def has_active(self) -> bool:
        aid = self.active_id()
        if not aid:
            return False
        t = self.get(aid)
        return bool(t and t.state in ACTIVE_STATES)

    def clear_finished(self) -> int:
        """Remove done/failed/stopped tasks from the list. Returns count removed."""
        before = len(self._data.get("tasks") or [])
        self._data["tasks"] = [
            t
            for t in (self._data.get("tasks") or [])
            if isinstance(t, dict) and t.get("state") not in TERMINAL_STATES
        ]
        if self.active_id() and not self.get(self.active_id() or ""):
            self._data["active_id"] = None
        self.save()
        return before - len(self._data["tasks"])

    def recover_after_restart(self) -> list[str]:
        """Mark in-flight CLI steps as failed; keep awaiting_approve for manual gate.

        Returns human-readable notes about what changed.
        """
        notes: list[str] = []
        mid = frozenset({"planning", "applying", "executing", "reviewing"})
        for task in self.list_tasks():
            if task.state in mid:
                task.state = "failed"
                task.error = "Interrupted by GUI restart (no auto-retry)"
                task.actions.append(f"{_utc_now()} · interrupted by restart")
                self.update_task(task)
                notes.append(f"{task.id[:8]}… {task.title}: failed (restart)")
        aid = self.active_id()
        if aid:
            active = self.get(aid)
            if not active or active.state not in ACTIVE_STATES:
                self.set_active(None)
            elif active.state in mid:
                self.set_active(None)
        # After mid-flight failure, pause so waiting tasks do not auto-start.
        if notes:
            self.set_paused(True)
            notes.append("queue paused")
        return notes
