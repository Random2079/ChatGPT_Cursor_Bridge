"""Run one queue task: Codex plan → Approve → apply → Cursor check → Codex review."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cli_dispatcher.cli_events import CliEvent
from cli_dispatcher.providers.base import ChatProvider, OnDelta, OnEvent, OnStatus, TurnResult
from cli_dispatcher.safe_task import (
    PlanResult,
    apply_approved_plan,
    build_task_report,
    run_plan,
)
from cli_dispatcher.safe_patch import validate_unified_diff
from cli_dispatcher.task_queue import QueueTask, TaskQueueStore
from cli_dispatcher.worktree_ops import create_task_worktree

REVIEW_PROMPT = """You are the reviewer (read-only). Worktree:
{worktree}

Original task:
{task}

Executor notes:
{executor_notes}

Git status / diff summary:
{diff}

Reply with:
1) PASS or FAIL on the first line
2) 3–6 short bullets of what changed / risks
Do not edit files. Do not call tools.
"""

EXECUTOR_PROMPT = """You are the executor assistant (read-only / ask). Worktree:
{worktree}

Approved plan was applied by the dispatcher (patch/commands). Original task:
{task}

Plan excerpt:
{plan}

Run only mental check + describe what you see. Prefer citing `git status` mentally.
Do NOT edit files. Do NOT call mutating tools. Short summary only.
"""


@dataclass
class QueueStepResult:
    task: QueueTask
    ok: bool
    error: str | None = None
    need_approve: bool = False
    finished: bool = False
    advance_next: bool = False


class QueueRunner:
    def __init__(
        self,
        store: TaskQueueStore,
        *,
        codex: ChatProvider,
        cursor: ChatProvider,
        on_event: OnEvent | None = None,
        on_status: OnStatus | None = None,
        on_delta: OnDelta | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        self.store = store
        self.codex = codex
        self.cursor = cursor
        self.on_event = on_event
        self.on_status = on_status
        self.on_delta = on_delta
        self.should_stop = should_stop
        self._pending_plan: PlanResult | None = None

    def _emit(self, kind: str, summary: str, detail: str = "", provider: str = "") -> None:
        if self.on_event:
            self.on_event(CliEvent(kind, summary, detail, provider=provider))
        if self.on_status:
            self.on_status(f"{summary}" + (f" · {detail}" if detail else ""))

    def _stop_requested(self) -> bool:
        return bool(self.should_stop and self.should_stop())

    def _fail(self, task: QueueTask, err: str, *, outcome_hint: str = "failed") -> QueueStepResult:
        task.state = "failed"
        task.error = err
        task.actions.append(f"FAIL · {err}")
        self.store.update_task(task)
        self.store.set_active(None)
        self.store.set_paused(True)  # stop queue; no auto-retry / no next task
        self._pending_plan = None
        self._emit("error", outcome_hint, err, provider="Queue")
        return QueueStepResult(task=task, ok=False, error=err, finished=True, advance_next=False)

    def start_next_waiting(self) -> QueueStepResult | None:
        """Pick next waiting task and run Codex planning (until approve)."""
        if self.store.is_paused():
            return None
        if self.store.has_active():
            return None
        task = self.store.next_waiting()
        if not task:
            return None
        return self.run_planning(task)

    def run_planning(self, task: QueueTask) -> QueueStepResult:
        if self._stop_requested():
            task.state = "stopped"
            task.error = "Stopped by user"
            self.store.update_task(task)
            self.store.set_active(None)
            self.store.set_paused(True)
            return QueueStepResult(task=task, ok=False, error=task.error, finished=True)

        project = Path(task.project)
        if not project.exists():
            return self._fail(task, f"project not found: {project}")

        task.state = "planning"
        self.store.set_active(task.id)
        self.store.append_action(task.id, "Codex planning…")
        self._emit("stage", "queue planning", task.title, provider="Codex")

        try:
            wt = create_task_worktree(project, name=project.name)
        except Exception as exc:  # noqa: BLE001
            return self._fail(task, f"worktree: {exc}")

        task.worktree = str(wt.path)
        task.branch = wt.branch
        self.store.update_task(task)

        plan = run_plan(
            self.codex,
            worktree=wt,
            task=task.prompt,
            session_id=task.codex_session_id,
            on_delta=self.on_delta,
            on_status=self.on_status,
            on_event=self.on_event,
            should_stop=self.should_stop,
        )
        if plan.turn.session_id:
            task.codex_session_id = plan.turn.session_id
        task.plan_text = plan.plan_text
        task.commands = list(plan.commands)
        task.patch_text = plan.patch_text
        task.patch_files = list(plan.patch_files)
        task.patch_error = plan.patch_error

        if self._stop_requested() or plan.turn.stopped:
            task.state = "stopped"
            task.error = "Stopped during planning"
            self.store.update_task(task)
            self.store.set_active(None)
            self.store.set_paused(True)
            return QueueStepResult(task=task, ok=False, error=task.error, finished=True)

        outcome = getattr(plan.turn, "outcome", "ok") or "ok"
        if outcome in ("stalled", "disconnect", "uncertain"):
            return self._fail(
                task,
                plan.turn.error or f"planning outcome={outcome}",
                outcome_hint=outcome,
            )
        if plan.error and not plan.plan_text:
            return self._fail(task, plan.error)
        if plan.patch_error and not plan.commands:
            return self._fail(task, f"invalid patch: {plan.patch_error}")
        if not plan.can_approve:
            return self._fail(task, "nothing to approve (no valid patch/commands)")

        task.state = "awaiting_approve"
        self.store.append_action(task.id, "awaiting Approve")
        self.store.update_task(task)
        self._pending_plan = plan
        self._emit("stage", "awaiting Approve", task.title, provider="Queue")
        return QueueStepResult(task=task, ok=True, need_approve=True)

    def get_pending_plan(self) -> PlanResult | None:
        return self._pending_plan

    def set_pending_plan(self, plan: PlanResult | None) -> None:
        self._pending_plan = plan

    def rebuild_plan_from_task(self, task: QueueTask) -> PlanResult | None:
        """After GUI restart, rebuild PlanResult for Approve from stored fields."""
        if not task.worktree or not task.plan_text:
            return None
        from cli_dispatcher.worktree_ops import WorktreeInfo
        from cli_dispatcher.providers.base import TurnResult

        wt = WorktreeInfo(
            repo=Path(task.project).resolve(),
            path=Path(task.worktree),
            branch=task.branch or "",
            name=Path(task.worktree).name,
        )
        # Re-validate patch if present
        patch_text = task.patch_text
        patch_error = task.patch_error
        patch_files = list(task.patch_files)
        if patch_text and not patch_error:
            v = validate_unified_diff(
                patch_text, worktree=wt.path, main_repo=wt.repo
            )
            if not v.ok:
                patch_error = v.error
            else:
                patch_text = v.diff_text
                patch_files = list(v.files)
        plan = PlanResult(
            worktree=wt,
            task=task.prompt,
            provider="Codex",
            plan_text=task.plan_text,
            commands=list(task.commands),
            turn=TurnResult(text=task.plan_text or "", session_id=task.codex_session_id),
            patch_text=patch_text,
            patch_files=patch_files,
            patch_error=patch_error,
        )
        self._pending_plan = plan
        return plan

    def approve_and_continue(self, task: QueueTask, plan: PlanResult) -> QueueStepResult:
        if task.state != "awaiting_approve":
            return self._fail(task, f"cannot approve in state={task.state}")
        if plan.patch_error:
            return self._fail(task, f"blocked patch: {plan.patch_error}")
        if not plan.can_approve:
            return self._fail(task, "nothing to apply")

        if self._stop_requested():
            task.state = "stopped"
            task.error = "Stopped before apply"
            self.store.update_task(task)
            self.store.set_active(None)
            return QueueStepResult(task=task, ok=False, error=task.error, finished=True)

        task.state = "applying"
        self.store.append_action(task.id, "applying approved patch/commands")
        self.store.update_task(task)
        self._emit("stage", "applying", task.title, provider="Queue")

        apply = apply_approved_plan(
            plan,
            max_steps=5,
            test_cmd=task.test_cmd,
            should_stop=self.should_stop,
            on_status=self.on_status,
        )
        if apply.stopped:
            task.state = "stopped"
            task.error = "Stopped during apply"
            self.store.update_task(task)
            self.store.set_active(None)
            self.store.set_paused(True)
            return QueueStepResult(task=task, ok=False, error=task.error, finished=True)
        if apply.error:
            return self._fail(task, apply.error)

        report = build_task_report(
            plan=plan,
            approved=True,
            apply=apply,
            test_cmd=task.test_cmd,
            should_stop=self.should_stop,
        )

        # Cursor executor (read-only summary)
        task.state = "executing"
        self.store.append_action(task.id, "Cursor executor summary…")
        self.store.update_task(task)
        self._emit("stage", "Cursor executing/review notes", task.title, provider="Cursor")

        exec_prompt = EXECUTOR_PROMPT.format(
            worktree=task.worktree,
            task=task.prompt,
            plan=(task.plan_text or "")[:3000],
        )
        cursor_turn = self._safe_send(
            self.cursor,
            exec_prompt,
            session_id=task.cursor_session_id,
            mode="ask",
            force=False,
            workspace=Path(task.worktree) if task.worktree else None,
        )
        if cursor_turn.session_id:
            task.cursor_session_id = cursor_turn.session_id
        cursor_notes = (cursor_turn.text or "").strip() or "(no Cursor notes)"
        coutcome = getattr(cursor_turn, "outcome", "ok") or "ok"
        if cursor_turn.stopped or self._stop_requested():
            task.state = "stopped"
            task.error = "Stopped during Cursor step"
            self.store.update_task(task)
            self.store.set_active(None)
            return QueueStepResult(task=task, ok=False, error=task.error, finished=True)
        if coutcome in ("stalled", "disconnect", "uncertain") or (
            cursor_turn.error and not cursor_turn.text
        ):
            return self._fail(
                task,
                cursor_turn.error or f"Cursor outcome={coutcome}",
                outcome_hint=coutcome,
            )

        # Codex review
        task.state = "reviewing"
        self.store.append_action(task.id, "Codex reviewing…")
        self.store.update_task(task)
        self._emit("stage", "Codex review", task.title, provider="Codex")

        review_prompt = REVIEW_PROMPT.format(
            worktree=task.worktree,
            task=task.prompt,
            executor_notes=cursor_notes[:4000],
            diff=(report.diff or "")[:6000],
        )
        review = self._safe_send(
            self.codex,
            review_prompt,
            session_id=task.codex_session_id,
            mode="plan",
            force=False,
            workspace=Path(task.worktree) if task.worktree else None,
        )
        if review.session_id:
            task.codex_session_id = review.session_id
        review_text = (review.text or "").strip()
        routcome = getattr(review, "outcome", "ok") or "ok"
        if review.stopped or self._stop_requested():
            task.state = "stopped"
            task.error = "Stopped during review"
            self.store.update_task(task)
            self.store.set_active(None)
            return QueueStepResult(task=task, ok=False, error=task.error, finished=True)
        if routcome in ("stalled", "disconnect", "uncertain") or (
            review.error and not review.text
        ):
            return self._fail(
                task,
                review.error or f"review outcome={routcome}",
                outcome_hint=routcome,
            )

        final = "\n".join(
            [
                "# Queue task report",
                f"id: {task.id}",
                f"title: {task.title}",
                f"project: {task.project}",
                f"worktree: {task.worktree}",
                f"branch: {task.branch}",
                "",
                "## Apply",
                report.text,
                "",
                "## Cursor notes",
                cursor_notes,
                "",
                "## Codex review",
                review_text or "(empty)",
            ]
        )
        task.report = final
        first = (review_text.splitlines() or [""])[0].upper()
        if "FAIL" in first and "PASS" not in first:
            return self._fail(task, "Codex review: FAIL", outcome_hint="review FAIL")

        task.state = "done"
        task.error = None
        self.store.append_action(task.id, "done")
        self.store.update_task(task)
        self.store.set_active(None)
        self._pending_plan = None
        self._emit("result", "task done", task.title, provider="Queue")
        return QueueStepResult(task=task, ok=True, finished=True, advance_next=True)

    def deny(self, task: QueueTask) -> QueueStepResult:
        task.state = "stopped"
        task.error = "Denied by user"
        self.store.append_action(task.id, "denied")
        self.store.update_task(task)
        self.store.set_active(None)
        self._pending_plan = None
        return QueueStepResult(task=task, ok=False, error=task.error, finished=True, advance_next=False)

    def _safe_send(
        self,
        provider: ChatProvider,
        prompt: str,
        *,
        session_id: str | None,
        mode: str,
        force: bool,
        workspace: Path | None = None,
    ) -> TurnResult:
        kwargs = dict(
            session_id=session_id,
            on_delta=self.on_delta,
            on_status=self.on_status,
            on_event=self.on_event,
            should_stop=self.should_stop,
        )
        try:
            return provider.send(  # type: ignore[call-arg]
                prompt,
                workspace=workspace,
                mode=mode,
                force=force,
                **kwargs,
            )
        except TypeError:
            try:
                return provider.send(prompt, **kwargs)  # type: ignore[call-arg]
            except TypeError:
                return provider.send(prompt, session_id=session_id)
