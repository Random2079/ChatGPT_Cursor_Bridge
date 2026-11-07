"""Durable store for ``project_loop`` tasks — separate from legacy ``task_queue.json``.

File: ``project_tasks.json`` under the dispatcher data dir (or injected path).
Public status records never hold full payload / source / secrets; approved
context lives only in a local per-task artifact beside the store.
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cli_dispatcher.session_store import default_data_dir

NONTERMINAL_STATES = frozenset(
    {
        "consent",
        "prepare",
        "coordinator",
        "executor",
        "host_tests",
        "review",
        "running",
        "pending",
        "awaiting_plan",
    }
)
TERMINAL_STATES = frozenset({"complete", "done", "needs_user", "stopped", "failed", "error"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ProjectLoopRecord:
    id: str
    state: str = "needs_user"
    phase: str = "idle"
    project: str = ""
    goal: str = ""
    title: str = ""  # optional display name in history (not a project path)
    archived: bool = False
    chrome_session_id: str = ""
    test_cmd: str = ""
    sort_order: int | None = None  # lower = higher in waiting list; None = natural
    allowed_paths: list[str] = field(default_factory=list)
    content_hash: str = ""
    round: int = 0
    executor_count: int = 0
    deadline: str = ""
    deadline_monotonic_anchor: float | None = None
    wall_seconds: int = 3600
    max_executor: int = 6
    last_safe_phase: str = "idle"
    pending_operation: dict[str, Any] | None = None
    chrome_operations: list[dict[str, Any]] = field(default_factory=list)
    cursor_session_id: str | None = None
    error: str | None = None
    reason: str | None = None
    last_checks_passed: bool | None = None
    last_checks_skipped: bool = False
    last_task_related_passed: bool | None = None
    task_related_fix_attempts: int = 0
    scope_valid: bool = True
    ready_to_promote: bool = False
    history: list[dict[str, Any]] = field(default_factory=list)
    artifact_path: str | None = None
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    # Public flags only — never store payload/source/secrets here.
    secrets_detected: bool = False
    omission_count: int = 0

    def to_public_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # Belt-and-suspenders: drop accidental fat fields
        for banned in ("payload", "source", "secrets", "preview_payload", "raw_context"):
            d.pop(banned, None)
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProjectLoopRecord:
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        data = {k: v for k, v in raw.items() if k in known}
        data.setdefault("id", str(uuid.uuid4()))
        data.setdefault("state", "needs_user")
        data.setdefault("phase", "idle")
        data.setdefault("allowed_paths", [])
        data.setdefault("chrome_operations", [])
        data.setdefault("history", [])
        data.setdefault("max_executor", 6)
        data.setdefault("wall_seconds", 3600)
        return cls(**data)


class ProjectLoopStore:
    """Atomic JSON persistence for project-loop tasks (+ local artifacts)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "project_tasks.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir = self.path.parent / "project_loop_artifacts"
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {
            "version": 1,
            "tasks": [],
            "active_id": None,
            "lease": None,
        }
        self.load()
        self.recover()

    def load(self) -> None:
        with self._lock:
            if not self.path.is_file():
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data = raw
                    self._data.setdefault("tasks", [])
                    self._data.setdefault("active_id", None)
                    self._data.setdefault("lease", None)
                    self._data.setdefault("version", 1)
            except (OSError, json.JSONDecodeError):
                self._data = {
                    "version": 1,
                    "tasks": [],
                    "active_id": None,
                    "lease": None,
                }

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.path)

    def recover(self) -> list[str]:
        """After restart: every nonterminal task → ``needs_user`` (no auto-resend)."""
        changed: list[str] = []
        with self._lock:
            for t in self._data.get("tasks") or []:
                if not isinstance(t, dict):
                    continue
                st = str(t.get("state") or "")
                if st in NONTERMINAL_STATES or st == "running":
                    t["state"] = "needs_user"
                    t["phase"] = "needs_user"
                    t["reason"] = "recovered after restart — no auto-resend"
                    t["error"] = t.get("error") or "recovered after restart"
                    # Keep pending_operation for audit but mark not runnable
                    pend = t.get("pending_operation")
                    if isinstance(pend, dict):
                        pend["status"] = "abandoned_after_restart"
                        pend["resend_forbidden"] = True
                    t["updated_at"] = _utc_now()
                    hist = t.setdefault("history", [])
                    if isinstance(hist, list):
                        hist.append(
                            {
                                "ts": _utc_now(),
                                "event": "recover",
                                "detail": "nonterminal→needs_user",
                            }
                        )
                    changed.append(str(t.get("id")))
            if self._data.get("active_id") and changed:
                # Clear active lease after crash recovery
                self._data["active_id"] = None
                self._data["lease"] = None
            if changed:
                self.save()
        return changed

    def list(self) -> list[ProjectLoopRecord]:
        with self._lock:
            return [
                ProjectLoopRecord.from_dict(t)
                for t in self._data.get("tasks") or []
                if isinstance(t, dict)
            ]

    def get(self, task_id: str) -> ProjectLoopRecord | None:
        with self._lock:
            for t in self._data.get("tasks") or []:
                if isinstance(t, dict) and t.get("id") == task_id:
                    return ProjectLoopRecord.from_dict(t)
        return None

    def active_id(self) -> str | None:
        with self._lock:
            aid = self._data.get("active_id")
            return str(aid) if aid else None

    def create(
        self,
        *,
        project: str,
        goal: str,
        chrome_session_id: str,
        test_cmd: str,
        allowed_paths: list[str] | None = None,
        content_hash: str = "",
        deadline: str = "",
        wall_seconds: int = 3600,
        max_executor: int = 6,
        omission_count: int = 0,
        secrets_detected: bool = False,
        artifact: dict[str, Any] | None = None,
    ) -> ProjectLoopRecord:
        with self._lock:
            tid = str(uuid.uuid4())
            artifact_path = None
            if artifact is not None:
                artifact_path = str(self._write_artifact(tid, artifact))
            rec = ProjectLoopRecord(
                id=tid,
                state="prepare",
                phase="prepare",
                project=project,
                goal=goal,
                chrome_session_id=chrome_session_id,
                test_cmd=test_cmd,
                allowed_paths=list(allowed_paths or []),
                content_hash=content_hash,
                deadline=deadline,
                wall_seconds=int(wall_seconds),
                max_executor=int(max_executor),
                artifact_path=artifact_path,
                omission_count=int(omission_count),
                secrets_detected=bool(secrets_detected),
                last_safe_phase="prepare",
            )
            self._data.setdefault("tasks", []).append(rec.to_public_dict())
            self.save()
            return rec

    def update(self, record: ProjectLoopRecord) -> ProjectLoopRecord:
        with self._lock:
            record.updated_at = _utc_now()
            tasks = self._data.setdefault("tasks", [])
            for i, t in enumerate(tasks):
                if isinstance(t, dict) and t.get("id") == record.id:
                    tasks[i] = record.to_public_dict()
                    self.save()
                    return record
            tasks.append(record.to_public_dict())
            self.save()
            return record

    def set_pending(
        self,
        task_id: str,
        *,
        phase: str,
        operation_id: str,
        kind: str,
        detail: dict[str, Any] | None = None,
    ) -> ProjectLoopRecord | None:
        """Persist phase + unique operation_id + pending **before** side-effect."""
        with self._lock:
            rec = self.get(task_id)
            if rec is None:
                return None
            rec.phase = phase
            rec.state = "running" if rec.state not in TERMINAL_STATES else rec.state
            rec.pending_operation = {
                "operation_id": operation_id,
                "kind": kind,
                "phase": phase,
                "status": "pending",
                "started": _utc_now(),
                "detail": detail or {},
            }
            rec.last_safe_phase = phase
            rec.history.append(
                {
                    "ts": _utc_now(),
                    "event": "pending",
                    "operation_id": operation_id,
                    "kind": kind,
                    "phase": phase,
                }
            )
            return self.update(rec)

    def finish_pending(
        self,
        task_id: str,
        *,
        operation_id: str,
        outcome: str,
        error: str | None = None,
        chrome_ref: dict[str, Any] | None = None,
    ) -> ProjectLoopRecord | None:
        with self._lock:
            rec = self.get(task_id)
            if rec is None:
                return None
            pend = rec.pending_operation or {}
            if pend.get("operation_id") == operation_id:
                pend["status"] = outcome
                pend["finished"] = _utc_now()
                if error:
                    pend["error"] = error
                rec.pending_operation = pend
            if chrome_ref:
                rec.chrome_operations.append(chrome_ref)
            rec.history.append(
                {
                    "ts": _utc_now(),
                    "event": "finish_pending",
                    "operation_id": operation_id,
                    "outcome": outcome,
                    "error": error,
                }
            )
            return self.update(rec)

    def acquire_lease(self, task_id: str, *, holder: str) -> bool:
        with self._lock:
            lease = self._data.get("lease")
            active = self._data.get("active_id")
            if lease and active and active != task_id:
                return False
            if active and active != task_id:
                return False
            self._data["active_id"] = task_id
            self._data["lease"] = {
                "task_id": task_id,
                "holder": holder,
                "since": _utc_now(),
            }
            self.save()
            return True

    def release_lease(self, task_id: str) -> None:
        with self._lock:
            if self._data.get("active_id") == task_id:
                self._data["active_id"] = None
                self._data["lease"] = None
                self.save()

    def rename_task(self, task_id: str, title: str) -> ProjectLoopRecord | None:
        """Rename history label only — does not touch project files."""
        with self._lock:
            rec = self.get(task_id)
            if rec is None:
                return None
            rec.title = (title or "").strip()[:120]
            rec.history.append(
                {"ts": _utc_now(), "event": "rename", "detail": rec.title}
            )
            return self.update(rec)

    def delete_task(self, task_id: str, *, confirm: bool) -> bool:
        """Remove a history record. Active / leased tasks are refused."""
        if not confirm:
            return False
        with self._lock:
            if self._data.get("active_id") == task_id:
                return False
            lease = self._data.get("lease") or {}
            if isinstance(lease, dict) and lease.get("task_id") == task_id:
                return False
            tasks = self._data.setdefault("tasks", [])
            kept: list[Any] = []
            removed = False
            for t in tasks:
                if isinstance(t, dict) and t.get("id") == task_id:
                    st = str(t.get("state") or "")
                    if st in NONTERMINAL_STATES or st == "running":
                        return False
                    removed = True
                    continue
                kept.append(t)
            if not removed:
                return False
            self._data["tasks"] = kept
            self.save()
            return True

    def reorder_tasks(self, ordered_ids: list[str]) -> bool:
        """Reorder saved/waiting tasks. Active task position is frozen."""
        with self._lock:
            active = self._data.get("active_id")
            tasks = [t for t in (self._data.get("tasks") or []) if isinstance(t, dict)]
            by_id = {str(t.get("id")): t for t in tasks}
            if active and active not in by_id:
                active = None
            # Refuse silently dropping unknown ids; require full set equality.
            if set(ordered_ids) != set(by_id):
                return False
            if active:
                # Active must stay at the same relative index as before.
                old_index = next(i for i, t in enumerate(tasks) if t.get("id") == active)
                new_index = ordered_ids.index(active)
                if old_index != new_index:
                    return False
            rebuilt = [by_id[i] for i in ordered_ids]
            for i, t in enumerate(rebuilt):
                t["sort_order"] = i
            self._data["tasks"] = rebuilt
            self.save()
            return True

    def move_task(self, task_id: str, *, direction: int) -> bool:
        """Move one step up (-1) or down (+1). Active task cannot move."""
        with self._lock:
            if self._data.get("active_id") == task_id:
                return False
            tasks = [t for t in (self._data.get("tasks") or []) if isinstance(t, dict)]
            ids = [str(t.get("id")) for t in tasks]
            if task_id not in ids:
                return False
            i = ids.index(task_id)
            j = i + int(direction)
            if j < 0 or j >= len(ids):
                return False
            active = self._data.get("active_id")
            if active and ids[j] == active:
                return False
            ids[i], ids[j] = ids[j], ids[i]
            return self.reorder_tasks(ids)

    def merge_artifact(self, task_id: str, patch: dict[str, Any]) -> None:
        """Shallow-merge keys into the durable per-task artifact (no secrets)."""
        with self._lock:
            artifact = self.read_artifact(task_id) or {}
            artifact.update(patch or {})
            path = self._write_artifact(task_id, artifact)
            rec = self.get(task_id)
            if rec is not None and not rec.artifact_path:
                rec.artifact_path = str(path)
                self.update(rec)

    def add_report(self, task_id: str, kind: str, text: str) -> None:
        """Bounded, filtered run details for the final GUI report (not public status)."""
        with self._lock:
            artifact = self.read_artifact(task_id) or {}
            reports = artifact.setdefault('reports', [])
            reports.append({'kind': kind, 'text': text[:14000], 'ts': _utc_now()})
            artifact['reports'] = reports[-36:]
            self._write_artifact(task_id, artifact)

    def read_artifact(self, task_id: str) -> dict[str, Any] | None:
        rec = self.get(task_id)
        if not rec or not rec.artifact_path:
            path = self.artifacts_dir / f"{task_id}.json"
        else:
            path = Path(rec.artifact_path)
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _write_artifact(self, task_id: str, artifact: dict[str, Any]) -> Path:
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        path = self.artifacts_dir / f"{task_id}.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return path
