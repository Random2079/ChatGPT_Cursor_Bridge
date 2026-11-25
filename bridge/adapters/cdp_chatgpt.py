"""ChatGPT adapter via Chrome CDP — no OS focus/mouse/keys."""

from __future__ import annotations

import math
from contextlib import nullcontext
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from bridge.adapters.base import (
    AdapterAmbiguity,
    AdapterSendUncertain,
    AgentAdapter,
    AgentRole,
)
from bridge.adapters.chatgpt_guard import (
    correlate_assistant_to_outbound,
    extract_composer_draft,
    extract_conversation_id,
    pin_mismatch_message,
)
from bridge.adapters.chatgpt_send_js import (
    ack_js,
    baseline_js,
    click_send_js,
    insert_js,
    probe_send_js,
)
from bridge.adapters.chatgpt_turns import (
    USER_TURNS_JS,
    last_chatgpt_assistant_turn,
    parse_chatgpt_assistant_turns,
    parse_chatgpt_user_turns,
)
from bridge.cdp.client import SyncCdp
from bridge.cdp.discover import ChatTarget
from bridge.markers import SEND_MARKER


_PAGE_STATE_JS = r"""
(() => {
  const href = location.href || '';
  const m = href.match(/\/c\/([a-zA-Z0-9_-]+)/i);
  const conversationId = m ? m[1] : null;
  const streaming = !!(
    document.querySelector('.result-streaming')
    || document.querySelector('button[data-testid="stop-button"]')
    || [...document.querySelectorAll('button')].some(b => {
      const a = (b.getAttribute('aria-label') || '') + (b.innerText || '');
      return /stop streaming|остановить генерац|stop generating/i.test(a);
    })
  );
  const composers = [...document.querySelectorAll(
    '#prompt-textarea, [data-testid="prompt-textarea"], #mobile-composer-prompt, [contenteditable="true"][role="textbox"], textarea'
  )].filter(el => el.offsetWidth || el.offsetHeight);
  const draft = composers.length
    ? ((composers[0].innerText || composers[0].value || '') + '').trim()
    : '';
  return {
    href,
    conversationId,
    title: document.title,
    streaming,
    draft,
    hasComposer: composers.length > 0,
    isConversation: !!conversationId,
    body: (document.body && document.body.innerText) || ''
  };
})()
"""

class ChatGPTCdpAdapter(AgentAdapter):
    def __init__(
        self,
        target: ChatTarget,
        *,
        settle_seconds: float = 2.0,
        require_conversation: bool = True,
        send_button_timeout: float = 8.0,
        ack_timeout: float = 15.0,
        send_poll_interval: float = 0.15,
    ) -> None:
        if require_conversation and "/c/" not in (target.url or ""):
            raise AdapterAmbiguity(f"ChatGPT target is not a /c/ conversation: {target.url}")
        pinned = extract_conversation_id(target.url or "")
        if require_conversation and not pinned:
            raise AdapterAmbiguity(f"ChatGPT target missing conversation id: {target.url}")
        self.target = target
        self.role = AgentRole.CHATGPT
        self.name = f"ChatGPT:{target.title[:40]}"
        self.settle_seconds = settle_seconds
        self.require_conversation = require_conversation
        self._send_lock = threading.Lock()
        self.send_button_timeout = send_button_timeout
        self.ack_timeout = ack_timeout
        self.send_poll_interval = send_poll_interval
        self.pinned_conversation_id: str | None = pinned
        self.pinned_target_id: str = target.target_id
        self._pending_outbound: str | None = None
        self._bootstrap_seed_allowed = True
        self._cdp = SyncCdp(target.ws_url)
        self._last_raw = ""

    def rebind(self, target: ChatTarget) -> None:
        pinned = extract_conversation_id(target.url or "")
        if not pinned:
            raise AdapterAmbiguity(f"rebind requires /c/ conversation id: {target.url}")
        self._cdp.close()
        self.target = target
        self.name = f"ChatGPT:{target.title[:40]}"
        self.require_conversation = True
        self.pinned_conversation_id = pinned
        self.pinned_target_id = target.target_id
        self._pending_outbound = None
        self._bootstrap_seed_allowed = True
        self._cdp = SyncCdp(target.ws_url)

    def focus(self) -> None:
        return

    def describe(self) -> str:
        return (
            f"cdp-chatgpt pin={self.pinned_conversation_id} "
            f"target={self.pinned_target_id} {self.target.url}"
        )

    def close(self) -> None:
        self._cdp.close()

    def _assert_pin(self, href: str, current_id: str | None = None) -> None:
        if not self.require_conversation or not self.pinned_conversation_id:
            return
        cur = current_id if current_id is not None else extract_conversation_id(href or "")
        if cur != self.pinned_conversation_id:
            raise AdapterAmbiguity(
                pin_mismatch_message(
                    pinned=self.pinned_conversation_id,
                    current=cur,
                    href=href or "",
                )
            )

    def _page_state(self) -> dict:
        data = self._cdp.evaluate(_PAGE_STATE_JS)
        if not isinstance(data, dict):
            raise AdapterAmbiguity("ChatGPT page state returned non-object")
        href = str(data.get("href") or "")
        self._assert_pin(href, data.get("conversationId"))
        if self.require_conversation and not data.get("isConversation"):
            raise AdapterAmbiguity(f"Not on /c/ conversation: {href}")
        return data

    def is_generating(self) -> bool:
        return bool(self._page_state().get("streaming"))

    def list_user_turns(self) -> list[str]:
        self._page_state()
        data = self._cdp.evaluate(USER_TURNS_JS)
        if data is None:
            return []
        if not isinstance(data, list):
            raise AdapterAmbiguity(f"ChatGPT user-turns returned {type(data).__name__}")
        return [str(x).strip() for x in data if str(x).strip()]

    def copy_last_response(self) -> str:
        state = self._page_state()
        if state.get("streaming"):
            raise AdapterAmbiguity("ChatGPT still generating")
        time.sleep(self.settle_seconds * 0.4)
        state = self._page_state()
        if state.get("streaming"):
            raise AdapterAmbiguity("ChatGPT streaming during read")
        body = str(state.get("body") or "")
        users = parse_chatgpt_user_turns(body)
        assistants = parse_chatgpt_assistant_turns(body)

        if self._pending_outbound is not None:
            reply = correlate_assistant_to_outbound(users, assistants, self._pending_outbound)
            if not reply:
                raise AdapterAmbiguity(
                    "ChatGPT: refuse uncorrelated assistant turn — "
                    f"no reply paired to outbound {self._pending_outbound[:80]!r} "
                    f"(users={len(users)} assistants={len(assistants)})"
                )
            # stabilize
            time.sleep(0.4)
            state2 = self._page_state()
            if state2.get("streaming"):
                raise AdapterAmbiguity("ChatGPT streaming during correlated read")
            body2 = str(state2.get("body") or "")
            reply2 = correlate_assistant_to_outbound(
                parse_chatgpt_user_turns(body2),
                parse_chatgpt_assistant_turns(body2),
                self._pending_outbound,
            )
            if not reply2 or reply2 != reply:
                raise AdapterAmbiguity("ChatGPT: correlated reply unstable")
            self._last_raw = reply2
            return reply2

        if self._bootstrap_seed_allowed:
            last = last_chatgpt_assistant_turn(body)
            if not last:
                raise AdapterAmbiguity("ChatGPT: no assistant reply readable for bootstrap seed")
            if SEND_MARKER not in last:
                raise AdapterAmbiguity(
                    "ChatGPT: bootstrap seed refused — last assistant has no [[BRIDGE:SEND]] "
                    "(uncorrelated personal reply?)"
                )
            time.sleep(0.4)
            state2 = self._page_state()
            last2 = last_chatgpt_assistant_turn(str(state2.get("body") or ""))
            if last2 != last:
                raise AdapterAmbiguity("ChatGPT: seed reply unstable")
            self._bootstrap_seed_allowed = False
            self._last_raw = last2
            return last2

        raise AdapterAmbiguity(
            "ChatGPT: refuse uncorrelated last assistant — no pending outbound "
            "(bootstrap seed already consumed; send first or rebind)"
        )

    def read_composer_draft(self) -> str:
        state = self._page_state()
        if not state.get("hasComposer"):
            raise AdapterAmbiguity("ChatGPT composer not found — cannot verify drafts")
        return extract_composer_draft(state)

    def _raise_if_cancelled(self, cancel: Callable[[], bool] | None) -> None:
        if cancel and cancel():
            raise AdapterSendUncertain("ChatGPT send cancelled — outcome unknown; refuse retry")

    def _phase_cdp_budget(self, phase: str, timeout: float) -> float:
        """Per-phase CDP evaluate ceiling. Insert ≤30s; click_send ≤15s; else ≤2s."""
        # Live hello: insert≈18s; click_send blocked isolate past the old 2s cap.
        if phase == "insert":
            cap = 30.0
        elif phase == "click_send":
            cap = 15.0
        else:
            cap = 2.0
        return max(0.001, min(cap, float(timeout or 2.0)))

    def _evaluate_send_phase(
        self, expression: str, *, phase: str, cancel: Callable[[], bool] | None,
        timeout: float = 2.0,
    ) -> dict:
        self._raise_if_cancelled(cancel)
        budget = self._phase_cdp_budget(phase, timeout)
        try:
            result = self._cdp.evaluate(expression, await_promise=False, timeout=budget)
        except Exception as exc:
            # Empty TimeoutError / ConnectionError used to render as "refuse retry ()".
            detail = str(exc).strip() or type(exc).__name__
            raise AdapterSendUncertain(
                f"ChatGPT phase={phase}: CDP result lost "
                f"(budget={budget:.2f}s); refuse retry ({detail})"
            ) from exc
        self._raise_if_cancelled(cancel)
        if not isinstance(result, dict):
            raise AdapterSendUncertain(f"ChatGPT phase={phase}: invalid CDP result; refuse retry")
        if not result.get("ok"):
            reason = str(result.get("reason") or "unknown")
            if reason.startswith("conversation_mismatch"):
                detail = pin_mismatch_message(pinned=self.pinned_conversation_id or "",
                    current=result.get("id"), href=str(result.get("href") or ""))
            elif reason == "composer_draft":
                detail = "ChatGPT composer has user draft — refuse overwrite"
            else:
                detail = reason
            raise AdapterSendUncertain(f"ChatGPT phase={phase}: {detail}; refuse retry")
        return result

    def insert_composer_draft(
        self, text: str, *, cancel: Callable[[], bool] | None = None,
    ) -> str:
        """Insert exact text into the ChatGPT composer. Never clicks Send/Enter.

        Used by Auto Transfer GPT return only. Project Loop keeps paste_and_send.
        """
        from bridge import host_send_gate
        from bridge.adapters.chatgpt_send_js import normalize_composer_text

        host_send_gate.assert_granted_submit(text)
        self._raise_if_cancelled(cancel)
        if not isinstance(text, str) or not text.strip():
            raise AdapterAmbiguity("ChatGPT outbound text is empty")
        if not self.pinned_conversation_id:
            raise AdapterAmbiguity("ChatGPT draft insert requires an explicitly pinned /c/ conversation")
        lock = getattr(self, "_send_lock", None)
        if lock is None:
            lock = self._send_lock = threading.Lock()
        if not lock.acquire(blocking=False):
            raise AdapterAmbiguity("ChatGPT send already in progress; refuse concurrent send")
        try:
            with self._send_context():
                host_send_gate.assert_submit_open(text)
                pinned = self.pinned_conversation_id or ""
                token = secrets.token_hex(16)
                expected = normalize_composer_text(text)
                before = self._evaluate_send_phase(baseline_js(pinned), phase="baseline", cancel=cancel)
                self._assert_pin(str(before.get("href") or ""), before.get("id"))
                turns = before.get("turns")
                if (not isinstance(turns, list) or any(not isinstance(t, dict)
                    or not isinstance(t.get("id"), str) or not t["id"]
                    or not isinstance(t.get("text"), str) for t in turns)
                    or len({t["id"] for t in turns}) != len(turns)):
                    raise AdapterAmbiguity("ChatGPT baseline turn identities invalid")
                self._evaluate_send_phase(insert_js(text, pinned, token, turns), phase="insert", cancel=cancel)
                # Preserve exact whitespace: read_composer_draft is a legacy
                # conflict-check helper that collapses whitespace via normalize_turn.
                state = self._page_state()
                raw_draft = state.get('draft', state.get('composerDraft'))
                if not isinstance(raw_draft, str):
                    raise AdapterAmbiguity('ChatGPT composer draft returned non-text')
                draft = normalize_composer_text(raw_draft)
                if draft != expected:
                    raise AdapterSendUncertain(
                        "ChatGPT draft insert not confirmed; refuse retry "
                        f"(got {len(draft)} chars)"
                    )
                # Re-check pin after insert; never wait for a new user-turn ACK / Send.
                href = state.get('href')
                if not isinstance(href, str):
                    raise AdapterAmbiguity('ChatGPT draft page URL returned non-text')
                self._assert_pin(href, state.get('conversationId') or state.get('id')
                                 or extract_conversation_id(href))
                return draft
        finally:
            lock.release()

    def paste_and_send(
        self, text: str, *, cancel: Callable[[], bool] | None = None,
        send_button_timeout: float | None = None, ack_timeout: float | None = None,
        poll_interval: float | None = None,
        attachment: Path | None = None,
    ) -> None:
        from bridge import host_send_gate
        host_send_gate.assert_granted_submit(text)
        self._raise_if_cancelled(cancel)
        if not isinstance(text, str) or not text.strip():
            raise AdapterAmbiguity("ChatGPT outbound text is empty")
        if not self.pinned_conversation_id:
            raise AdapterAmbiguity("ChatGPT send requires an explicitly pinned /c/ conversation")
        btn_t = self.send_button_timeout if send_button_timeout is None else send_button_timeout
        ack_t = self.ack_timeout if ack_timeout is None else ack_timeout
        poll = self.send_poll_interval if poll_interval is None else poll_interval
        if any(not math.isfinite(x) or x <= 0 for x in (btn_t, ack_t, poll)) or max(btn_t,ack_t) > 30:
            raise ValueError("Send/ack timeouts must be positive and at most 30s; poll must be positive")
        lock = getattr(self, "_send_lock", None)
        if lock is None:
            lock = self._send_lock = threading.Lock()
        if not lock.acquire(blocking=False):
            raise AdapterAmbiguity("ChatGPT send already in progress; refuse concurrent send")
        try:
            # Context starts AFTER the nonblocking send lock: concurrent sends
            # must be refused immediately, never queued by background emulation.
            with self._send_context():
                self._send_phases(
                    text,
                    cancel=cancel,
                    btn_timeout=btn_t,
                    ack_timeout=ack_t,
                    poll=poll,
                    attachment=attachment,
                )
        finally:
            lock.release()

    def _send_context(self):
        return nullcontext()

    def _attach_file_before_insert(
        self,
        path: Path,
        *,
        cancel: Callable[[], bool] | None,
    ) -> None:
        from bridge.adapters.chatgpt_file_attach import (
            AmbiguousFileInput,
            AttachmentTimeout,
            CdpFileAttach,
            NoEligibleFileInput,
        )

        helper = CdpFileAttach(self._cdp)
        def guard():
            # Revalidate cancellation and pin before upload side effects, not just insert.
            self._evaluate_send_phase(baseline_js(self.pinned_conversation_id or ""),
                                      phase="baseline", cancel=cancel)
        try:
            helper.attach_via_file_chooser([Path(path)], chooser_timeout_s=10.0,
                                           guard=guard)
            helper.wait_attachment_ready(Path(path).name, timeout_s=45.0, cancel=cancel,
                                         expected_size=Path(path).stat().st_size)
        except (AmbiguousFileInput, NoEligibleFileInput) as exc:
            raise AdapterAmbiguity(f"ChatGPT TXT attach blocked: {exc}") from exc
        except AttachmentTimeout as exc:
            raise AdapterSendUncertain(
                f"ChatGPT TXT attach not confirmed; refuse retry ({exc})"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise AdapterSendUncertain(
                f"ChatGPT TXT attach phase={helper.last_phase} failed; refuse retry "
                f"({type(exc).__name__}: {exc})"
            ) from exc

    def _send_phases(
        self, text: str, *, cancel: Callable[[], bool] | None,
        btn_timeout: float, ack_timeout: float, poll: float,
        attachment: Path | None = None,
    ) -> None:
        from bridge import host_send_gate
        host_send_gate.assert_submit_open(text)
        pinned = self.pinned_conversation_id or ""
        token = secrets.token_hex(16)
        before = self._evaluate_send_phase(baseline_js(pinned), phase="baseline", cancel=cancel)
        self._assert_pin(str(before.get("href") or ""), before.get("id"))
        turns = before.get("turns")
        if (not isinstance(turns, list) or any(not isinstance(t, dict)
            or not isinstance(t.get("id"), str) or not t["id"]
            or not isinstance(t.get("text"), str) for t in turns)
            or len({t["id"] for t in turns}) != len(turns)):
            raise AdapterAmbiguity("ChatGPT baseline turn identities invalid")
        if attachment is not None:
            self._raise_if_cancelled(cancel)
            self._attach_file_before_insert(Path(attachment), cancel=cancel)
            self._raise_if_cancelled(cancel)
        self._evaluate_send_phase(insert_js(text,pinned,token,turns), phase="insert", cancel=cancel)
        deadline = time.monotonic() + btn_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AdapterSendUncertain("ChatGPT scoped Send not ready within deadline; refuse retry")
            ready = self._evaluate_send_phase(probe_send_js(text,pinned,token),
                phase="probe_send", cancel=cancel, timeout=remaining)
            if ready.get("ready"):
                break
            time.sleep(min(poll, max(0, deadline - time.monotonic())))
        # Exactly one submit evaluate; no retry, synthetic clicks, Enter or global fallback.
        clicked = self._evaluate_send_phase(click_send_js(text,pinned,token), phase="click_send", cancel=cancel)
        if not clicked.get("clicked"):
            raise AdapterSendUncertain("ChatGPT phase=click_send: submit not confirmed; refuse retry")
        deadline = time.monotonic() + ack_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AdapterSendUncertain("ChatGPT ack timeout: no confirmed new user turn; refuse retry")
            ack = self._evaluate_send_phase(ack_js(text,pinned,token,turns),
                phase="ack", cancel=cancel, timeout=remaining)
            if ack.get("confirmed"):
                if not ack.get("turnId") or ack["turnId"] in {t["id"] for t in turns}:
                    raise AdapterSendUncertain("ChatGPT ack identity is not new; refuse retry")
                self._assert_pin(str(ack.get("href") or ""), ack.get("id"))
                self._pending_outbound = text
                self._bootstrap_seed_allowed = False
                return
            time.sleep(min(poll, max(0, deadline - time.monotonic())))
