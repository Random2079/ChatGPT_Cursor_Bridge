"""Human-readable project-loop stages driven by real runner phases/events.

Never invent progress — only map known phases/history events to UI rows.
"""

from __future__ import annotations

from typing import Any

# Ordered pipeline the user sees. Status is filled from real state only.
STAGE_DEFS: list[dict[str, str]] = [
    {"id": "gpt_plan", "title": "GPT изучает и планирует"},
    {"id": "cursor_exec", "title": "Cursor выполняет изменения"},
    {"id": "host_check", "title": "Host проверяет результат"},
    {"id": "gpt_review", "title": "GPT принимает решение"},
    {"id": "done", "title": "Завершено или нужно действие"},
]

_PHASE_TO_STAGE = {
    "prepare": "gpt_plan",
    "consent": "gpt_plan",
    "coordinator": "gpt_plan",
    "executor": "cursor_exec",
    "host_tests": "host_check",
    "review": "gpt_review",
    "complete": "done",
    "done": "done",
    "needs_user": "done",
    "stopped": "done",
    "failed": "done",
    "error": "done",
    "running": "gpt_plan",
    "pending": "gpt_plan",
    "idle": "gpt_plan",
}


def stage_id_for_phase(phase: str | None) -> str:
    return _PHASE_TO_STAGE.get(str(phase or "idle"), "gpt_plan")


def build_stage_rows(
    *,
    phase: str | None = None,
    state: str | None = None,
    history: list[dict[str, Any]] | None = None,
    reason: str | None = None,
    error: str | None = None,
    executor_count: int = 0,
    last_checks_passed: bool | None = None,
) -> list[dict[str, Any]]:
    """Return stage rows with status: pending | active | done | blocked.

    Details come only from real history/reason — empty when unknown.
    """
    active = stage_id_for_phase(phase if state not in ("complete", "done", "needs_user", "stopped", "failed", "error") else state)
    if state in ("complete", "done"):
        active = "done"
    elif state in ("needs_user", "stopped", "failed", "error"):
        active = "done"

    hist = list(history or [])
    seen_phases = {str(h.get("phase") or "") for h in hist if isinstance(h, dict)}
    seen_events = {str(h.get("event") or "") for h in hist if isinstance(h, dict)}

    def details_for(stage_id: str) -> str:
        bits: list[str] = []
        if stage_id == "cursor_exec" and executor_count:
            bits.append(f"Запусков Cursor: {executor_count}")
        if stage_id == "host_check" and last_checks_passed is not None:
            bits.append("Проверки прошли" if last_checks_passed else "Проверки не прошли")
        if stage_id == "done":
            if reason:
                bits.append(str(reason)[:400])
            if error:
                bits.append(str(error)[:400])
        # Pull matching history lines.
        for h in hist[-12:]:
            if not isinstance(h, dict):
                continue
            ph = str(h.get("phase") or "")
            if stage_id_for_phase(ph) != stage_id and h.get("event") not in (
                "recover",
                "rename",
                "finish_pending",
                "pending",
            ):
                continue
            if stage_id_for_phase(ph) == stage_id or (
                stage_id == "done" and h.get("event") in ("recover", "finish_pending")
            ):
                line = f"{h.get('event') or ''}: {h.get('outcome') or h.get('detail') or h.get('kind') or ''}".strip(": ")
                if line and line not in bits:
                    bits.append(line[:240])
        return "\n".join(bits)

    rows: list[dict[str, Any]] = []
    order_ids = [s["id"] for s in STAGE_DEFS]
    active_i = order_ids.index(active) if active in order_ids else 0
    terminal_ok = state in ("complete", "done")
    terminal_bad = state in ("needs_user", "stopped", "failed", "error")

    for i, spec in enumerate(STAGE_DEFS):
        sid = spec["id"]
        if terminal_ok and sid == "done":
            status = "done"
        elif terminal_bad and sid == "done":
            status = "blocked"
        elif i < active_i:
            status = "done"
        elif i == active_i:
            status = "active" if not terminal_ok else "done"
        else:
            # Only mark future stages pending — never claim done without evidence.
            status = "pending"
            # Soft evidence from history that a later stage already ran in a prior round.
            if sid == "cursor_exec" and ("executor" in seen_phases or executor_count > 0) and i < active_i:
                status = "done"
            if sid == "host_check" and ("host_tests" in seen_phases or last_checks_passed is not None) and i < active_i:
                status = "done"
        rows.append(
            {
                "id": sid,
                "title": spec["title"],
                "status": status,
                "details": details_for(sid),
            }
        )
    return rows


STATUS_LABEL = {
    "pending": "ожидает",
    "active": "сейчас",
    "done": "готово",
    "blocked": "нужно действие",
}
