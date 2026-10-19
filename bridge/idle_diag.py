"""Shared idle-wait diagnostics for bridge engine (mock-safe)."""

from __future__ import annotations

import time
from typing import Any

from bridge.adapters.cursor_snap import classify_busy_timeout


def adapter_idle_evidence(agent: Any) -> dict[str, Any] | None:
    fn = getattr(agent, "idle_evidence", None)
    if fn is None:
        return None
    try:
        out = fn()
    except Exception:  # noqa: BLE001
        return None
    return out if isinstance(out, dict) else None


class IdleWaitDiag:
    """Track progress while an agent stays busy; log sparingly."""

    def __init__(self, agent_name: str, logger, *, phase: str) -> None:
        self.agent_name = agent_name
        self.logger = logger
        self.phase = phase
        self.started = time.monotonic()
        self.last_progress = self.started
        self.initial_len: int | None = None
        self.last_len: int | None = None
        self.last_text = ""
        self.progress_observed = False
        self.last_fingerprint = ""
        self.completion_hint = False
        self._logged_start = False
        self._last_kind: str | None = None

    def tick(self, busy: bool, evidence: dict[str, Any] | None) -> None:
        if not busy:
            return
        if not self._logged_start:
            detail = _ev_summary(evidence)
            self.logger.log(self.agent_name, "IDLE_WAIT", f"{self.phase} start {detail}")
            self._logged_start = True
        if not evidence:
            return
        rl = evidence.get("response_len")
        self.completion_hint = bool(evidence.get("completion_hint"))
        if rl is None:
            return
        if self.initial_len is None:
            self.initial_len = int(rl)
            self.last_len = int(rl)
            self.last_text = str(evidence.get("last_preview") or "")
            self.last_fingerprint = str(evidence.get("response_fingerprint") or self.last_text)
            return
        text = str(evidence.get("last_preview") or self.last_text)
        prev_len = self.last_len
        fingerprint = str(evidence.get("response_fingerprint") or text)
        if int(rl) != prev_len or fingerprint != self.last_fingerprint:
            self.progress_observed = True
            self.last_progress = time.monotonic()
            kind = "response_len_change" if int(rl) != prev_len else "response_text_change"
            self.last_len = int(rl)
            self.last_text = text
            self.last_fingerprint = fingerprint
            if kind != self._last_kind:
                self._last_kind = kind
                self.logger.log(
                    self.agent_name,
                    "IDLE_PROGRESS",
                    f"{self.phase} len={rl} stops={evidence.get('visible_stop_count', '?')}",
                )

    def timeout_message(self, still_busy: bool) -> str:
        elapsed = time.monotonic() - self.started
        progress_age = time.monotonic() - self.last_progress
        rl = self.last_len or 0
        il = self.initial_len or 0
        kind = classify_busy_timeout(
            still_busy=still_busy,
            response_len=rl,
            initial_len=il,
            last_progress_age_s=progress_age,
            last_text='[[BRIDGE:SEND]]' if self.completion_hint else self.last_text,
            progress_observed=self.progress_observed,
        )
        return (
            f"{self.agent_name}: timeout waiting to become idle "
            f"({kind}; elapsed={elapsed:.1f}s progress_age={progress_age:.1f}s "
            f"len={rl} initial_len={il})"
        )


def _ev_summary(evidence: dict[str, Any] | None) -> str:
    if not evidence:
        return "no_evidence"
    parts = [
        f"stops={evidence.get('visible_stop_count', '?')}",
        f"len={evidence.get('response_len', '?')}",
    ]
    reason = evidence.get("busy_reason")
    if reason:
        parts.append(f"reason={reason}")
    return " ".join(parts)
