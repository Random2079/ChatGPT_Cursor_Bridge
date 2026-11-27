"""Project loop core: Chrome GPT coordinates; Cursor Auto edits; host runs checks.

Public GUI-facing contract (stage1; UI wires this in stage2):

- :func:`cli_dispatcher.project_context.prepare_project` → immutable-ish
  :class:`~cli_dispatcher.project_context.ProjectPreview` (no send / no mutate).
- :class:`ProjectLoopStore` — ``project_tasks.json`` (not legacy queue/sessions).
- :class:`ProjectLoopRunner` ``.run(preview, approved=True)`` → record;
  synchronous worker-friendly; ``.stop()`` → ``stopped`` (not done).

One active loop + lease; max 6 executor / 3600s from approval; no auto-resend
after uncertain/restart; never execute shell from GPT/Cursor text.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from cli_dispatcher.check_baseline import (
    FailureSet,
    build_failure_set,
    classify_failures,
    format_failure_report,
)
from cli_dispatcher.project_context import (
    ProjectPreview,
    check_scope_after_execute,
    prepare_project,
    scoped_diff_excerpt,
    verify_preview_unchanged,
)
from cli_dispatcher.task_plan import host_actual_change_verdict
from cli_dispatcher.project_loop_store import ProjectLoopRecord, ProjectLoopStore
from cli_dispatcher.project_protocol import (
    build_first_coordinator_prompt,
    build_round_report_prompt,
    filter_secrets_for_send,
    parse_coordinator_response,
    validate_complete_gate,
)
from cli_dispatcher.providers.base import OnDelta, OnEvent, OnStatus, TurnResult
from cli_dispatcher.safe_task import is_command_denied

MAX_EXECUTOR_ROUNDS = 6
MAX_TASK_RELATED_FIX_ATTEMPTS = 3
MAX_WALL_CLOCK_S = 3600
MAX_PROVIDER_S = 600

OnPhase = Callable[[str, dict[str, Any]], None]

_UNCERTAIN_OUTCOMES = frozenset(
    {"uncertain", "disconnect", "stalled", "error", "denied", "timeout"}
)

_GIT_STATUS_ONLY = re.compile(
    r"^git\s+status(?:\s+(?:--short|-s|--porcelain))?\s*$",
    re.IGNORECASE,
)


class _ChromeLike(Protocol):
    reply_timeout: float

    def send(self, prompt: str, *, session_id: str | None, **kwargs: Any) -> TurnResult: ...

    def stop(self) -> None: ...


class _CursorLike(Protocol):
    def execute(self, prompt: str, **kwargs: Any) -> TurnResult: ...

    def send(self, prompt: str, *, session_id: str | None, **kwargs: Any) -> TurnResult: ...

    def stop(self) -> None: ...


@dataclass
class HostCheckResult:
    command: str
    exit_code: int
    stdout: str
    stderr: str
    skipped: bool = False
    skip_reason: str | None = None
    stopped: bool = False

    @property
    def passed(self) -> bool:
        return (not self.skipped) and (not self.stopped) and self.exit_code == 0


def validate_approved_test_cmd(cmd: str) -> str | None:
    """Reject blank / denylist / git-status-only acceptance commands."""
    s = (cmd or "").strip()
    if not s:
        return "blank test_cmd"
    denied = is_command_denied(s)
    if denied:
        return denied
    if _GIT_STATUS_ONLY.match(s):
        return "git status alone is not acceptance"
    return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


class ProjectLoopRunner:
    """Synchronous project_loop worker. One instance should run one loop at a time."""

    def __init__(
        self,
        store: ProjectLoopStore,
        chrome: _ChromeLike,
        cursor: _CursorLike,
        *,
        session_store: Any | None = None,
        should_stop: Callable[[], bool] | None = None,
        on_phase: OnPhase | None = None,
        on_delta: OnDelta | None = None,
        on_status: OnStatus | None = None,
        on_event: OnEvent | None = None,
        max_executor: int = MAX_EXECUTOR_ROUNDS,
        wall_seconds: int = MAX_WALL_CLOCK_S,
        provider_timeout_s: float = MAX_PROVIDER_S,
        execution_gate=None,
    ) -> None:
        self.store = store
        self.chrome = chrome
        self.cursor = cursor
        self.session_store = session_store
        self._external_should_stop = should_stop
        self.on_phase = on_phase
        self.on_delta = on_delta
        self.on_status = on_status
        self.on_event = on_event
        self.execution_gate = execution_gate
        self.max_executor = max(1, min(int(max_executor), MAX_EXECUTOR_ROUNDS))
        self.wall_seconds = max(1, min(int(wall_seconds), MAX_WALL_CLOCK_S))
        self.provider_timeout_s = min(float(provider_timeout_s), float(MAX_PROVIDER_S))
        self._stop = threading.Event()
        self._run_lock = threading.Lock()
        self._active_task_id: str | None = None
        self._wall_deadline_mono: float | None = None
        self._test_proc: subprocess.Popen[str] | None = None

    def stop(self) -> None:
        """Stop only this loop's providers/tests → state ``stopped`` (not done)."""
        self._stop.set()
        try:
            self.cursor.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.chrome.stop()
        except Exception:  # noqa: BLE001
            pass
        proc = self._test_proc
        if proc is not None:
            _kill_process_tree(proc)

    def _stopped(self) -> bool:
        if self._stop.is_set():
            return True
        if self._external_should_stop and self._external_should_stop():
            return True
        return False

    def _make_op_should_stop(self, op_deadline_mono: float) -> Callable[[], bool]:
        def check() -> bool:
            if self._stopped():
                return True
            if time.monotonic() >= op_deadline_mono:
                return True
            if self._wall_deadline_mono is not None and time.monotonic() >= self._wall_deadline_mono:
                return True
            return False

        return check

    def _residual_s(self) -> float:
        if self._wall_deadline_mono is None:
            return float(self.wall_seconds)
        return max(0.0, self._wall_deadline_mono - time.monotonic())

    def _op_budget_s(self) -> float:
        return max(0.0, min(self.provider_timeout_s, self._residual_s()))

    def _emit(self, phase: str, **kwargs: Any) -> None:
        if self.on_phase:
            self.on_phase(phase, kwargs)
        if self.on_status:
            self.on_status(f"{phase}" + (f" · {kwargs}" if kwargs else ""))

    def run(self, preview: ProjectPreview, *, approved: bool = False) -> ProjectLoopRecord:
        """Run one approved loop synchronously. Second concurrent call is rejected."""
        if not self._run_lock.acquire(blocking=False):
            return ProjectLoopRecord(
                id="lease-denied",
                state="needs_user",
                phase="lease",
                error="another project_loop is already running",
                reason="concurrency lease",
            )
        try:
            return self._run_inner(preview, approved=approved)
        finally:
            if self._active_task_id:
                self.store.release_lease(self._active_task_id)
            self._active_task_id = None
            # Reset after the run finishes so a reused runner can start again.
            # Must NOT clear at entry: Stop in the confirm→run gap would be lost.
            self._stop.clear()
            self._run_lock.release()

    def _run_inner(self, preview: ProjectPreview, *, approved: bool) -> ProjectLoopRecord:
        # Honor Stop signaled before entry (runner.stop() in confirm/worker gap).
        if self._stopped():
            return ProjectLoopRecord(
                id=str(uuid.uuid4()),
                state="stopped",
                phase="consent",
                error="",
                reason="stopped before run entry",
                project=preview.project,
                goal=preview.goal,
            )
        if not approved:
            return ProjectLoopRecord(
                id=str(uuid.uuid4()),
                state="needs_user",
                phase="consent",
                error="not approved",
                project=preview.project,
                goal=preview.goal,
            )

        cmd_err = validate_approved_test_cmd(preview.test_cmd)
        if cmd_err:
            return ProjectLoopRecord(
                id=str(uuid.uuid4()),
                state="needs_user",
                phase="consent",
                error=f"test_cmd rejected: {cmd_err}",
                project=preview.project,
                goal=preview.goal,
                test_cmd=preview.test_cmd,
            )

        if preview.error or preview.secrets_detected or not preview.payload:
            return ProjectLoopRecord(
                id=str(uuid.uuid4()),
                state="needs_user",
                phase="consent",
                error=preview.error or "secrets_detected or empty payload",
                project=preview.project,
                goal=preview.goal,
                secrets_detected=preview.secrets_detected,
            )

        drift = verify_preview_unchanged(preview)
        if drift:
            return ProjectLoopRecord(
                id=str(uuid.uuid4()),
                state="needs_user",
                phase="consent",
                error=drift,
                project=preview.project,
                goal=preview.goal,
                content_hash=preview.content_hash,
            )

        # Blocked / uncertain chrome pin prevents loop start (do not clear ops).
        if self.session_store is not None:
            try:
                ops = getattr(self.session_store, "_data", {}).get("chrome_operations") or {}
                op = ops.get(preview.chrome_session_id) or {}
                if op.get("state") in ("pending", "uncertain"):
                    return ProjectLoopRecord(
                        id=str(uuid.uuid4()),
                        state="needs_user",
                        phase="consent",
                        error="chrome pin blocked/uncertain — resolve before project_loop",
                        chrome_session_id=preview.chrome_session_id,
                    )
            except Exception:  # noqa: BLE001
                pass

        deadline_iso = datetime.now(timezone.utc).isoformat()
        artifact = {
            "payload": preview.payload,
            "manifest": preview.manifest,
            "baseline": preview.baseline,
            "scope": preview.scope,
            "content_hash": preview.content_hash,
            "omissions": [{"path": o.path, "reason": o.reason} for o in preview.omissions],
            "goal": preview.goal,
            "test_cmd": preview.test_cmd,
            "allowed_paths": list(preview.allowed_paths),
            "chrome_session_id": preview.chrome_session_id,
            "project": preview.project,
        }
        rec = self.store.create(
            project=preview.project,
            goal=preview.goal,
            chrome_session_id=preview.chrome_session_id,
            test_cmd=preview.test_cmd,
            allowed_paths=list(preview.allowed_paths),
            content_hash=preview.content_hash,
            deadline=deadline_iso,
            wall_seconds=self.wall_seconds,
            max_executor=self.max_executor,
            omission_count=len(preview.omissions),
            secrets_detected=False,
            artifact=artifact,
        )
        if not self.store.acquire_lease(rec.id, holder=f"runner-{os.getpid()}"):
            rec.state = "needs_user"
            rec.error = "could not acquire project_loop lease (another active)"
            return self.store.update(rec)

        self._active_task_id = rec.id
        self._wall_deadline_mono = time.monotonic() + float(self.wall_seconds)
        rec.state = "running"
        rec.phase = "coordinator"
        rec.deadline = (
            datetime.fromtimestamp(time.time() + self.wall_seconds, tz=timezone.utc).isoformat()
        )
        self.store.update(rec)

        root = Path(preview.project)
        payload = preview.payload
        first = True
        last_exec_report = ""
        last_test_report = ""
        last_diff = ""
        last_omissions: list[str] = []
        cursor_session: str | None = None
        baseline_failures = FailureSet()
        last_classification_summary = ""

        # Capture pre-change host-check baseline so shared red tests do not block complete.
        # Use a raw check (no pending history) so stage rows stay evidence-based.
        self._emit("host_tests_baseline", cmd=preview.test_cmd)
        baseline_check = self._run_host_check_raw(preview.test_cmd, root)
        if baseline_check.stopped or self._stopped():
            return self._finish(rec, state="stopped", reason="stopped during baseline host test")
        if baseline_check.skipped:
            return self._finish(
                rec,
                state="needs_user",
                reason=f"baseline host check skipped: {baseline_check.skip_reason}",
            )
        baseline_failures = build_failure_set(
            baseline_check.stdout, baseline_check.stderr, baseline_check.exit_code
        )
        self.store.merge_artifact(
            rec.id,
            {
                "check_baseline": {
                    "keys": sorted(baseline_failures.keys),
                    "exit_code": baseline_failures.exit_code,
                    "fingerprint": baseline_failures.fingerprint,
                }
            },
        )
        self.store.add_report(
            rec.id,
            "BaselineChecks",
            self._filter_report(
                f"exit={baseline_check.exit_code}\n"
                f"failures={sorted(baseline_failures.keys)}\n"
                f"stdout:\n{baseline_check.stdout[:3000]}\nstderr:\n{baseline_check.stderr[:1500]}"
            ),
        )

        while True:
            if self._stopped():
                return self._finish(rec, state="stopped", reason="stopped by user")
            if self._residual_s() <= 1.0:
                return self._finish(rec, state="needs_user", reason="wall-clock deadline")
            if rec.executor_count >= self.max_executor and not first:
                # Still allow final coordinator review after last executor, but not more executes.
                pass

            budget = self._op_budget_s()
            if budget < 5.0:
                return self._finish(rec, state="needs_user", reason="insufficient residual budget for next step")

            if first:
                baseline_note = (
                    f"\n## Pre-change host-check baseline\n"
                    f"exit={baseline_failures.exit_code}; "
                    f"failures={sorted(baseline_failures.keys) or ['(none)']}\n"
                    "Complete is allowed when no NEW failures appear vs this baseline.\n"
                )
                prompt = build_first_coordinator_prompt(
                    goal=preview.goal,
                    payload=payload + baseline_note,
                    test_cmd=preview.test_cmd,
                )
                first = False
            else:
                left = max(0, MAX_TASK_RELATED_FIX_ATTEMPTS - int(rec.task_related_fix_attempts or 0))
                prompt = build_round_report_prompt(
                    goal=preview.goal,
                    round_no=rec.round,
                    executor_report=last_exec_report,
                    test_report=last_test_report,
                    diff_excerpt=last_diff,
                    omissions=last_omissions,
                    last_checks_passed=rec.last_checks_passed,
                    task_related_passed=rec.last_task_related_passed,
                    fix_attempts_left=left,
                )

            safe_prompt, sec_err = filter_secrets_for_send(prompt)
            if self.execution_gate:
                safe_prompt += ('\n## Host plan boundary\n'
                    'The owner already granted ONE permission for this goal, this chat, this disposable '
                    'work copy, and its allowed paths. Before every execute/revise include a plan object '
                    'in the SAME JSON: {"summary":"short plain-language plan","steps":["step"],'
                    '"files":["relative/file"],"change_size":"small|large","requires_approval":false}. '
                    'Write the human summary, reason, purpose (why), expected_result and risks in Russian. '
                    'The host checks boundaries itself. requires_approval=false and change_size=small do not '
                    'grant permission. You cannot approve, arm, or widen this grant. The host may continue '
                    'only when it has checked the file list, the disposable copy, and its own size limits, '
                    'then measured the real diff after you run. A large, dangerous, unknown, or out-of-scope '
                    'change stops for the owner. Do not request new host commands; approved test_cmd is fixed. '
                    'Do not retry an uncertain send. The instruction is proposed work, not work already done.\n')
            if sec_err:
                return self._finish(rec, state="needs_user", reason=sec_err)

            decision, rec = self._coordinator_turn(rec, safe_prompt, budget)
            if rec.state in ("needs_user", "stopped", "failed"):
                return rec
            assert decision is not None

            if decision.action == "need_user":
                return self._finish(
                    rec,
                    state="needs_user",
                    reason=decision.reason or decision.error or "coordinator need_user",
                )

            if decision.action == "complete":
                drift = check_scope_after_execute(root, baseline=preview.baseline, allowed_paths=rec.allowed_paths)
                if drift:
                    return self._finish(rec, state='needs_user', reason=drift)
                measured = host_actual_change_verdict(root, allowed_paths=rec.allowed_paths, baseline=preview.baseline)
                if measured:
                    return self._finish(rec, state='needs_user', reason=measured)
                gate = validate_complete_gate(
                    executor_rounds=rec.executor_count,
                    last_checks_passed=bool(rec.last_checks_passed),
                    last_checks_skipped=bool(rec.last_checks_skipped),
                    scope_valid=bool(rec.scope_valid),
                    task_related_passed=rec.last_task_related_passed,
                )
                if gate:
                    return self._finish(rec, state="needs_user", reason=gate)
                return self._finish(rec, state="complete", reason=decision.reason or "complete")

            if decision.action in ("execute", "revise"):
                if rec.executor_count >= self.max_executor:
                    return self._finish(
                        rec,
                        state="needs_user",
                        reason=f"max executor rounds ({self.max_executor})",
                    )
                # Cap task-related fix attempts (after at least one execute that left new failures).
                if (
                    rec.executor_count >= 1
                    and rec.last_task_related_passed is False
                    and int(rec.task_related_fix_attempts or 0) >= MAX_TASK_RELATED_FIX_ATTEMPTS
                ):
                    return self._finish(
                        rec,
                        state="needs_user",
                        reason=(
                            f"task-related fix attempts exhausted ({MAX_TASK_RELATED_FIX_ATTEMPTS}); "
                            f"{last_classification_summary or 'new host failures remain'}"
                        ),
                    )
                budget = self._op_budget_s()
                if budget < 5.0:
                    return self._finish(rec, state="needs_user", reason="insufficient budget for executor")

                if self.execution_gate:
                    try:
                        allowed = self.execution_gate(rec, decision)
                    except Exception as exc:
                        return self._finish(rec, state='needs_user', reason=str(exc))
                    if not allowed:
                        return self._finish(rec, state='stopped' if self._stopped() else 'needs_user',
                                            reason='Plan not approved or task stopped')
                    if self._stopped():
                        return self._finish(rec, state='stopped', reason='stopped before executor')
                    rec = self.store.get(rec.id) or rec
                budget = self._op_budget_s()
                if budget < 5.0:
                    return self._finish(rec, state="needs_user", reason="insufficient budget after plan approval")
                exec_turn, rec = self._executor_turn(rec, decision.instruction, budget, cursor_session)
                if rec.state in ("needs_user", "stopped", "failed"):
                    return rec
                assert exec_turn is not None
                if exec_turn.session_id:
                    cursor_session = exec_turn.session_id
                    rec.cursor_session_id = cursor_session
                self.store.update(rec)
                last_exec_report = self._filter_report(exec_turn.text or "")
                self.store.add_report(rec.id, 'Cursor', last_exec_report)
                # shellRejected / permission → do not burn retries; proceed to host checks
                shell_rejected = bool(
                    re.search(r"shell\s*rejected|permission\s*denied|auto-review", last_exec_report, re.I)
                ) or (exec_turn.outcome == "error" and "denied" in (exec_turn.error or "").lower())

                scope_err = check_scope_after_execute(
                    root,
                    baseline=preview.baseline,
                    allowed_paths=rec.allowed_paths,
                )
                if scope_err:
                    rec.scope_valid = False
                    return self._finish(rec, state="needs_user", reason=scope_err)
                measured = host_actual_change_verdict(root, allowed_paths=rec.allowed_paths, baseline=preview.baseline)
                if measured:
                    rec.scope_valid = False
                    return self._finish(rec, state="needs_user", reason=measured)
                rec.scope_valid = True

                check = self._run_host_check(rec, preview.test_cmd, root)
                rec = self.store.get(rec.id) or rec
                if check.stopped or self._stopped():
                    return self._finish(rec, state="stopped", reason="stopped during host test")
                rec.last_checks_skipped = bool(check.skipped)
                rec.last_checks_passed = bool(check.passed)
                if check.skipped:
                    return self._finish(
                        rec,
                        state="needs_user",
                        reason=f"host check skipped: {check.skip_reason}",
                    )

                current_failures = build_failure_set(check.stdout, check.stderr, check.exit_code)
                classification = classify_failures(baseline_failures, current_failures)
                last_classification_summary = classification.summary
                rec.last_task_related_passed = bool(classification.task_related_passed)
                # First execute is implementation; later failing rounds count as fix attempts.
                if not classification.task_related_passed and int(rec.executor_count or 0) > 1:
                    rec.task_related_fix_attempts = int(rec.task_related_fix_attempts or 0) + 1
                self.store.merge_artifact(
                    rec.id,
                    {
                        "last_check_classification": {
                            "summary": classification.summary,
                            "new": sorted(classification.new),
                            "baseline_still": sorted(classification.still_baseline),
                            "resolved": sorted(classification.resolved),
                            "task_related_passed": classification.task_related_passed,
                            "fix_attempts": rec.task_related_fix_attempts,
                        }
                    },
                )
                last_test_report = (
                    f"cmd={check.command}\nexit={check.exit_code}\n"
                    f"skipped={check.skipped} {check.skip_reason or ''}\n"
                    f"{format_failure_report(classification)}\n"
                    f"stdout:\n{check.stdout[:4000]}\nstderr:\n{check.stderr[:2000]}"
                    f"\n[omitted stdout chars={max(0,len(check.stdout)-4000)}, stderr chars={max(0,len(check.stderr)-2000)}]"
                )
                self.store.add_report(rec.id, 'Checks', self._filter_report(last_test_report))

                diff, om = scoped_diff_excerpt(root, allowed_paths=rec.allowed_paths, baseline=preview.baseline)
                last_diff = diff
                self.store.add_report(rec.id, 'Changes', self._filter_report(diff))
                last_omissions = list(om)
                if shell_rejected:
                    last_omissions.append("cursor reported shellRejected/permission — no long retry")
                rec.round += 1
                self.store.update(rec)
                # Loop continues → GPT review
                continue

            return self._finish(rec, state="needs_user", reason=f"unhandled action {decision.action}")

    def _finish(
        self,
        rec: ProjectLoopRecord,
        *,
        state: str,
        reason: str,
    ) -> ProjectLoopRecord:
        rec.state = state
        rec.phase = state
        rec.reason = reason
        if state != "complete":
            rec.error = reason
        else:
            rec.error = None
        # Ready to promote only when the loop completed successfully in a working copy.
        rec.ready_to_promote = state == "complete" and bool(rec.last_task_related_passed)
        artifact = self.store.read_artifact(rec.id) or {}
        classification = artifact.get("last_check_classification") or {}
        baseline = artifact.get("check_baseline") or {}
        final_report = {
            "done": reason if state == "complete" else (rec.reason or reason),
            "checked": {
                "exit_ok": rec.last_checks_passed,
                "task_related_passed": rec.last_task_related_passed,
                "skipped": rec.last_checks_skipped,
                "baseline_failures": baseline.get("keys") or [],
                "new_failures": classification.get("new") or [],
                "baseline_still_failing": classification.get("baseline_still") or [],
            },
            "failed": reason if state != "complete" else "",
            "result_path": rec.project,
            "ready_to_promote": rec.ready_to_promote,
            "state": state,
            "executor_count": rec.executor_count,
            "task_related_fix_attempts": rec.task_related_fix_attempts,
        }
        self.store.merge_artifact(rec.id, {"final_report": final_report})
        self.store.add_report(
            rec.id,
            "Final",
            self._filter_report(
                "\n".join(
                    [
                        f"state={state}",
                        f"done={final_report['done']}",
                        f"checked={final_report['checked']}",
                        f"failed={final_report['failed'] or '(none)'}",
                        f"where={final_report['result_path']}",
                        f"ready_to_promote={final_report['ready_to_promote']}",
                    ]
                )
            ),
        )
        rec.history.append({"ts": _utc_now(), "event": "finish", "state": state, "reason": reason})
        self._emit(state, reason=reason, task_id=rec.id)
        return self.store.update(rec)

    def _filter_report(self, text: str) -> str:
        safe, err = filter_secrets_for_send(text)
        if err:
            return f"[executor report omitted: {err}]"
        if len(safe) > 12_000:
            return safe[:12_000] + "\n[omitted: report char limit]\n"
        return safe

    def _bounded_provider_call(self, provider, call, budget, *args, **kwargs):
        """Do not trust a provider to enforce should_stop or its own timeout."""
        complete = threading.Event()
        result = []
        def invoke():
            try:
                if self._stopped():
                    result.append(TurnResult(text='', stopped=True, outcome='stopped'))
                else:
                    result.append(call(*args, **kwargs))
            except Exception as exc:
                result.append(TurnResult(text='', error=str(exc), outcome='error'))
            finally:
                complete.set()
        threading.Thread(target=invoke, daemon=True).start()
        end = time.monotonic() + max(0, budget)
        while not complete.wait(0.05):
            stopped = self._stopped()
            if stopped or time.monotonic() >= end:
                try:
                    provider.stop()
                except Exception:
                    pass
                return TurnResult(text='', error='provider stopped' if stopped else 'provider deadline; no retry',
                                  stopped=stopped, outcome='stopped' if stopped else 'uncertain')
        if time.monotonic() > end or self._residual_s() <= 0:
            return TurnResult(text='', error='provider deadline; no retry', outcome='uncertain')
        return result[0]

    def _coordinator_turn(
        self,
        rec: ProjectLoopRecord,
        prompt: str,
        budget: float,
    ) -> tuple[Any, ProjectLoopRecord]:
        op_id = str(uuid.uuid4())
        self._emit("coordinator", operation_id=op_id, task_id=rec.id)
        rec = self.store.set_pending(
            rec.id,
            phase="coordinator",
            operation_id=op_id,
            kind="chrome_send",
            detail={"chars": len(prompt)},
        ) or rec

        # SessionStore chrome_begin before side-effect (do not clear operations).
        digest = None
        if self.session_store is not None and hasattr(self.session_store, "chrome_begin"):
            try:
                digest = self.session_store.chrome_begin(rec.chrome_session_id, prompt)
            except RuntimeError as exc:
                rec = self.store.finish_pending(
                    rec.id, operation_id=op_id, outcome="needs_user", error=str(exc)
                ) or rec
                return None, self._finish(rec, state="needs_user", reason=str(exc))

        op_deadline = time.monotonic() + budget
        prev_timeout = getattr(self.chrome, "reply_timeout", budget)
        try:
            self.chrome.reply_timeout = budget
        except Exception:  # noqa: BLE001
            pass

        try:
            turn = self._bounded_provider_call(self.chrome, self.chrome.send, budget,
                prompt,
                session_id=rec.chrome_session_id,
                on_delta=self.on_delta,
                on_status=self.on_status,
                on_event=self.on_event,
                should_stop=self._make_op_should_stop(op_deadline),
            )
        except Exception as exc:  # noqa: BLE001
            turn = TurnResult(text="", error=str(exc), outcome="error", session_id=rec.chrome_session_id)
        finally:
            try:
                self.chrome.reply_timeout = prev_timeout
            except Exception:  # noqa: BLE001
                pass

        chrome_ref = {
            "operation_id": op_id,
            "digest": digest,
            "outcome": turn.outcome,
            "error": turn.error,
            "ts": _utc_now(),
        }
        confirmed = turn.outcome == "ok" and not turn.error and bool((turn.text or "").strip())
        if self.session_store is not None and hasattr(self.session_store, "chrome_finish"):
            try:
                self.session_store.chrome_finish(
                    rec.chrome_session_id,
                    confirmed=confirmed,
                    detail=turn.error or turn.outcome or "",
                )
            except Exception:  # noqa: BLE001
                pass

        if self._stopped() or turn.stopped or turn.outcome == "stopped":
            rec = self.store.finish_pending(
                rec.id, operation_id=op_id, outcome="stopped", chrome_ref=chrome_ref
            ) or rec
            return None, self._finish(rec, state="stopped", reason="stopped during chrome turn")

        if turn.outcome in _UNCERTAIN_OUTCOMES or not confirmed:
            rec = self.store.finish_pending(
                rec.id,
                operation_id=op_id,
                outcome="needs_user",
                error=turn.error or turn.outcome,
                chrome_ref=chrome_ref,
            ) or rec
            return None, self._finish(
                rec,
                state="needs_user",
                reason=f"chrome {turn.outcome}: {turn.error or 'no retry'}",
            )

        decision = parse_coordinator_response(turn.text or "")
        rec = self.store.finish_pending(
            rec.id,
            operation_id=op_id,
            outcome="ok" if decision.ok else "needs_user",
            error=decision.error,
            chrome_ref=chrome_ref,
        ) or rec
        if not decision.ok:
            return None, self._finish(
                rec,
                state="needs_user",
                reason=decision.error or "invalid coordinator JSON",
            )
        rec.history.append(
            {
                "ts": _utc_now(),
                "event": "decision",
                "action": decision.action,
                "reason": decision.reason,
            }
        )
        self.store.update(rec)
        return decision, rec

    def _executor_turn(
        self,
        rec: ProjectLoopRecord,
        instruction: str,
        budget: float,
        cursor_session: str | None,
    ) -> tuple[TurnResult | None, ProjectLoopRecord]:
        op_id = str(uuid.uuid4())
        rec.executor_count += 1
        self.store.update(rec)
        self._emit("executor", operation_id=op_id, round=rec.executor_count)
        rec = self.store.set_pending(
            rec.id,
            phase="executor",
            operation_id=op_id,
            kind="cursor_execute",
            detail={"instruction_chars": len(instruction)},
        ) or rec

        op_deadline = time.monotonic() + budget
        prompt = (
            "You are the project_loop executor (Cursor Auto, edit mode).\n"
            "Apply the instruction below by editing files in the workspace.\n"
            "Do NOT push/merge. Do NOT run destructive git. Host will run the approved test_cmd.\n"
            "Report what changed (paths + short summary). If shell is rejected, stop retrying and report.\n\n"
            f"Protected existing WIP (never edit): {list((self.store.read_artifact(rec.id) or {}).get('baseline', {}).get('dirty', []))}\n"
            f"Allowed scope: {rec.allowed_paths}\n"
            f"## Instruction\n{instruction}\n"
        )
        safe_prompt, sec_err = filter_secrets_for_send(prompt)
        if sec_err:
            rec = self.store.finish_pending(rec.id, operation_id=op_id, outcome="needs_user", error=sec_err) or rec
            return None, self._finish(rec, state="needs_user", reason=sec_err)

        try:
            configured_model = getattr(self.cursor, 'configured_model', None)
            model = configured_model() if callable(configured_model) else None
            model = model if isinstance(model, str) and model.strip() else 'auto'
            if hasattr(self.cursor, "execute"):
                turn = self._bounded_provider_call(self.cursor, self.cursor.execute, budget,
                    safe_prompt,
                    session_id=cursor_session,
                    on_delta=self.on_delta,
                    on_status=self.on_status,
                    on_event=self.on_event,
                    should_stop=self._make_op_should_stop(op_deadline),
                    workspace=Path(rec.project),
                    idle_timeout=budget,
                    model=model,
                )
            else:
                turn = self._bounded_provider_call(self.cursor, self.cursor.send, budget,
                    safe_prompt,
                    session_id=cursor_session,
                    mode="execute",
                    force=False,
                    on_delta=self.on_delta,
                    on_status=self.on_status,
                    on_event=self.on_event,
                    should_stop=self._make_op_should_stop(op_deadline),
                    workspace=Path(rec.project),
                    model=model,
                )
        except Exception as exc:  # noqa: BLE001
            turn = TurnResult(text="", error=str(exc), outcome="error")

        if self._stopped() or turn.stopped or turn.outcome == "stopped":
            rec = self.store.finish_pending(rec.id, operation_id=op_id, outcome="stopped", error=turn.error) or rec
            return None, self._finish(rec, state="stopped", reason="stopped during executor")

        if turn.outcome != 'ok' or turn.error:
            rec = self.store.finish_pending(rec.id, operation_id=op_id, outcome='needs_user', error=turn.error or turn.outcome) or rec
            return None, self._finish(rec, state='needs_user', reason=f'cursor {turn.outcome}: {turn.error or "no retry"}')

        rec = self.store.finish_pending(
            rec.id,
            operation_id=op_id,
            outcome="ok" if turn.outcome in ("ok", "error") else turn.outcome,
            error=turn.error,
        ) or rec
        self.store.update(rec)
        return turn, rec

    def _run_host_check(self, rec: ProjectLoopRecord, cmd: str, root: Path) -> HostCheckResult:
        op_id = str(uuid.uuid4())
        self._emit("host_tests", operation_id=op_id, cmd=cmd)
        rec2 = self.store.set_pending(
            rec.id,
            phase="host_tests",
            operation_id=op_id,
            kind="host_test",
            detail={"cmd": cmd},
        )
        if rec2:
            rec = rec2

        reason = validate_approved_test_cmd(cmd)
        if reason:
            result = HostCheckResult(
                command=cmd,
                exit_code=1,
                stdout="",
                stderr="",
                skipped=True,
                skip_reason=reason,
            )
            rec = self.store.finish_pending(rec.id, operation_id=op_id, outcome="skipped", error=reason) or rec
            return result

        budget = self._op_budget_s()
        timeout = max(1.0, min(budget, self.provider_timeout_s))
        stop_check = self._make_op_should_stop(time.monotonic() + timeout)

        if stop_check():
            self.store.finish_pending(rec.id, operation_id=op_id, outcome='stopped')
            return HostCheckResult(command=cmd, exit_code=1, stdout='', stderr='', stopped=True)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(root),
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            result = HostCheckResult(
                command=cmd,
                exit_code=1,
                stdout="",
                stderr=str(exc),
                skipped=True,
                skip_reason=str(exc),
            )
            rec = self.store.finish_pending(rec.id, operation_id=op_id, outcome="error", error=str(exc)) or rec
            return result

        self._test_proc = proc
        stdout = ""
        stderr = ""
        stopped = False
        try:
            while True:
                if stop_check():
                    stopped = True
                    _kill_process_tree(proc)
                    stdout, stderr = proc.communicate(timeout=2)
                    break
                try:
                    stdout, stderr = proc.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
            code = proc.returncode if proc.returncode is not None else 1
        finally:
            self._test_proc = None

        if stopped:
            result = HostCheckResult(
                command=cmd,
                exit_code=code if proc.returncode is not None else 1,
                stdout=stdout,
                stderr=stderr,
                stopped=True,
            )
            rec = self.store.finish_pending(rec.id, operation_id=op_id, outcome="stopped") or rec
            return result

        result = HostCheckResult(
            command=cmd,
            exit_code=int(code or 0),
            stdout=stdout,
            stderr=stderr,
        )
        rec = self.store.finish_pending(
            rec.id,
            operation_id=op_id,
            outcome="ok" if result.passed else "failed",
            error=None if result.passed else f"exit {result.exit_code}",
        ) or rec
        return result

    def _run_host_check_raw(self, cmd: str, root: Path) -> HostCheckResult:
        """Run approved test_cmd without pending/history (baseline capture only)."""
        reason = validate_approved_test_cmd(cmd)
        if reason:
            return HostCheckResult(
                command=cmd,
                exit_code=1,
                stdout="",
                stderr="",
                skipped=True,
                skip_reason=reason,
            )
        budget = self._op_budget_s()
        timeout = max(1.0, min(budget, self.provider_timeout_s))
        stop_check = self._make_op_should_stop(time.monotonic() + timeout)
        if stop_check():
            return HostCheckResult(command=cmd, exit_code=1, stdout="", stderr="", stopped=True)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(root),
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            return HostCheckResult(
                command=cmd,
                exit_code=1,
                stdout="",
                stderr=str(exc),
                skipped=True,
                skip_reason=str(exc),
            )
        self._test_proc = proc
        stdout = ""
        stderr = ""
        stopped = False
        try:
            while True:
                if stop_check():
                    stopped = True
                    _kill_process_tree(proc)
                    stdout, stderr = proc.communicate(timeout=2)
                    break
                try:
                    stdout, stderr = proc.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
            code = proc.returncode if proc.returncode is not None else 1
        finally:
            self._test_proc = None
        if stopped:
            return HostCheckResult(
                command=cmd,
                exit_code=code if proc.returncode is not None else 1,
                stdout=stdout,
                stderr=stderr,
                stopped=True,
            )
        return HostCheckResult(
            command=cmd,
            exit_code=int(code or 0),
            stdout=stdout,
            stderr=stderr,
        )


# Re-export for GUI integration convenience
__all__ = [
    "ProjectLoopRunner",
    "ProjectLoopStore",
    "ProjectLoopRecord",
    "prepare_project",
    "ProjectPreview",
    "validate_approved_test_cmd",
    "MAX_EXECUTOR_ROUNDS",
    "MAX_TASK_RELATED_FIX_ATTEMPTS",
    "MAX_WALL_CLOCK_S",
    "MAX_PROVIDER_S",
]
