"""ChatGPT adapter via Chrome CDP — no OS focus/mouse/keys."""

from __future__ import annotations

import json
import time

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
from bridge.adapters.chatgpt_turns import (
    USER_TURNS_JS,
    last_chatgpt_assistant_turn,
    parse_chatgpt_assistant_turns,
    parse_chatgpt_user_turns,
)
from bridge.cdp.client import SyncCdp
from bridge.cdp.discover import ChatTarget
from bridge.cdp.errors import is_promise_collected_error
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

# Sync IIFE — no page Promise/await (CDP awaitPromise → -32000 Promise was collected
# often AFTER click already ran). Post-click settle is Python time.sleep.
_SEND_JS_TMPL = """
(() => {{
  const text = {text};
  const pinned = {pinned};
  const convId = () => {{
    const m = (location.href || '').match(/\\/c\\/([a-zA-Z0-9_-]+)/i);
    return m ? m[1] : '';
  }};
  if (pinned && convId() !== pinned) {{
    return {{ ok: false, reason: 'conversation_mismatch', href: location.href, id: convId(), pinned }};
  }}
  const candidates = [...document.querySelectorAll(
    '#prompt-textarea, [data-testid="prompt-textarea"], #mobile-composer-prompt, [contenteditable="true"][role="textbox"], textarea'
  )].filter(el => el.offsetWidth || el.offsetHeight);
  candidates.sort((a, b) => {{
    const score = (el) => {{
      const a = (el.getAttribute('aria-label') || '').toLowerCase();
      return (/спросить|chatgpt|message|chat/.test(a) ? 10 : 0) + (el.tagName === 'TEXTAREA' ? 1 : 2);
    }};
    return score(b) - score(a);
  }});
  const el = candidates[0];
  if (!el) return {{ ok: false, reason: 'no composer' }};
  const draft = ((el.innerText || el.value || '') + '').trim();
  if (draft) {{
    return {{ ok: false, reason: 'composer_draft', draft: draft.slice(0, 120) }};
  }}
  if (pinned && convId() !== pinned) {{
    return {{ ok: false, reason: 'conversation_mismatch_before_mutate', href: location.href, id: convId(), pinned }};
  }}
  try {{ el.focus({{ preventScroll: true }}); }} catch (e) {{ try {{ el.focus(); }} catch (e2) {{}} }}
  if (el.tagName === 'TEXTAREA') {{
    const desc = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value');
    if (desc && desc.set) desc.set.call(el, text); else el.value = text;
    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  }} else {{
    document.execCommand('selectAll', false, null);
    const ok = document.execCommand('insertText', false, text);
    if (!ok) {{
      el.textContent = text;
      el.dispatchEvent(new InputEvent('input', {{ bubbles: true, data: text, inputType: 'insertText' }}));
    }}
  }}
  const filled = (el.innerText || el.value || '').trim();
  if (filled.length < 2) return {{ ok: false, reason: 'insert failed', left: filled }};

  if (pinned && convId() !== pinned) {{
    return {{ ok: false, reason: 'conversation_mismatch_before_click', href: location.href, id: convId(), pinned }};
  }}

  const isSend = (b) => {{
    const a = (b.getAttribute('aria-label') || '').trim();
    return a === 'Отправить' || a === 'Send' || a === 'Send message';
  }};
  let root = el.parentElement;
  let btn = null;
  for (let i = 0; i < 8 && root && !btn; i++) {{
    btn = [...root.querySelectorAll('button, [role="button"]')].find(isSend) || null;
    root = root.parentElement;
  }}
  if (!btn) btn = [...document.querySelectorAll('button, [role="button"]')].find(isSend) || null;
  if (!btn) return {{ ok: false, reason: 'no Отправить/Send button after insert' }};
  if (btn.disabled || btn.getAttribute('aria-disabled') === 'true') {{
    return {{ ok: false, reason: 'send disabled' }};
  }}
  if (pinned && convId() !== pinned) {{
    return {{ ok: false, reason: 'conversation_mismatch_before_click', href: location.href, id: convId(), pinned }};
  }}
  const fire = (type) => btn.dispatchEvent(new MouseEvent(type, {{ bubbles: true, cancelable: true, view: window, buttons: 1 }}));
  fire('pointerdown'); fire('mousedown'); fire('pointerup'); fire('mouseup'); fire('click');
  btn.click();
  const href = location.href;
  const left = (el.innerText || el.value || '').trim();
  return {{
    ok: true,
    method: 'Отправить',
    href,
    left: left.slice(0, 40),
    id: convId(),
    clicked: true
  }};
}})()
"""


class ChatGPTCdpAdapter(AgentAdapter):
    def __init__(
        self,
        target: ChatTarget,
        *,
        settle_seconds: float = 2.0,
        require_conversation: bool = True,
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

    def paste_and_send(self, text: str) -> None:
        state = self._page_state()
        if state.get("streaming"):
            raise AdapterAmbiguity("ChatGPT busy — refuse send")
        draft = extract_composer_draft(state)
        if draft:
            raise AdapterAmbiguity("ChatGPT composer has user draft — refuse overwrite")
        pinned = self.pinned_conversation_id or ""
        js = _SEND_JS_TMPL.format(text=json.dumps(text), pinned=json.dumps(pinned))
        try:
            result = self._cdp.evaluate(js, await_promise=False, timeout=60.0)
        except Exception as exc:  # noqa: BLE001
            if is_promise_collected_error(exc):
                raise AdapterSendUncertain(
                    "ChatGPT CDP Promise was collected during send — "
                    "click may have already fired; refuse retry "
                    f"({exc})"
                ) from exc
            raise AdapterSendUncertain(
                f"ChatGPT CDP send evaluate failed — may have fired; refuse retry ({exc})"
            ) from exc
        if not isinstance(result, dict):
            raise AdapterAmbiguity(f"ChatGPT send failed: {result!r}")
        reason = str(result.get("reason") or "")
        if reason.startswith("conversation_mismatch"):
            raise AdapterAmbiguity(
                pin_mismatch_message(
                    pinned=pinned,
                    current=result.get("id"),
                    href=str(result.get("href") or ""),
                )
            )
        if reason == "composer_draft":
            raise AdapterAmbiguity(
                "ChatGPT composer has user draft — refuse overwrite "
                f"(draft={str(result.get('draft') or '')[:80]!r})"
            )
        if result.get("ok"):
            # final pin check from send result
            self._assert_pin(str(result.get("href") or ""), result.get("id"))
            self._pending_outbound = text
            self._bootstrap_seed_allowed = False
            # Settle in Python (was page await 2.5s — source of Promise was collected).
            time.sleep(0.8)
            return
        # No blind CDP click fallback — that could hit the wrong chat/composer.
        raise AdapterAmbiguity(f"ChatGPT send failed: {result!r}")
