"""Durable submit for Prep/bootstrap/smoke. Engine journals its own relay calls."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from bridge.adapters.base import AgentAdapter
from bridge.fg_guard import FgGuard
from bridge.send_journal import (
    JournalError, SendJournal, SendJournalBlocked, SendResult, adapter_identity, block_message,
)


def live_send_journal() -> SendJournal:
    return SendJournal()  # Lazy open: callers can report storage errors as SEND_BLOCKED.


def find_progress_blocker(journal: SendJournal | None = None) -> str | None:
    owned = journal is None
    j = journal if journal is not None else live_send_journal()
    try:
        rec = j.find_blocking_operation()
        return block_message(rec) if rec is not None else None
    except JournalError as exc:
        return f"SEND_BLOCKED: {exc}"
    finally:
        if owned:
            j.close()


@dataclass(frozen=True)
class ControlSendSource:
    """Synthetic control action, never a native provider turn ID."""
    action: str
    name: str = "control"

    @property
    def journal_identity(self) -> str:
        return f"control|action={self.action}"

    def describe(self) -> str:
        return self.journal_identity


def control_raw_source(action: str, payload: str, recipient: AgentAdapter) -> str:
    identity = adapter_identity(recipient)
    if identity.startswith("cursor|"):
        # A restart changes the target ID, not the identity of a retry. Preserve
        # the full current identity separately in recipient_identity diagnostics.
        identity = "|".join(p for p in identity.split("|") if not p.startswith("target="))
    return f"[[BRIDGE:CONTROL]]\naction={action}\nrecipient={identity}\n---\n{payload}"


@dataclass
class DurableSubmitOutcome:
    operation_id: str
    blocked: bool = False
    uncertain: bool = False
    message: str = ""


def durable_paste_and_send(
    recipient: AgentAdapter,
    payload: str,
    *,
    action: str,
    journal: SendJournal | None = None,
    fg_guard: FgGuard | None = None,
    fg_step: str = "control_send",
    on_fg_steal_pause: Callable[[], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> DurableSubmitOutcome:
    """Reserve durably before the adapter; no fallback, retry, or inferred delivery."""
    owned = journal is None
    j = journal if journal is not None else live_send_journal()
    try:
        try:
            op = j.begin_send(source=ControlSendSource(action), recipient=recipient,
                raw_source_response=control_raw_source(action, payload, recipient), send_payload=payload)
        except SendJournalBlocked as exc:
            return DurableSubmitOutcome(exc.operation_id or "", blocked=True, message=str(exc))
        except JournalError as exc:
            return DurableSubmitOutcome("", blocked=True, message=f"SEND_BLOCKED: {exc}")

        entered = False
        guard_started = False
        guard = fg_guard
        outcome = DurableSubmitOutcome(op)
        try:
            if guard is None:
                guard = FgGuard()
            guard.begin_action(f"before_send:{fg_step}")
            guard_started = True
            if cancel and cancel():
                raise RuntimeError("send cancelled before adapter entry")
            j.mark_adapter_started(op)
            entered = True
            from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
            if cancel is not None and isinstance(recipient, ChatGPTCdpAdapter):
                recipient.paste_and_send(payload, cancel=cancel)
            else:
                recipient.paste_and_send(payload)
            j.complete_success(op)
        except Exception as exc:  # The adapter may side-effect before any error type.
            if entered:
                detail = _mark_unknown(j, op, exc)
                outcome.uncertain = True
                outcome.message = f"SEND_UNCERTAIN: {exc}{detail}"
            else:
                outcome.blocked = True
                outcome.message = f"SEND_BLOCKED before adapter: {exc}"
                try:
                    j.release_not_attempted(op, outcome.message)
                except JournalError as journal_exc:
                    outcome.message += f"; journal remains unresolved: {journal_exc}"
        finally:
            if guard_started:
                try:
                    if not guard.end_action(f"after_send:{fg_step}"):
                        outcome.blocked = True
                        outcome.message += "; FG_STEAL across send — paused"
                        if on_fg_steal_pause:
                            on_fg_steal_pause()
                except Exception as exc:
                    outcome.blocked = True
                    outcome.message += f"; FG_ERR after send: {exc}"
        return outcome
    finally:
        if owned:
            j.close()


def gated_adapter_submit(recipient: AgentAdapter, payload: str, *, cancel: Callable[[], bool] | None = None) -> None:
    """Real submit stays inside the adapter host gate. Callers cannot skip it."""
    from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter

    if cancel is not None and isinstance(recipient, ChatGPTCdpAdapter):
        recipient.paste_and_send(payload, cancel=cancel)
    else:
        recipient.paste_and_send(payload)


def _mark_unknown(journal: SendJournal, operation_id: str, exc: BaseException) -> str:
    try:
        journal.mark_unresolved(operation_id, result=SendResult.UNCERTAIN, exception_text=str(exc))
        return ""
    except JournalError as journal_exc:
        # The committed reservation still blocks recovery; do not suppress its cause.
        return f"; journal remains inflight: {journal_exc}"
