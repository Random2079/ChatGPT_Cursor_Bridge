"""First Live TXT-attachment E2E planner (outside ProjectLoopRunner).

Default: prepare + offline/RO checks only.
Real ``DOM.setFileInputFiles`` + Send require in-process arm with BOTH
``OWNER_ALLOWS_LIVE_SEND`` and ``OWNER_ALLOWS_TXT_ATTACH_LIVE``.

Uncertain reply → no resend, no auto switch to text paste.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from bridge.adapters.chatgpt_guard import extract_composer_draft, extract_conversation_id
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.cdp.client import list_targets
from bridge.cdp.discover import ChatTarget, list_chatgpt_chats
from bridge.durable_submit import find_progress_blocker, gated_adapter_submit, live_send_journal
from bridge.host_send_gate import HostSendDenied, require_bound_grant
from bridge.experiments.chatgpt_txt_attach import (
    CONFIRM_TXT_ATTACH_LIVE,
    LIVE_GATE,
    AmbiguousFileInput,
    AttachmentTimeout,
    AttachBundle,
    CdpFileAttach,
    LiveAttachNotArmed,
    NoEligibleFileInput,
    ReplyOutcome,
    TransportMode,
    build_context_txt,
    compare_payload_sizes,
    evaluate_reply_for_operation,
)  # AmbiguousFileInput used on attach + ready
from bridge.adapters.chatgpt_turns import last_chatgpt_assistant_turn
from bridge.adapters.base import AdapterSendUncertain, AdapterAmbiguity


@dataclass
class PreSubmitCheck:
    name: str
    ok: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LiveTxtE2EPlan:
    verdict: str  # GO | NO-GO | ARMED_READY | BLOCKED
    transport: str = TransportMode.TXT_ATTACH.value
    text_fallback: str = "manual_only"
    bundle: dict[str, Any] = field(default_factory=dict)
    size_compare: dict[str, Any] = field(default_factory=dict)
    pin: dict[str, Any] = field(default_factory=dict)
    file_input: dict[str, Any] = field(default_factory=dict)
    pre_submit: list[dict[str, Any]] = field(default_factory=list)
    gate: dict[str, Any] = field(default_factory=dict)
    executed: dict[str, Any] = field(default_factory=dict)
    permissions_required: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _pick_bridge_chat(port: int = 9222) -> ChatTarget | None:
    chats = list_chatgpt_chats(port)
    if not chats:
        pages = [
            t for t in list_targets(port)
            if t.get("type") == "page" and "chatgpt.com" in (t.get("url") or "") and "/c/" in (t.get("url") or "")
        ]
        if not pages:
            return None
        p = pages[0]
        return ChatTarget(
            port=port,
            target_id=str(p.get("id") or ""),
            title=str(p.get("title") or ""),
            url=str(p.get("url") or ""),
            ws_url=str(p.get("webSocketDebuggerUrl") or ""),
            kind="chatgpt",
        )
    return next((c for c in chats if "/c/" in (c.url or "")), chats[0])


def run_presubmit_checks(adapter: ChatGPTCdpAdapter, journal=None) -> list[PreSubmitCheck]:
    checks: list[PreSubmitCheck] = []
    state = adapter._page_state()
    pin = adapter.pinned_conversation_id or ""
    current = extract_conversation_id(str(state.get("href") or "")) or state.get("conversationId")
    checks.append(
        PreSubmitCheck(
            "pin",
            bool(pin) and str(current) == str(pin),
            f"pinned={pin!r} current={current!r}",
        )
    )
    checks.append(
        PreSubmitCheck(
            "composer_present",
            bool(state.get("hasComposer")),
            "hasComposer=" + str(bool(state.get("hasComposer"))),
        )
    )
    draft = extract_composer_draft(state)
    checks.append(
        PreSubmitCheck(
            "composer_empty",
            not bool(draft),
            ("draft=" + draft[:80]) if draft else "empty",
        )
    )
    checks.append(
        PreSubmitCheck(
            "not_streaming",
            not bool(state.get("streaming")),
            "streaming=" + str(bool(state.get("streaming"))),
        )
    )
    j = journal
    own_journal = False
    if j is None:
        j = live_send_journal()
        own_journal = True
    try:
        blocked = find_progress_blocker(j)
        checks.append(
            PreSubmitCheck(
                "send_journal_clear",
                blocked is None,
                blocked or "clear",
            )
        )
    finally:
        if own_journal:
            j.close()
    return checks


def prepare_live_txt_e2e(
    *,
    work_dir: Path,
    port: int = 9222,
    execute_live: bool = False,
    arm_live_send_phrase: str | None = None,
    arm_txt_attach_phrase: str | None = None,
    arm_reason: str = "txt_attach_e2e",
    attachment_timeout_s: float = 45.0,
    reply_timeout_s: float = 90.0,
    cancel: Callable[[], bool] | None = None,
) -> LiveTxtE2EPlan:
    """Build disposable TXT + RO preflight. Live attach/send only if execute_live+armed."""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    bundle = build_context_txt(work_dir / "disposable_live")
    plan = LiveTxtE2EPlan(
        verdict="NO-GO",
        bundle=bundle.to_dict(),
        size_compare=compare_payload_sizes(
            full_text_chars=30_000,
            instruction_chars=len(bundle.instruction),
            context_chars=bundle.context_chars,
        ),
        permissions_required=[
            "OWNER_ALLOWS_LIVE_SEND (in-process)",
            f"{CONFIRM_TXT_ATTACH_LIVE} (in-process)",
            "Explicit execute_live=True on this prep script",
            "Pinned Bridge /c/ chat with empty composer",
        ],
        notes=[
            "Text paste transport remains available as manual fallback only.",
            "After UNCERTAIN: no resend, no auto fallback to text paste.",
            "Does not touch hello / ProjectLoopRunner / project originals.",
        ],
    )

    if execute_live:
        try:
            LIVE_GATE.arm(
                live_send_phrase=arm_live_send_phrase or "",
                txt_attach_phrase=arm_txt_attach_phrase or "",
                reason=arm_reason,
            )
        except ValueError as exc:
            plan.blockers.append(f"arm_refused: {exc}")
            plan.gate = LIVE_GATE.status()
            plan.verdict = "NO-GO"
            return plan
    plan.gate = LIVE_GATE.status()

    target = _pick_bridge_chat(port)
    if target is None or not target.ws_url:
        plan.blockers.append("no_chatgpt_conversation_on_cdp")
        plan.verdict = "NO-GO"
        return plan

    pin_id = extract_conversation_id(target.url or "")
    plan.pin = {
        "url": target.url,
        "title": target.title,
        "conversation_id": pin_id,
        "target_id": target.target_id,
    }
    if not pin_id:
        plan.blockers.append("target_not_conversation_/c/")
        plan.verdict = "NO-GO"
        return plan

    adapter = ChatGPTCdpAdapter(target)
    helper = CdpFileAttach(adapter._cdp)
    try:
        checks = run_presubmit_checks(adapter)
        plan.pre_submit = [c.to_dict() for c in checks]
        failed = [c for c in checks if not c.ok]
        if failed:
            plan.blockers.extend([f"presubmit:{c.name}:{c.detail}" for c in failed])

        inv = helper.inventory_file_inputs()
        pick = None
        try:
            pick = helper.resolve_unique_txt_input(inv)
            plan.file_input = {
                "inventory_count": inv.get("count"),
                "pick": pick.to_dict(),
                "inventory": inv,
                "hardcoded_index": False,
            }
        except AmbiguousFileInput as exc:
            plan.file_input = {"inventory": inv, "error": "ambiguous", "detail": str(exc)}
            plan.blockers.append(f"file_input_ambiguous:{exc}")
        except NoEligibleFileInput as exc:
            plan.file_input = {"inventory": inv, "error": "none", "detail": str(exc)}
            plan.blockers.append(f"file_input_none:{exc}")

        if plan.blockers or pick is None:
            plan.verdict = "NO-GO"
            plan.executed = {
                "attached": False,
                "sent": False,
                "reason": "presubmit_or_file_input_blocked",
            }
            plan.notes.append(
                "Old uncertain journal ops are NOT auto-resolved — owner must resolve or abandon explicitly."
            )
            return plan

        if not execute_live:
            plan.verdict = "GO"
            plan.notes.append(
                "Prep GO — stopped before setFileInputFiles/Send (execute_live=False)."
            )
            plan.executed = {
                "attached": False,
                "sent": False,
                "reason": "owner_permission_required",
            }
            return plan

        try:
            LIVE_GATE.require_armed(action="setFileInputFiles+send")
        except LiveAttachNotArmed as exc:
            plan.blockers.append(str(exc))
            plan.verdict = "NO-GO"
            return plan
        try:
            require_bound_grant()
        except HostSendDenied as exc:
            plan.executed = {"attached": False, "sent": False, "error": str(exc), "resend": False}
            plan.blockers.append("host_grant_missing")
            plan.verdict = "NO-GO"
            return plan

        # --- Live path (owner-armed only) ---
        # File-chooser intercept + backendNodeId (index-only setFileInputFiles left files=0 on ChatGPT).
        try:
            attach_out = helper.attach_via_file_chooser([bundle.context_path], inv=inv)
        except (AmbiguousFileInput, AttachmentTimeout, NoEligibleFileInput, RuntimeError) as exc:
            plan.executed = {
                "attached_attempted": True,
                "attached": False,
                "ready": False,
                "sent": False,
                "error": str(exc),
                "resend": False,
            }
            plan.blockers.append(f"attach_blocked:{type(exc).__name__}")
            plan.verdict = "BLOCKED"
            return plan
        try:
            ready = helper.wait_attachment_ready(
                bundle.context_path.name,
                timeout_s=attachment_timeout_s,
                cancel=cancel,
            )
        except AmbiguousFileInput as exc:
            plan.executed = {
                "attached_attempted": True,
                "attached": attach_out,
                "ready": False,
                "sent": False,
                "error": str(exc),
                "resend": False,
            }
            plan.blockers.append("attachment_ambiguous_stop")
            plan.verdict = "BLOCKED"
            return plan
        except AttachmentTimeout as exc:
            plan.executed = {
                "attached_attempted": True,
                "attached": attach_out,
                "ready": False,
                "sent": False,
                "error": str(exc),
            }
            plan.blockers.append("attachment_timeout_stop")
            plan.verdict = "BLOCKED"
            return plan

        baseline_assistant = last_chatgpt_assistant_turn(adapter._page_state().get("body") or "")
        try:
            gated_adapter_submit(adapter, bundle.instruction, cancel=cancel)
        except HostSendDenied as exc:
            plan.executed = {
                "attached": True,
                "ready": ready,
                "sent": False,
                "error": str(exc),
                "resend": False,
            }
            plan.blockers.append("host_grant_missing")
            plan.verdict = "NO-GO"
            return plan
        except AdapterSendUncertain as exc:
            plan.executed = {
                "attached": True,
                "ready": ready,
                "sent": False,
                "uncertain": True,
                "error": str(exc),
                "resend": False,
                "auto_text_fallback": False,
            }
            plan.blockers.append("send_uncertain_no_retry")
            plan.verdict = "BLOCKED"
            return plan
        except AdapterAmbiguity as exc:
            plan.executed = {
                "attached": True,
                "ready": ready,
                "sent": False,
                "error": str(exc),
                "resend": False,
            }
            plan.blockers.append(f"send_ambiguity:{exc}")
            plan.verdict = "BLOCKED"
            return plan

        outcome = _wait_matched_reply(
            adapter,
            bundle=bundle,
            baseline_assistant=baseline_assistant or "",
            timeout_s=reply_timeout_s,
            cancel=cancel,
        )
        plan.executed = {
            "attached": True,
            "ready": ready,
            "sent": True,
            "reply": outcome.to_dict(),
            "resend": False,
            "auto_text_fallback": False,
        }
        if outcome.matched:
            plan.verdict = "GO"
            plan.notes.append("Live TXT-attach E2E matched operation_id+marker.")
        else:
            plan.verdict = "BLOCKED"
            plan.blockers.append(f"reply_{outcome.status}:{outcome.detail}")
        return plan
    finally:
        try:
            adapter.close()
        except Exception:
            pass
        if execute_live:
            LIVE_GATE.disarm()


def _wait_matched_reply(
    adapter: ChatGPTCdpAdapter,
    *,
    bundle: AttachBundle,
    baseline_assistant: str,
    timeout_s: float,
    cancel: Callable[[], bool] | None,
) -> ReplyOutcome:
    deadline = time.monotonic() + timeout_s
    last_text = ""
    while time.monotonic() < deadline:
        if cancel and cancel():
            return ReplyOutcome(
                status="uncertain",
                detail="cancelled",
                resend_allowed=False,
                fallback_auto=False,
            )
        state = adapter._page_state()
        if state.get("streaming"):
            time.sleep(0.4)
            continue
        body = str(state.get("body") or "")
        turn = last_chatgpt_assistant_turn(body) or ""
        if turn and turn != baseline_assistant:
            last_text = turn
            out = evaluate_reply_for_operation(
                turn, operation_id=bundle.operation_id, marker=bundle.marker
            )
            if out.matched:
                return out
            # New turn but wrong id → uncertain, stop (do not keep waiting forever for "maybe later")
            return out
        time.sleep(0.5)
    return ReplyOutcome(
        status="timeout",
        reply_text=last_text[:2000],
        matched=False,
        resend_allowed=False,
        fallback_auto=False,
        detail="reply timeout — refuse retry",
    )


def write_plan(plan: LiveTxtE2EPlan, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path
