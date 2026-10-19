"""ChatGPT adapter via Chrome CDP — no OS focus/mouse/keys."""

from __future__ import annotations

import json
import time

from bridge.adapters.base import AdapterAmbiguity, AgentAdapter, AgentRole
from bridge.adapters.chatgpt_turns import USER_TURNS_JS
from bridge.cdp.client import SyncCdp
from bridge.cdp.discover import ChatTarget


_READ_JS = r"""
(() => {
  const body = (document.body && document.body.innerText) || '';
  const parts = body.split(/\n(?=Вы сказали:|You said:|ChatGPT сказал:|ChatGPT said:)/);
  const assistants = [];
  for (const p of parts) {
    if (/^(ChatGPT сказал:|ChatGPT said:)/.test(p.trim())) {
      let t = p.replace(/^(ChatGPT сказал:|ChatGPT said:)\s*/i, '').trim();
      // drop trailing UI chrome if glued
      t = t.split(/\nПерейти к контенту/)[0]
           .split(/\nНравится стиль/)[0]
           .split(/\nChatGPT может допускать/)[0]
           .split(/\nВаш ответ готов/)[0]
           .trim();
      if (t) assistants.push(t);
    }
  }
  const nodes = [...document.querySelectorAll(
    '[data-message-author-role="assistant"], [data-turn="assistant"]'
  )];
  for (const el of nodes) {
    const t = (el.innerText || '').trim();
    if (t && !assistants.includes(t)) assistants.push(t);
  }
  const last = assistants.length ? assistants[assistants.length - 1] : '';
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
  return {
    href: location.href,
    title: document.title,
    count: assistants.length,
    last,
    lastLen: last.length,
    streaming,
    hasComposer: composers.length > 0,
    isConversation: /\/c\//.test(location.href)
  };
})()
"""

_SEND_JS_TMPL = """
(async () => {{
  const text = {text};
  const candidates = [...document.querySelectorAll(
    '#prompt-textarea, [data-testid="prompt-textarea"], #mobile-composer-prompt, [contenteditable="true"][role="textbox"], textarea'
  )].filter(el => el.offsetWidth || el.offsetHeight);
  // Prefer aria containing ChatGPT / Спросить
  candidates.sort((a, b) => {{
    const score = (el) => {{
      const a = (el.getAttribute('aria-label') || '').toLowerCase();
      return (/спросить|chatgpt|message|chat/.test(a) ? 10 : 0) + (el.tagName === 'TEXTAREA' ? 1 : 2);
    }};
    return score(b) - score(a);
  }});
  const el = candidates[0];
  if (!el) return {{ ok: false, reason: 'no composer' }};
  // Prefer not to focus if already editable; focus may activate Chrome window on Windows.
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
  await new Promise(r => setTimeout(r, 500));
  const filled = (el.innerText || el.value || '').trim();
  if (filled.length < 2) return {{ ok: false, reason: 'insert failed', left: filled }};

  const isSend = (b) => {{
    const a = (b.getAttribute('aria-label') || '').trim();
    return a === 'Отправить' || a === 'Send' || a === 'Send message';
  }};
  // Prefer send button near the composer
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
  const fire = (type) => btn.dispatchEvent(new MouseEvent(type, {{ bubbles: true, cancelable: true, view: window, buttons: 1 }}));
  fire('pointerdown'); fire('mousedown'); fire('pointerup'); fire('mouseup'); fire('click');
  btn.click();
  await new Promise(r => setTimeout(r, 2500));
  const href = location.href;
  const left = (el.innerText || el.value || '').trim();
  const streaming = !!document.querySelector('.result-streaming, button[data-testid="stop-button"]')
    || [...document.querySelectorAll('button')].some(bb => /stop|останов/i.test(bb.getAttribute('aria-label') || ''));
  if ((href.indexOf('/c/') >= 0) || streaming || left.length < Math.max(2, filled.length / 2)) {{
    return {{ ok: true, method: 'Отправить', href, left: left.slice(0, 40) }};
  }}
  return {{ ok: false, reason: 'clicked send but no navigation/stream', href, left: left.slice(0, 80) }};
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
        self.target = target
        self.role = AgentRole.CHATGPT
        self.name = f"ChatGPT:{target.title[:40]}"
        self.settle_seconds = settle_seconds
        self.require_conversation = require_conversation
        self._cdp = SyncCdp(target.ws_url)
        self._last_raw = ""

    def rebind(self, target: ChatTarget) -> None:
        self._cdp.close()
        self.target = target
        self.name = f"ChatGPT:{target.title[:40]}"
        self.require_conversation = True
        self._cdp = SyncCdp(target.ws_url)

    def focus(self) -> None:
        # Background bridge: never activate the browser window.
        return

    def describe(self) -> str:
        return f"cdp-chatgpt {self.target.url}"

    def close(self) -> None:
        self._cdp.close()

    def _snap(self) -> dict:
        data = self._cdp.evaluate(_READ_JS)
        if not isinstance(data, dict):
            raise AdapterAmbiguity("ChatGPT read returned non-object")
        if self.require_conversation and not data.get("isConversation"):
            raise AdapterAmbiguity(f"Not on /c/ conversation: {data.get('href')}")
        return data

    def is_generating(self) -> bool:
        return bool(self._snap().get("streaming"))

    def list_user_turns(self) -> list[str]:
        """User messages via body labels (attrs often empty on current ChatGPT)."""
        data = self._cdp.evaluate(USER_TURNS_JS)
        if data is None:
            return []
        if not isinstance(data, list):
            raise AdapterAmbiguity(f"ChatGPT user-turns returned {type(data).__name__}")
        return [str(x).strip() for x in data if str(x).strip()]

    def copy_last_response(self) -> str:
        if self.is_generating():
            raise AdapterAmbiguity("ChatGPT still generating")
        time.sleep(self.settle_seconds * 0.4)
        a = self._snap()
        time.sleep(0.6)
        b = self._snap()
        if a.get("streaming") or b.get("streaming"):
            raise AdapterAmbiguity("ChatGPT streaming during read")
        last_a = (a.get("last") or "").strip()
        last_b = (b.get("last") or "").strip()
        if not last_b:
            raise AdapterAmbiguity("ChatGPT: no assistant reply readable")
        if last_a != last_b:
            raise AdapterAmbiguity("ChatGPT: reply text unstable")
        self._last_raw = last_b
        return last_b

    def paste_and_send(self, text: str) -> None:
        try:
            busy = self.is_generating()
        except AdapterAmbiguity:
            busy = False
        if busy:
            raise AdapterAmbiguity("ChatGPT busy — refuse send")
        js = _SEND_JS_TMPL.format(text=json.dumps(text))
        try:
            result = self._cdp.evaluate(js, timeout=60.0)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "reason": f"evaluate error: {exc!r}"}
        if isinstance(result, dict) and result.get("ok"):
            time.sleep(0.4)
            return
        # Fallback: CDP mouse click on Отправить / Send (still no OS cursor)
        for label in ("Отправить", "Send", "Send message"):
            try:
                if self._cdp.click_aria_label(label):
                    time.sleep(2.0)
                    snap = self._snap()
                    href = (snap.get("href") if isinstance(snap, dict) else "") or ""
                    if "/c/" in href or snap.get("streaming"):
                        return
            except Exception:
                continue
        raise AdapterAmbiguity(f"ChatGPT send failed: {result!r}")
