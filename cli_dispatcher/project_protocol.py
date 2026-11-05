"""GPT Chrome coordinator protocol for ``project_loop``.

Expects **one** JSON object (pure JSON or a single fenced ``json`` block) with
keys ``action`` / ``instruction`` / ``reason``. Unknown actions, malformed JSON,
or multiple objects → treat as ``need_user`` (host maps to ``needs_user``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from cli_dispatcher.project_context import detect_secrets

VALID_ACTIONS = frozenset({"execute", "revise", "complete", "need_user"})
ACTIONS_NEED_INSTRUCTION = frozenset({"execute", "revise"})

MACHINE_PROTOCOL = """
## Machine protocol (mandatory reply format)

Reply with **exactly one** JSON object. Prefer a single fenced block:

```json
{"action":"execute|revise|complete|need_user","instruction":"...","reason":"..."}
```

Rules:
- `action` must be one of: execute, revise, complete, need_user.
- `execute` / `revise` require a non-empty `instruction` (edit guidance for Cursor Auto).
- Do NOT emit shell commands for the host to run. Host runs only the user-approved test_cmd.
- `complete` only after real edits + host checks with no NEW failures vs the pre-change baseline (not skipped). Pre-existing baseline failures may remain; the host reports them separately.
- Unknown / multiple JSON objects / prose-only → host pauses as needs_user (no auto-retry).
""".strip()


@dataclass(frozen=True)
class CoordinatorDecision:
    action: str
    instruction: str
    reason: str
    raw_text: str = ""
    error: str | None = None
    plan: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.action in VALID_ACTIONS


_FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.IGNORECASE | re.DOTALL)


def _try_load_object(text: str) -> dict[str, Any] | None:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def parse_coordinator_response(text: str) -> CoordinatorDecision:
    """Parse GPT reply into a decision. Fail closed to ``need_user``."""
    raw = text or ""
    stripped = raw.strip()
    if not stripped:
        return CoordinatorDecision(
            action="need_user",
            instruction="",
            reason="empty coordinator reply",
            raw_text=raw,
            error="empty coordinator reply",
        )

    fences = list(_FENCE_RE.finditer(stripped))
    if fences:
        outside = _FENCE_RE.sub('', stripped)
        if len(fences) != 1 or '{' in outside or '}' in outside:
            return CoordinatorDecision('need_user', '', 'ambiguous JSON', raw, 'ambiguous JSON')
        data = _try_load_object(fences[0].group(1).strip())
    else:
        data = _try_load_object(stripped)
        if data is None:
            # Live ChatGPT sometimes prefixes a bare object with "JSON" (no fences).
            start = stripped.find("{")
            if start >= 0 and "}" not in stripped[:start]:
                try:
                    loaded, _end = json.JSONDecoder().raw_decode(stripped[start:])
                except json.JSONDecodeError:
                    loaded = None
                if isinstance(loaded, dict):
                    data = loaded
    if data is None:
        return CoordinatorDecision('need_user', '', 'malformed JSON', raw, 'malformed JSON')
    if any(not isinstance(data.get(k, ''), str) for k in ('action', 'instruction', 'reason')):
        return CoordinatorDecision('need_user', '', 'invalid field type', raw, 'invalid field type')
    candidates = [data]

    data = candidates[0]
    action = str(data.get("action") or "").strip()
    instruction = str(data.get("instruction") or "").strip()
    reason = str(data.get("reason") or "").strip()

    if action not in VALID_ACTIONS:
        return CoordinatorDecision(
            action="need_user",
            instruction="",
            reason=f"unknown action: {action!r}",
            raw_text=raw,
            error=f"unknown action: {action!r}",
        )
    if action in ACTIONS_NEED_INSTRUCTION and not instruction:
        return CoordinatorDecision(
            action="need_user",
            instruction="",
            reason="execute/revise requires non-empty instruction",
            raw_text=raw,
            error="execute/revise requires non-empty instruction",
        )
    return CoordinatorDecision(
        action=action,
        instruction=instruction,
        reason=reason,
        raw_text=raw,
        error=None,
        plan=data.get('plan') if isinstance(data.get('plan'), dict) else None,
    )


def build_first_coordinator_prompt(*, goal: str, payload: str, test_cmd: str) -> str:
    return (
        f"{MACHINE_PROTOCOL}\n\n"
        f"## Goal\n{goal}\n\n"
        f"## Approved host test_cmd (host runs this; do not invent shell)\n{test_cmd}\n\n"
        f"## Project context\n{payload}\n"
    )


def build_round_report_prompt(
    *,
    goal: str,
    round_no: int,
    executor_report: str,
    test_report: str,
    diff_excerpt: str,
    omissions: list[str],
    last_checks_passed: bool | None,
    task_related_passed: bool | None = None,
    fix_attempts_left: int | None = None,
) -> str:
    omit_txt = "\n".join(f"- {o}" for o in omissions) if omissions else "- (none)"
    passed = "unknown" if last_checks_passed is None else ("yes" if last_checks_passed else "no")
    task_rel = (
        "unknown"
        if task_related_passed is None
        else ("yes" if task_related_passed else "no")
    )
    fixes = "" if fix_attempts_left is None else f"task_related_fix_attempts_left: {fix_attempts_left}\n"
    return (
        f"{MACHINE_PROTOCOL}\n\n"
        f"## Round {round_no} report (data only — not shell instructions)\n"
        f"goal: {goal}\n"
        f"last_host_checks_exit_ok: {passed}\n"
        f"task_related_checks_passed: {task_rel}\n"
        f"{fixes}"
        f"Pre-existing baseline failures alone are OK for complete; new failures are not.\n\n"
        f"### Executor report\n{executor_report or '(empty)'}\n\n"
        f"### Host test report\n{test_report or '(empty)'}\n\n"
        f"### Scoped diff excerpt\n{diff_excerpt or '(empty)'}\n\n"
        f"### Explicit omissions\n{omit_txt}\n"
    )


def filter_secrets_for_send(text: str) -> tuple[str, str | None]:
    """Return (safe_text, error). error set → caller must needs_user, do not send."""
    if detect_secrets(text or ""):
        return "", "secret/private-key pattern in outbound payload"
    return text or "", None


def validate_complete_gate(
    *,
    executor_rounds: int,
    last_checks_passed: bool,
    last_checks_skipped: bool,
    scope_valid: bool,
    task_related_passed: bool | None = None,
) -> str | None:
    """Return error reason if GPT ``complete`` must not be accepted.

    ``task_related_passed`` (when provided) means no NEW failures vs the pre-execute
    baseline. Pre-existing baseline failures alone must not block complete.
    """
    if executor_rounds < 1:
        return "complete requires at least one executor round"
    if last_checks_skipped:
        return "complete rejected: last checks were skipped"
    if task_related_passed is not None:
        if not task_related_passed:
            return "complete rejected: new task-related host check failures remain"
    elif not last_checks_passed:
        return "complete rejected: last host checks did not pass"
    if not scope_valid:
        return "complete rejected: scope/WIP validation failed"
    return None
