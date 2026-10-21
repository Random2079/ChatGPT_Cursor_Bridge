"""Safe coding task: plan (read-only) → Approve → capped shell steps → report.

No --force/--yolo. Agents stay read-only/plan. Writes only via user-approved
commands that the dispatcher runs itself inside the worktree.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from cli_dispatcher.providers.base import ChatProvider, OnDelta, OnStatus, TurnResult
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

Repo root: {repo}

User task:
{task}

Rules:
- Do NOT edit files, do NOT run mutating tools.
- Propose a short plan (max 8 bullets).
- Then output the exact shell commands that would implement the task AFTER human approval.
- Put commands in a fenced block with language tag `commands`, one command per line.
- Prefer tests and local checks. Never include git push, force flags, or system-wide deletes.
- If the task is unclear, ask one clarifying question instead of inventing write commands.

Example:
```commands
python -m pytest -q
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

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.plan_text)


@dataclass
class ApplyResult:
    ran: list[CommandResult] = field(default_factory=list)
    stopped: bool = False
    error: str | None = None
    steps_used: int = 0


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
    should_stop: Callable[[], bool] | None = None,
) -> PlanResult:
    prompt = build_plan_prompt(task, worktree=worktree.path, repo=worktree.repo)
    # Prefer plan/readonly kwargs when provider supports them.
    kwargs = dict(
        session_id=session_id,
        on_delta=on_delta,
        on_status=on_status,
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
        turn = send(prompt, **kwargs)

    text = (turn.text or "").strip()
    cmds = parse_commands_block(text)
    err = turn.error
    if turn.stopped:
        err = err or "Stopped by user"
    if not text and not err:
        err = "Empty plan from agent"
    return PlanResult(
        worktree=worktree,
        task=task,
        provider=getattr(provider, "name", "?"),
        plan_text=text,
        commands=cmds,
        turn=turn,
        error=err,
    )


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
    if approved and apply is not None and not (apply.stopped and not apply.ran):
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
        "",
        "## Plan",
        plan.plan_text or "(empty)",
        "",
        "## Proposed commands",
    ]
    if plan.commands:
        lines.extend(f"- {c}" for c in plan.commands)
    else:
        lines.append("(none parsed — need ```commands``` block)")

    lines.append("")
    lines.append("## Apply")
    if not approved:
        lines.append("Not approved — no commands executed.")
    elif apply is None:
        lines.append("(no apply result)")
    else:
        lines.append(f"steps_used: {apply.steps_used}")
        if apply.stopped:
            lines.append("stopped: yes")
        if apply.error:
            lines.append(f"error: {apply.error}")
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
    )
