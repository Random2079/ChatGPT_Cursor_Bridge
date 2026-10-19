"""Cursor Agents adapter via Electron CDP — no OS focus/mouse/keys."""

from __future__ import annotations

import json
import hashlib
import time

from bridge.adapters.base import AdapterAmbiguity, AgentAdapter, AgentRole
from bridge.adapters.cursor_snap import snap_busy_from_visible_stops
from bridge.cdp.client import SyncCdp
from bridge.cdp.discover import ChatTarget


_READ_JS = r"""
(() => {
  const isVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 1 && r.height < 1) return false;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) === 0) return false;
    return true;
  };
  const isStopBtn = (b) => {
    const a = (b.getAttribute('aria-label') || '').trim();
    return /^stop/i.test(a) && /generat|ctrl/i.test(a);
  };
  const visibleStops = [...document.querySelectorAll('button')].filter(b => isStopBtn(b) && isVisible(b));
  const streaming = visibleStops.length > 0;
  const busyReason = streaming ? 'visible_stop' : '';

  const prompt = [...document.querySelectorAll('[aria-label="Prompt"]')]
    .find(el => !(el.className || '').includes('readonly') && (el.offsetWidth || el.offsetHeight));
  const promptText = prompt ? (prompt.innerText || prompt.value || '').trim() : '';

  const inPrompt = (el) => {
    if (!prompt || !el) return false;
    return el === prompt || prompt.contains(el) || el.contains(prompt);
  };

  const blocks = [];
  const pushEl = (el, src) => {
    if (!el || inPrompt(el)) return;
    let t = (el.innerText || '').trim();
    if (t.length < 2 || t === promptText) return;
    if (/^\[aria-label="Prompt"\]/i.test(t)) return;
    blocks.push({ text: t, src, len: t.length, order: blocks.length });
  };

  let candidates = [...document.querySelectorAll('[data-message-role="assistant"], [data-role="assistant"]')];
  if (!candidates.length) candidates = [...document.querySelectorAll('.agent-transcript-row-markdown')];
  if (!candidates.length) candidates = [...document.querySelectorAll('.anysphere-markdown-container-root')];
  candidates.filter(el => !candidates.some(parent => parent !== el && parent.contains(el))).forEach(el => {
    if (!isVisible(el)) return;
    if (el.closest('[data-message-role="user"], [data-role="user"]')) return;
    pushEl(el, 'markdown');
  });

  let last = '';
  if (blocks.length) {
    last = blocks[blocks.length - 1].text;
  }
  last = last.split(/\nNew Chat\n/)[0].trim();

  return {
    title: document.title,
    streaming,
    busyReason,
    visibleStopCount: visibleStops.length,
    hasPrompt: !!prompt,
    blockCount: blocks.length,
    last,
    lastLen: last.length,
    sendNow: !!document.querySelector('button[aria-label="Send Now"]')
  };
})()
"""

_SEND_JS_TMPL = """
(async () => {{
  const text = {text};
  // Dismiss light onboarding if present
  const skip = document.querySelector('button[aria-label*="Skip"]');
  if (skip) {{ skip.click(); await new Promise(r => setTimeout(r, 400)); }}

  const prompt = [...document.querySelectorAll('[aria-label="Prompt"]')]
    .find(el => !(el.className || '').includes('readonly') && (el.offsetWidth || el.offsetHeight));
  if (!prompt) return {{ ok: false, reason: 'no editable Prompt' }};
  prompt.focus();
  document.execCommand('selectAll', false, null);
  let inserted = document.execCommand('insertText', false, text);
  if (!inserted) {{
    if (prompt.tagName === 'TEXTAREA') {{
      const desc = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value');
      if (desc && desc.set) desc.set.call(prompt, text); else prompt.value = text;
      prompt.dispatchEvent(new Event('input', {{ bubbles: true }}));
      inserted = true;
    }} else {{
      prompt.textContent = text;
      prompt.dispatchEvent(new InputEvent('input', {{ bubbles: true, data: text, inputType: 'insertText' }}));
      inserted = true;
    }}
  }}
  await new Promise(r => setTimeout(r, 500));
  let send = document.querySelector('button[aria-label="Send Now"]')
    || [...document.querySelectorAll('button')].find(b => {{
      const a = (b.getAttribute('aria-label') || '').toLowerCase();
      return a === 'send' || a.startsWith('send ') || a.includes('send now');
    }});
  if (send && !send.disabled) {{
    send.click();
    return {{ ok: true, method: 'send-button', aria: send.getAttribute('aria-label'), inserted }};
  }}
  // DOM Enter (not OS) as fallback for Agents composer
  prompt.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', which: 13, keyCode: 13, bubbles: true, cancelable: true }}));
  prompt.dispatchEvent(new KeyboardEvent('keyup', {{ key: 'Enter', code: 'Enter', which: 13, keyCode: 13, bubbles: true, cancelable: true }}));
  await new Promise(r => setTimeout(r, 400));
  send = document.querySelector('button[aria-label="Send Now"]');
  if (send && !send.disabled) {{
    send.click();
    return {{ ok: true, method: 'send-after-enter', inserted }};
  }}
  return {{
    ok: false,
    reason: 'no Send Now after insert',
    inserted,
    promptText: (prompt.innerText || '').slice(0, 80),
    sampleArias: [...document.querySelectorAll('button')].map(b => b.getAttribute('aria-label')).filter(Boolean).slice(0, 25)
  }};
}})()
"""

_NEW_AGENT_JS = r"""
(() => {
  const skip = document.querySelector('button[aria-label*="Skip"]');
  if (skip) skip.click();
  const btn = [...document.querySelectorAll('button')].find(b => (b.getAttribute('aria-label') || '') === 'New Agent');
  if (!btn) return { ok: false, reason: 'no New Agent button' };
  btn.click();
  return { ok: true };
})()
"""


class CursorCdpAdapter(AgentAdapter):
    def __init__(self, target: ChatTarget, *, settle_seconds: float = 2.0) -> None:
        self.target = target
        self.role = AgentRole.CURSOR
        self.name = f"Cursor:{target.title[:40]}"
        self.settle_seconds = settle_seconds
        self._cdp = SyncCdp(target.ws_url)
        self._last_raw = ""
        self._last_snap: dict = {}

    def focus(self) -> None:
        return

    def describe(self) -> str:
        return f"cdp-cursor {self.target.title}"

    def close(self) -> None:
        self._cdp.close()

    def open_new_agent(self) -> None:
        result = self._cdp.evaluate(_NEW_AGENT_JS)
        if not isinstance(result, dict) or not result.get("ok"):
            raise AdapterAmbiguity(f"Cursor New Agent failed: {result}")
        time.sleep(1.2)

    def _snap(self) -> dict:
        data = self._cdp.evaluate(_READ_JS)
        if not isinstance(data, dict):
            raise AdapterAmbiguity("Cursor read returned non-object")
        self._last_snap = data
        return data

    def idle_evidence(self) -> dict:
        snap = self._last_snap if self._last_snap else self._snap()
        last = (snap.get("last") or "").strip()
        preview = last[:120].replace("\n", " ")
        return {
            "busy": snap_busy_from_visible_stops(snap),
            "busy_reason": snap.get("busyReason") or "",
            "visible_stop_count": int(snap.get("visibleStopCount") or 0),
            "response_len": int(snap.get("lastLen") or 0),
            "has_prompt": bool(snap.get("hasPrompt")),
            "last_preview": preview,
            "response_fingerprint": hashlib.sha256(last.encode()).hexdigest(),
            "completion_hint": last.endswith(('[[BRIDGE:SEND]]', '[[BRIDGE:STOP]]')) or last == 'BRIDGE_READY',
        }

    def is_generating(self) -> bool:
        snap = self._snap()
        return snap_busy_from_visible_stops(snap)

    def copy_last_response(self) -> str:
        if self.is_generating():
            raise AdapterAmbiguity("Cursor still generating")
        time.sleep(self.settle_seconds * 0.4)
        a = self._snap()
        time.sleep(0.7)
        b = self._snap()
        if a.get("streaming") or b.get("streaming"):
            raise AdapterAmbiguity("Cursor streaming during read")
        last_a = (a.get("last") or "").strip()
        last_b = (b.get("last") or "").strip()
        if not last_b:
            raise AdapterAmbiguity("Cursor: no assistant reply readable")
        if last_a != last_b:
            raise AdapterAmbiguity("Cursor: reply text unstable")
        self._last_raw = last_b
        return last_b

    def paste_and_send(self, text: str) -> None:
        if self.is_generating():
            raise AdapterAmbiguity("Cursor busy — refuse send")
        # Prefix so agent knows this is bridge test traffic, not a work task
        js = _SEND_JS_TMPL.format(text=json.dumps(text))
        result = self._cdp.evaluate(js)
        if not isinstance(result, dict) or not result.get("ok"):
            raise AdapterAmbiguity(f"Cursor send failed: {result}")
        time.sleep(0.4)
