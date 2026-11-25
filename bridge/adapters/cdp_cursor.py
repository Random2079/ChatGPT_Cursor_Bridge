"""Cursor Agents adapter via Electron CDP — no OS focus/mouse/keys."""

from __future__ import annotations

import json
import hashlib
import time

from bridge.adapters.base import (
    AdapterAmbiguity,
    AdapterSendUncertain,
    AgentAdapter,
    AgentRole,
)
from bridge.adapters.cursor_snap import snap_busy_from_visible_stops
from bridge.cdp.client import SyncCdp
from bridge.cdp.discover import ChatTarget
from bridge.cdp.errors import CdpProtocolError, is_promise_collected_error


_READ_JS = r"""
(() => {
  // Truly on-screen and painted — walk ancestors (stale/hidden Stop often has a box but parent is hidden).
  const isVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    if (typeof el.checkVisibility === 'function') {
      try {
        if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
      } catch (e) { /* fall through */ }
    }
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const st = getComputedStyle(cur);
      if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0) return false;
      if (cur.getAttribute('aria-hidden') === 'true' || cur.hasAttribute('inert')) return false;
      if (cur === el) {
        const r = cur.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) return false;
        const vh = window.innerHeight || document.documentElement.clientHeight || 0;
        const vw = window.innerWidth || document.documentElement.clientWidth || 0;
        if (r.bottom <= 0 || r.right <= 0 || r.top >= vh || r.left >= vw) return false;
      }
      cur = cur.parentElement;
    }
    return true;
  };

  // Real generation stop only: must live in the composer submit area of the active shell.
  // Ignore human-message "Stop Ctrl+…" action slots (linger after reply → false BUSY).
  const inComposerSubmit = (b) =>
    !!b.closest('.ui-prompt-input, .agent-prompt-input-root, .ui-prompt-input-submit-button');
  const isActiveGenerationStop = (b) => {
    if (!b || b.disabled || b.getAttribute('aria-disabled') === 'true') return false;
    const a = (b.getAttribute('aria-label') || '').trim();
    if (!a) return false;
    if (b.closest('.human-message-action-slot, .composer-human-message, .human-message-with-todos-wrapper')) {
      return false;
    }
    if (!inComposerSubmit(b)) return false;
    if (/^stop generation$/i.test(a) || /^stop streaming$/i.test(a)) return true;
    // e.g. "Stop Ctrl+Shift+⌫" on the submit control while generating
    if (/^stop\b/i.test(a) && /ctrl|generat|stream/i.test(a)) return true;
    return false;
  };

  const prompt = [...document.querySelectorAll('[aria-label="Prompt"]')]
    .find(el => !(el.className || '').includes('readonly') && isVisible(el));
  // Scope Stop to the active conversation shell that owns the visible Prompt (not other agent tabs).
  const activeShell = prompt
    ? (prompt.closest('.agent-panel-conversation-shell')
      || prompt.closest('.agent-panel')
      || prompt.closest('[class*="agent-panel"]')
      || document.body)
    : document.body;

  const stopCandidates = [...document.querySelectorAll('button')].filter(isActiveGenerationStop);
  const visibleStops = stopCandidates.filter(b => isVisible(b) && activeShell.contains(b));
  const streaming = visibleStops.length > 0;
  const busyReason = streaming ? 'visible_stop' : '';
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
    sendNow: !!document.querySelector('button[aria-label="Send Now"]'),
    promptDraft: promptText
  };
})()
"""

# Sync IIFEs only — no async/await/Promise.
# CDP awaitPromise + page Promise → Chrome -32000 "Promise was collected"
# (often AFTER send.click already ran). Python sleeps between insert and click.
#
# Cursor Agents Prompt is often ProseMirror: after insertText the node may remount and
# innerText can gain ZWSP/NBSP/trailing newlines. Blind `.trim()` equality then false-fires
# composer_changed_before_click while the visible payload is still ours (live-r2).

CURSOR_RECIPIENTS_JS = r"""
  const cursorRecipients = () => {
    const shell = '.agent-panel-conversation-shell[data-glass-agent-id]';
    const prompt = '[aria-label="Prompt"]';
    const editorId = 'data-sidebar-file-drop-editor-agent-id';
    const visible = el => {
      if (!el.getClientRects().length) return false;
      for (let n = el; n; n = n.parentElement) {
        const s = getComputedStyle(n);
        if (n.hidden || n.matches('[data-keep-alive-hidden],[inert],[aria-hidden="true"]') ||
            s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
      }
      return true;
    };
    const side = '[data-chat-surface="side"],[data-chat-type="side"],[data-testid="side-chat"],[aria-label="Side Chat"],.side-chat,.sidechat';
    const owners = [];
    for (const root of document.querySelectorAll(shell + ',.agent-panel')) {
      if (!visible(root) || root.closest(side)) continue;
      const prompts = [...root.querySelectorAll(prompt)];
      let pin;
      if (root.matches(shell)) {
        pin = root.getAttribute('data-glass-agent-id');
        if (prompts.some(e => e.hasAttribute(editorId) && e.getAttribute(editorId) !== pin)) continue;
      } else {
        if (root.closest(shell) || root.querySelector(shell + ',.agent-panel') || prompts.length !== 1) continue;
        const e = prompts[0];
        if (!visible(e) || !e.isContentEditable) continue;
        pin = e.getAttribute(editorId);
      }
      if (pin && pin !== 'empty-state-draft') owners.push({pin,root});
    }
    return owners;
  };
"""

# Doubled {{ }} so INSERT .format(text=...) is safe; CLICK uses plain concat (no format).
_CURSOR_COMPOSER_HELPERS_FMT = r"""
  const cursorPromptPin = null;
""" + CURSOR_RECIPIENTS_JS.replace('{', '{{').replace('}', '}}') + r"""
  const cursorPanels = () => cursorRecipients().filter(owner=>owner.pin===cursorPromptPin).map(owner=>owner.root);
  // Owning chat resolved by identity (pin) alone, side chats excluded. Used ONLY by the
  // send path (insert+click), where cursorPromptPin is the chosen target. Unlike
  // cursorRecipients() (selection/listing), this does NOT require the panel to be the
  // foreground/visible tab: Cursor hides non-active agent panels, but a backgrounded
  // panel is still the right chat. It still refuses on 0 or >1 shells — never falls back
  // to document or another composer. Selection logic keeps its visibility filter intact.
  const cursorOwnShells = () => {{
    // Parallels cursorRecipients() shell discovery (both panel shapes, side excluded,
    // editor-mismatch + empty-state-draft guards) but WITHOUT the two visible() checks,
    // then narrows to the target pin. This is the only relaxation: identity + uniqueness
    // + side exclusion are all preserved.
    const shellSel='.agent-panel-conversation-shell[data-glass-agent-id]';
    const promptSel='[aria-label="Prompt"]';
    const editorId='data-sidebar-file-drop-editor-agent-id';
    const sideSel='[data-chat-surface="side"],[data-chat-type="side"],[data-testid="side-chat"],[aria-label="Side Chat"],.side-chat,.sidechat';
    const out=[];
    for (const root of document.querySelectorAll(shellSel+',.agent-panel')) {{
      if (root.closest(sideSel)) continue;
      const prompts=[...root.querySelectorAll(promptSel)];
      let pin;
      if (root.matches(shellSel)) {{
        pin=root.getAttribute('data-glass-agent-id');
        if (prompts.some(e=>e.hasAttribute(editorId) && e.getAttribute(editorId)!==pin)) continue;
      }} else {{
        if (root.closest(shellSel) || root.querySelector(shellSel+',.agent-panel') || prompts.length!==1) continue;
        const e=prompts[0];
        if (!e.isContentEditable) continue;
        pin=e.getAttribute(editorId);
      }}
      if (pin && pin!=='empty-state-draft' && pin===cursorPromptPin) out.push(root);
    }}
    return out;
  }};
  const cursorPromptRoot = () => {{
    if(cursorPromptPin===null)return document;
    const shells=cursorOwnShells();
    return shells.length===1?shells[0]:null;
  }};
  const normalizeComposerText = (s) => String(s || '')
    .replace(/\uFEFF/g, '')
    .replace(/[\u200B\u200C\u200D\u2060]/g, '')
    .replace(/\u00A0/g, ' ')
    .replace(/\r\n/g, '\n')
    .trim();
  const readPromptText = (el) => {{
    if (!el) return '';
    if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') return String(el.value || '');
    if (String(el.className || '').split(/\s+/).includes('ProseMirror')) {{
      // innerText reflects CSS paragraph spacing, not the editor document.
      // Preserve every real paragraph/hard break; never collapse whitespace to match.
      const readInline = (node) => {{
        if (node.nodeType === 3) return node.nodeValue || '';
        if (node.nodeType !== 1) throw new Error('cursor_composer_structure_unverified');
        if (node.tagName === 'BR') return node.classList.contains('ProseMirror-trailingBreak') ? '' : '\n';
        if (!['SPAN','STRONG','B','EM','I','U','S','CODE','A','MARK'].includes(node.tagName)
            || node.getAttribute('contenteditable') === 'false') throw new Error('cursor_composer_structure_unverified');
        return [...node.childNodes].map(readInline).join('');
      }};
      const blocks = [...el.childNodes];
      // The adapter's plain-text fallback may briefly contain text nodes only.
      if (blocks.every(n => n.nodeType === 3)) return blocks.map(readInline).join('');
      if (blocks.some(n => n.nodeType !== 1 || n.tagName !== 'P')) throw new Error('cursor_composer_structure_unverified');
      return blocks.map(p => [...p.childNodes].map(readInline).join('')).join('\n');
    }}
    return String(el.innerText != null ? el.innerText : (el.textContent || ''));
  }};
  const editablePrompts = () => {{
    const root = cursorPromptRoot();
    if (!root) return [];
    // Pinned send targets a specific shell already resolved by identity, so visibility
    // (offset size / keep-alive-hidden) is not required — the backgrounded chat is still
    // the right one. Document scope (pin null) keeps the visibility guard.
    const bg = cursorPromptPin !== null;
    return [...root.querySelectorAll('[aria-label="Prompt"]')]
      .filter(el => !(String(el.className || '').includes('readonly'))
        && (bg || (!el.closest?.('[data-keep-alive-hidden]') && (el.offsetWidth || el.offsetHeight))));
  }};
"""

_CURSOR_COMPOSER_HELPERS = (
    _CURSOR_COMPOSER_HELPERS_FMT.replace("{{", "{").replace("}}", "}")
)

_INSERT_JS_TMPL = """
(() => {{
""" + _CURSOR_COMPOSER_HELPERS_FMT + """
  const text = {text};
  if (cursorPromptPin !== null) {{
    const shells = cursorOwnShells();
    if (shells.length !== 1) return {{ ok: false, reason: shells.length ? 'panel_ambiguous' : 'panel_not_found' }};
  }}
  const prompts = editablePrompts();
  if (!prompts.length) return {{ ok: false, reason: 'no editable Prompt' }};
  // Prefer an empty Prompt; if every editable Prompt has text, refuse (draft).
  const prompt = prompts.find(el => !normalizeComposerText(readPromptText(el)));
  if (!prompt) {{
    const draft = normalizeComposerText(readPromptText(prompts[0]));
    return {{ ok: false, reason: 'composer_draft', draft: draft.slice(0, 120) }};
  }}
  const existing = normalizeComposerText(readPromptText(prompt));
  if (existing) {{
    return {{ ok: false, reason: 'composer_draft', draft: existing.slice(0, 120) }};
  }}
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
  const promptText = readPromptText(prompt).slice(0, 120);
  const sendNow = !!cursorPromptRoot().querySelector('button[aria-label="Send Now"]');
  return {{ ok: true, phase: 'insert', inserted, promptText, sendNow }};
}})()
"""

_CLICK_SEND_JS = r"""
(() => {
""" + _CURSOR_COMPOSER_HELPERS + r"""
  const expected = null; // Filled by paste_and_send; never infer ownership from an old draft.
  if (expected === null) {
    return { ok: false, reason: 'composer_changed_before_click', clicked: false, detail: 'missing_expected' };
  }
  const want = normalizeComposerText(expected);
  // Resolve the owning chat by identity (pin) and exact outbound text. A backgrounded
  // Cursor agent panel is still the right chat; the click must NOT require foreground
  // visibility (Cursor hides, and later evicts, non-active agent panels). It must still
  // refuse any other pin, any side chat, the whole document, and a panel that Cursor has
  // unmounted from the DOM entirely — never falling back to another composer.
  let root;
  if (cursorPromptPin === null) {
    root = document; // legacy/test document scope (no pin supplied)
  } else {
    const shells = cursorOwnShells();
    if (!shells.length) {
      return { ok: false, reason: 'panel_absent_from_dom', clicked: false };
    }
    if (shells.length > 1) {
      return { ok: false, reason: 'ambiguous_panel_before_click', clicked: false, count: shells.length };
    }
    root = shells[0];
  }
  // Prefer the Prompt that still holds our outbound (node remount / Prompt order churn).
  const prompts = [...root.querySelectorAll('[aria-label="Prompt"]')]
    .filter(el => !(String(el.className || '').includes('readonly')));
  const matching = prompts.filter(el => normalizeComposerText(readPromptText(el)) === want);
  if (matching.length > 1) {
    return { ok: false, reason: 'ambiguous_prompt_before_click', clicked: false, count: matching.length };
  }
  const currentPrompt = matching[0] || null;
  if (!currentPrompt) {
    const samples = prompts.map(el => normalizeComposerText(readPromptText(el)).slice(0, 80));
    return {
      ok: false,
      reason: 'composer_changed_before_click',
      clicked: false,
      expected: want.slice(0, 80),
      got: samples,
    };
  }
  // Send button must belong to the same owning chat shell — never another panel.
  const findSend = () => root.querySelector('button[aria-label="Send message"], button[aria-label="Send Now"]')
    || [...root.querySelectorAll('button')].find(b => {
      const a = (b.getAttribute('aria-label') || '').toLowerCase();
      return a === 'send' || a === 'send message' || a.startsWith('send ') || a.includes('send now');
    });
  let send = findSend();
  if (send && !send.disabled) {
    send.click();
    return { ok: true, method: 'send-button', aria: send.getAttribute('aria-label'), clicked: true };
  }
  // DOM Enter (not OS) as fallback for Agents composer — same matched Prompt only.
  currentPrompt.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', which: 13, keyCode: 13, bubbles: true, cancelable: true }));
  currentPrompt.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', which: 13, keyCode: 13, bubbles: true, cancelable: true }));
  send = findSend();
  if (send && !send.disabled) {
    send.click();
    return { ok: true, method: 'send-after-enter', clicked: true };
  }
  return {
    ok: false,
    reason: 'no Send Now after insert',
    clicked: false,
    promptText: readPromptText(currentPrompt).slice(0, 80),
    sampleArias: [...document.querySelectorAll('button')].map(b => b.getAttribute('aria-label')).filter(Boolean).slice(0, 25)
  };
})()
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
        reader=getattr(self,'_snapshot_reader',None)
        data = reader() if reader is not None else self._cdp.evaluate(_READ_JS)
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

    def _send_diag_after_uncertain(self, phase: str, exc: BaseException) -> dict:
        """Best-effort DOM snap for logs only — never used to auto-retry or mark OK."""
        diag: dict = {"phase": phase, "error": str(exc)}
        try:
            snap = self._snap()
            diag.update(
                {
                    "streaming": bool(snap.get("streaming")),
                    "busyReason": snap.get("busyReason") or "",
                    "sendNow": bool(snap.get("sendNow")),
                    "hasPrompt": bool(snap.get("hasPrompt")),
                    "promptPreview": str(snap.get("last") or "")[:40],
                }
            )
        except Exception as snap_exc:  # noqa: BLE001
            diag["snap_error"] = str(snap_exc)
        return diag

    def read_composer_draft(self) -> str:
        snap = self._snap()
        if not snap.get("hasPrompt"):
            raise AdapterAmbiguity("Cursor Prompt composer not found — cannot verify drafts")
        return str(snap.get("promptDraft") or "").strip()

    def paste_and_send(self, text: str) -> None:
        from bridge import host_send_gate
        host_send_gate.assert_granted_submit(text)
        if self.is_generating():
            raise AdapterAmbiguity("Cursor busy — refuse send")
        if self.read_composer_draft():
            raise AdapterAmbiguity("Cursor Prompt has user draft — refuse overwrite")
        # Sync evaluate only (awaitPromise=false): avoids CDP -32000 Promise was collected
        # after click already fired. Delays are in Python, not page Promises.
        insert_js = _INSERT_JS_TMPL.format(text=json.dumps(text))
        try:
            inserted = self._cdp.evaluate(insert_js, await_promise=False)
        except Exception as exc:  # noqa: BLE001
            if is_promise_collected_error(exc):
                diag = self._send_diag_after_uncertain("insert", exc)
                raise AdapterSendUncertain(
                    "Cursor CDP Promise was collected during insert — "
                    "outcome uncertain, refuse retry "
                    f"(diag={diag})"
                ) from exc
            raise
        if not isinstance(inserted, dict) or not inserted.get("ok"):
            reason = str(inserted.get("reason") or "") if isinstance(inserted, dict) else ""
            if reason == "composer_draft":
                raise AdapterAmbiguity(
                    "Cursor Prompt has user draft — refuse overwrite "
                    f"(draft={str(inserted.get('draft') or '')[:80]!r})"
                )
            raise AdapterAmbiguity(f"Cursor insert failed: {inserted}")

        time.sleep(0.55)

        try:
            result = self._cdp.evaluate(
                _CLICK_SEND_JS.replace("const expected = null;", f"const expected = {json.dumps(text)};", 1),
                await_promise=False,
            )
        except Exception as exc:  # noqa: BLE001
            # Click may already have run before CDP lost the result — never auto-retry.
            diag = self._send_diag_after_uncertain("click", exc)
            if is_promise_collected_error(exc) or isinstance(exc, CdpProtocolError):
                raise AdapterSendUncertain(
                    "Cursor CDP error after insert — send may have already fired; "
                    f"refuse retry (diag={diag})"
                ) from exc
            raise AdapterSendUncertain(
                f"Cursor CDP click evaluate failed — send may have fired; "
                f"refuse retry (diag={diag})"
            ) from exc

        if not isinstance(result, dict) or not result.get("ok"):
            # Explicit failed click (no button) — safe as ambiguity, not uncertain-success.
            if isinstance(result, dict) and result.get("clicked"):
                raise AdapterSendUncertain(
                    f"Cursor send reported click without ok — refuse retry: {result}"
                )
            raise AdapterAmbiguity(f"Cursor send failed: {result}")
        time.sleep(0.4)
