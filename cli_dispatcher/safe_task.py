"""Safe coding task: plan (read-only) → Approve → patch/commands in worktree → report.

No --force/--yolo. Agents stay read-only/plan. Writes only after Approve:
validated unified diff applied inside the worktree, then capped test commands.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from cli_dispatcher.providers.base import ChatProvider, OnDelta, OnEvent, OnStatus, TurnResult
from cli_dispatcher.safe_patch import (
    PatchApplyResult,
    apply_unified_diff,
    is_post_patch_command_allowed,
    parse_diff_block,
    validate_unified_diff,
)
from cli_dispatcher.worktree_ops import WorktreeInfo, git_diff_stat

SAFE_TASK_HISTORY_KEY = "SafeTask"
MAX_STEPS_DEFAULT = 5
MAX_STEPS_HARD_CAP = 8

# Even if listed in an approved plan — never run these.
_DENIED_SUBSTRINGS = (
    "git push",
    "git reset --hard",
    "git clean -fd",
    "dangerously-bypass",
    "--yolo",
    "rm -rf /",
    "del /s /q c:",
    "format ",
    "shutdown",
    "mkfs",
)

PLAN_INSTRUCTIONS = """You are in SAFE TASK plan mode (read-only). Workspace ONLY:
{worktree}

Main repo (DO NOT modify; patch applies only to the worktree copy):
{repo}

User task:
{task}

Rules:
- Do NOT edit files yourself and do NOT run mutating tools.
- Propose a short plan (max 8 bullets).
- For code changes: output a unified diff in a fenced block tagged `diff` (or `patch`).
  Paths must be relative to the worktree root (e.g. path/to/file.py). No `..`, no absolute paths.
- Also output post-apply checks in a `commands` fence (tests / git status / git diff only).
- Never include git push, force flags, or system-wide deletes.
- If unclear, ask one clarifying question instead of inventing a write.

Example:
```diff
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1,1 +1,2 @@
 hello
+safe-task-marker
```

```commands
git status --short
```
"""


@dataclass
class CommandResult:
    command: str
    exit_code: int
    stdout: str
    stderr: str
    skipped: bool = False
    skip_reason: str | None = None


@dataclass
class PlanResult:
    worktree: WorktreeInfo
    task: str
    provider: str
    plan_text: str
    commands: list[str]
    turn: TurnResult
    error: str | None = None
    patch_text: str | None = None
    patch_files: list[str] = field(default_factory=list)
    patch_error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.plan_text)

    @property
    def has_valid_patch(self) -> bool:
        return bool(self.patch_text) and self.patch_error is None

    @property
    def can_approve(self) -> bool:
        """Approve only if we have a valid patch and/or commands; invalid patch blocks."""
        if self.patch_text is not None and self.patch_error:
            return False
        return self.has_valid_patch or bool(self.commands)


@dataclass
class ApplyResult:
    ran: list[CommandResult] = field(default_factory=list)
    stopped: bool = False
    error: str | None = None
    steps_used: int = 0
    patch: PatchApplyResult | None = None


@dataclass
class TaskReport:
    worktree: WorktreeInfo
    task: str
    provider: str
    plan_text: str
    commands_proposed: list[str]
    apply: ApplyResult | None
    diff: str
    tests: CommandResult | None
    approved: bool
    text: str
    patch_files: list[str] = field(default_factory=list)


def parse_commands_block(text: str) -> list[str]:
    """Extract lines from ```commands ... ``` fence."""
    if not text:
        return []
    m = re.search(r"```commands\s*\n(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return []
    out: list[str] = []
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        out.append(s)
    return out


def is_command_denied(cmd: str) -> str | None:
    low = cmd.strip().lower()
    if not low:
        return "empty command"
    for bad in _DENIED_SUBSTRINGS:
        if bad in low:
            return f"denied pattern: {bad!r}"
    # block absolute drive jumps outside typical relative cmds is soft — deny `cd /d C:\` alone ok
    if re.search(r"\b(rmdir|rd)\b.*\\windows\\", low):
        return "denied: windows system path"
    return None


def clamp_max_steps(n: int) -> int:
    if n < 1:
        return 1
    return min(n, MAX_STEPS_HARD_CAP)


def build_plan_prompt(task: str, *, worktree: Path, repo: Path) -> str:
    return PLAN_INSTRUCTIONS.format(
        worktree=worktree,
        repo=repo,
        task=task.strip(),
    )


def run_plan(
    provider: ChatProvider,
    *,
    worktree: WorktreeInfo,
    task: str,
    session_id: str | None = None,
    on_delta: OnDelta | None = None,
    on_status: OnStatus | None = None,
    on_event: OnEvent | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> PlanResult:
    prompt = build_plan_prompt(task, worktree=worktree.path, repo=worktree.repo)
    # Prefer plan/readonly kwargs when provider supports them.
    kwargs = dict(
        session_id=session_id,
        on_delta=on_delta,
        on_status=on_status,
        on_event=on_event,
        should_stop=should_stop,
    )
    send = provider.send
    try:
        turn = send(  # type: ignore[call-arg]
            prompt,
            workspace=worktree.path,
            mode="plan",
            force=False,
            **kwargs,
        )
    except TypeError:
        kwargs.pop("on_event", None)
        try:
            turn = send(prompt, **kwargs)
        except TypeError:
            kwargs.pop("workspace", None)
            kwargs.pop("mode", None)
            kwargs.pop("force", None)
            turn = send(prompt, **kwargs)

    text = (turn.text or "").strip()
    cmds = parse_commands_block(text)
    err = turn.error
    if turn.stopped:
        err = err or "Stopped by user"
    if not text and not err:
        err = "Empty plan from agent"

    patch_text = parse_diff_block(text)
    patch_files: list[str] = []
    patch_error: str | None = None
    if patch_text is not None:
        v = validate_unified_diff(
            patch_text,
            worktree=worktree.path,
            main_repo=worktree.repo,
        )
        if v.ok:
            patch_text = v.diff_text
            patch_files = list(v.files)
        else:
            patch_error = v.error or "invalid patch"
            patch_files = list(v.files)

    return PlanResult(
        worktree=worktree,
        task=task,
        provider=getattr(provider, "name", "?"),
        plan_text=text,
        commands=cmds,
        turn=turn,
        error=err,
        patch_text=patch_text,
        patch_files=patch_files,
        patch_error=patch_error,
    )


def apply_approved_plan(
    plan: PlanResult,
    *,
    max_steps: int = MAX_STEPS_DEFAULT,
    test_cmd: str = "",
    should_stop: Callable[[], bool] | None = None,
    on_status: OnStatus | None = None,
) -> ApplyResult:
    """Apply validated patch (if any) then allowed commands inside worktree only."""
    out = ApplyResult()
    wt = plan.worktree.path
    main = plan.worktree.repo

    if plan.patch_text is not None and plan.patch_error:
        out.error = f"Blocked: invalid patch — {plan.patch_error}"
        return out

    if plan.has_valid_patch:
        if on_status:
            on_status(f"apply patch · files={len(plan.patch_files)}")
        if should_stop and should_stop():
            out.stopped = True
            out.error = "Stopped by user"
            return out
        pret = apply_unified_diff(
            plan.patch_text or "",
            worktree=wt,
            main_repo=main,
        )
        out.patch = pret
        if not pret.ok:
            out.error = pret.error or "patch apply failed"
            return out
        out.steps_used += 1

    commands = list(plan.commands)
    if plan.has_valid_patch:
        # After patch: only test/status-like commands from the plan.
        filtered: list[str] = []
        for c in commands:
            reason = is_post_patch_command_allowed(c) or is_command_denied(c)
            if reason:
                out.ran.append(
                    CommandResult(
                        command=c,
                        exit_code=1,
                        stdout="",
                        stderr="",
                        skipped=True,
                        skip_reason=reason,
                    )
                )
            else:
                filtered.append(c)
        commands = filtered

    if commands:
        cmd_ret = run_approved_commands(
            commands,
            worktree=wt,
            max_steps=max_steps,
            should_stop=should_stop,
            on_status=on_status,
        )
        out.ran.extend(cmd_ret.ran)
        out.steps_used += cmd_ret.steps_used
        out.stopped = out.stopped or cmd_ret.stopped
        if cmd_ret.error and not out.error:
            out.error = cmd_ret.error

    # Always prefer explicit GUI test command when provided (after patch/commands).
    # Caller builds report with run_tests separately; keep apply focused.
    _ = test_cmd  # reserved for future inline test step
    if not plan.has_valid_patch and not plan.commands and not out.error:
        out.error = "Nothing to apply (no valid patch, no commands)"
    return out


def run_approved_commands(
    commands: list[str],
    *,
    worktree: Path,
    max_steps: int = MAX_STEPS_DEFAULT,
    should_stop: Callable[[], bool] | None = None,
    on_status: OnStatus | None = None,
    timeout: float = 300.0,
) -> ApplyResult:
    """Run only pre-approved commands inside worktree. No agent tools."""
    max_steps = clamp_max_steps(max_steps)
    out = ApplyResult()
    for i, raw in enumerate(commands):
        if i >= max_steps:
            out.error = f"Step limit reached ({max_steps}); remaining commands not run"
            break
        if should_stop and should_stop():
            out.stopped = True
            out.error = "Stopped by user"
            break
        reason = is_command_denied(raw)
        if reason:
            out.ran.append(
                CommandResult(
                    command=raw,
                    exit_code=1,
                    stdout="",
                    stderr="",
                    skipped=True,
                    skip_reason=reason,
                )
            )
            out.error = f"Blocked command: {reason}"
            break
        if on_status:
            on_status(f"step {i + 1}/{max_steps}: {raw}")
        try:
            proc = subprocess.run(
                raw,
                cwd=str(worktree),
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            out.ran.append(
                CommandResult(
                    command=raw,
                    exit_code=proc.returncode,
                    stdout=proc.stdout or "",
                    stderr=proc.stderr or "",
                )
            )
            out.steps_used += 1
            if proc.returncode != 0:
                out.error = f"Command failed (exit {proc.returncode}): {raw}"
                break
        except subprocess.TimeoutExpired:
            out.ran.append(
                CommandResult(
                    command=raw,
                    exit_code=-1,
                    stdout="",
                    stderr="timeout",
                )
            )
            out.error = f"Timeout: {raw}"
            break
        except OSError as exc:
            out.error = str(exc)
            break
    return out


def run_tests(
    worktree: Path,
    test_cmd: str,
    *,
    should_stop: Callable[[], bool] | None = None,
    timeout: float = 600.0,
) -> CommandResult:
    cmd = (test_cmd or "").strip()
    if not cmd:
        return CommandResult(
            command="",
            exit_code=0,
            stdout="",
            stderr="",
            skipped=True,
            skip_reason="no test command",
        )
    reason = is_command_denied(cmd)
    if reason:
        return CommandResult(
            command=cmd,
            exit_code=1,
            stdout="",
            stderr="",
            skipped=True,
            skip_reason=reason,
        )
    if should_stop and should_stop():
        return CommandResult(
            command=cmd,
            exit_code=1,
            stdout="",
            stderr="",
            skipped=True,
            skip_reason="Stopped by user",
        )
    proc = subprocess.run(
        cmd,
        cwd=str(worktree),
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return CommandResult(
        command=cmd,
        exit_code=proc.returncode,
        stdout=proc.stdout or "",
        stderr=proc.stderr or "",
    )


def build_task_report(
    *,
    plan: PlanResult,
    approved: bool,
    apply: ApplyResult | None,
    test_cmd: str,
    should_stop: Callable[[], bool] | None = None,
) -> TaskReport:
    diff = git_diff_stat(plan.worktree.path)
    tests = None
    patch_ok = bool(apply and apply.patch and apply.patch.ok)
    should_test = (
        approved
        and apply is not None
        and not apply.stopped
        and (patch_ok or bool(apply.ran) or not apply.error)
    )
    if should_test:
        try:
            tests = run_tests(
                plan.worktree.path,
                test_cmd,
                should_stop=should_stop,
            )
        except subprocess.TimeoutExpired:
            tests = CommandResult(
                command=test_cmd,
                exit_code=-1,
                stdout="",
                stderr="timeout",
            )

    lines = [
        "# Safe task report",
        f"provider: {plan.provider}",
        f"repo: {plan.worktree.repo}",
        f"worktree: {plan.worktree.path}",
        f"branch: {plan.worktree.branch}",
        f"task: {plan.task}",
        f"approved: {approved}",
        f"proposed_commands: {len(plan.commands)}",
        f"proposed_patch_files: {len(plan.patch_files)}",
        "",
        "## Plan",
        plan.plan_text or "(empty)",
        "",
        "## Proposed patch",
    ]
    if plan.patch_text and not plan.patch_error:
        lines.append(f"files: {', '.join(plan.patch_files) or '(none)'}")
        lines.append("```diff")
        lines.append(plan.patch_text[:8000])
        lines.append("```")
    elif plan.patch_error:
        lines.append(f"INVALID / BLOCKED: {plan.patch_error}")
    else:
        lines.append("(no ```diff``` block)")

    lines.append("")
    lines.append("## Proposed commands")
    if plan.commands:
        lines.extend(f"- {c}" for c in plan.commands)
    else:
        lines.append("(none parsed — need ```commands``` block)")

    lines.append("")
    lines.append("## Apply")
    if not approved:
        lines.append("Not approved — no patch/commands executed.")
    elif apply is None:
        lines.append("(no apply result)")
    else:
        lines.append(f"steps_used: {apply.steps_used}")
        if apply.stopped:
            lines.append("stopped: yes")
        if apply.error:
            lines.append(f"error: {apply.error}")
        if apply.patch is not None:
            if apply.patch.ok:
                lines.append(f"patch: OK · files={', '.join(apply.patch.files)}")
            else:
                lines.append(f"patch: FAIL · {apply.patch.error}")
        for r in apply.ran:
            if r.skipped:
                lines.append(f"- SKIP {r.command!r} ({r.skip_reason})")
            else:
                lines.append(f"- exit={r.exit_code} {r.command!r}")
                if r.stdout.strip():
                    lines.append(r.stdout.strip()[:2000])
                if r.stderr.strip():
                    lines.append(r.stderr.strip()[:1000])

    lines.append("")
    lines.append("## git diff")
    lines.append(diff)

    lines.append("")
    lines.append("## tests")
    if tests is None:
        lines.append("(not run)")
    elif tests.skipped:
        lines.append(f"skipped: {tests.skip_reason}")
    else:
        lines.append(f"cmd: {tests.command}")
        lines.append(f"exit: {tests.exit_code}")
        if tests.stdout.strip():
            lines.append(tests.stdout.strip()[:4000])
        if tests.stderr.strip():
            lines.append(tests.stderr.strip()[:2000])

    text = "\n".join(lines) + "\n"
    return TaskReport(
        worktree=plan.worktree,
        task=plan.task,
        provider=plan.provider,
        plan_text=plan.plan_text,
        commands_proposed=list(plan.commands),
        apply=apply,
        diff=diff,
        tests=tests,
        approved=approved,
        text=text,
        patch_files=list(plan.patch_files),
    )
