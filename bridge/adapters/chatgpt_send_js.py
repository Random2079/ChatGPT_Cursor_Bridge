"""Synchronous, scoped ChatGPT send phases. Polling is owned by Python."""
from __future__ import annotations

import json
import re


def _inject(template: str, **values: str) -> str:
    # Single pass: payload text that resembles a marker is never substituted again.
    return re.sub(r"%%([A-Z_]+)%%", lambda m: values[m.group(1)], template)


def normalize_composer_text(text: str) -> str:
    """Contendeditable innerText is LF-only; Windows CRLF in prompts breaks === after ProseMirror settles."""
    return str(text).replace("\r\n", "\n").replace("\r", "\n")


_COMMON_HELPERS = r"""
  const convId = () => ((location.href || '').match(/\/c\/([a-zA-Z0-9_-]+)/i) || [])[1] || '';
  const pinCheck = (pin) => (!pin || convId() !== pin)
    ? {ok:false, reason:pin ? 'conversation_mismatch' : 'pin_required', href:location.href, id:convId()}
    : null;
  const isVisible = (el) => {
    if (!el || !(el.offsetWidth || el.offsetHeight)) return false;
    let n = el;
    while (n) {
      const st = window.getComputedStyle ? window.getComputedStyle(n) : null;
      if (st && (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0)) return false;
      if (n.getAttribute && n.getAttribute('aria-hidden') === 'true') return false;
      if (n.hasAttribute && n.hasAttribute('inert')) return false;
      n = n.parentElement;
    }
    return true;
  };
  const COMPOSER_SEL = '#prompt-textarea, [data-testid="prompt-textarea"], #mobile-composer-prompt, [contenteditable="true"][role="textbox"], textarea';
  const pickUniqueComposer = () => {
    const els = [...new Set(document.querySelectorAll(COMPOSER_SEL))].filter(el =>
      isVisible(el) && !el.disabled && !el.readOnly && el.getAttribute('contenteditable') !== 'false');
    if (els.length !== 1) return {ok:false, reason:els.length ? 'ambiguous_composer' : 'no composer'};
    return {ok:true, el:els[0]};
  };
  // Strict reader: TEXTAREA.value or contenteditable innerText. No trim/normalize.
  // Chrome insertText often turns \n into block/<br> structure whose innerText
  // is NOT identical to the payload (extra or missing newlines) — write path must
  // round-trip through this reader before ownedComposer compares with ===.
  const readComposerExact = (el) => el.tagName === 'TEXTAREA'
    ? String(el.value || '') : String(el.innerText || '');
  const writeComposerExact = (el, text) => {
    // ChatGPT contenteditable serializes newlines as \n; bare \r from Windows
    // payloads can pass an immediate === check then mutate (\r→space) before probe.
    text = String(text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
    if (el.tagName === 'TEXTAREA') {
      const desc = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value');
      if (desc && desc.set) desc.set.call(el, text); else el.value = text;
      el.dispatchEvent(new Event('input', {bubbles: true}));
      return readComposerExact(el) === text;
    }
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(el);
    selection.removeAllRanges();
    selection.addRange(range);
    let inserted = false;
    try {
      inserted = !!document.execCommand('insertText', false, text);
    } catch (_e) {
      inserted = false;
    }
    if (inserted && readComposerExact(el) === text) return true;
    // Deterministic contenteditable shape: text nodes + <br> between lines.
    // Chrome innerText serializes that as the original \n-separated string.
    while (el.firstChild) el.removeChild(el.firstChild);
    const parts = String(text).split('\n');
    for (let i = 0; i < parts.length; i++) {
      el.appendChild(document.createTextNode(parts[i]));
      if (i < parts.length - 1) el.appendChild(document.createElement('br'));
    }
    el.dispatchEvent(new InputEvent('input', {
      bubbles: true, data: text, inputType: 'insertText'
    }));
    return readComposerExact(el) === text;
  };
  const composerScopeRoot = (el) => {
    const root = el.closest('[data-composer-body]') || el.closest('[class*="ComposerLayoutRoot-"]')
      || el.closest('[data-testid="composer"], [data-testid="composer-container"]') || el.closest('form');
    if (!root || root === document.body || root === document.documentElement || !root.contains(el)) return null;
    return root;
  };
  const sendCandidates = (root) => [...root.querySelectorAll('button, [role="button"]')].filter(b => {
    if (!isVisible(b)) return false;
    // A nested/different form is not this composer's submit area.
    if (root.tagName === 'FORM' && b.closest('form') !== root) return false;
    const tid = b.getAttribute('data-testid') || '';
    const label = (b.getAttribute('aria-label') || '').trim().toLowerCase();
    if (/stop|останов|voice|голос|dictat/i.test(tid + ' ' + label)) return false;
    return tid === 'send-button' || ['send','send message','отправить','отправить сообщение'].includes(label)
      || (b.getAttribute('type') === 'submit' && ['send','send message','отправить','отправить сообщение'].includes((b.innerText || '').trim().toLowerCase()));
  });
  const enabled = b => !b.disabled && b.getAttribute('aria-disabled') !== 'true';
  const readOp = () => window.__bridgeChatGptSendOp || null;
  const sameTurns = (a,b) => JSON.stringify(a) === JSON.stringify(b);
  // ChatGPT may mash bilingual sr-only labels into textContent ("Вы сказали:You")
  // while innerText stays the visible mono label ("Вы сказали:").
  const userLabel = (s) => /^(Вы сказали:|You said:)(You)?$/i.test(String(s || '').trim());
  const assistantLabel = (s) => /^(ChatGPT сказал:|ChatGPT said:)(ChatGPT)?$/i.test(String(s || '').trim());
  const headerLabel = (el) => {
    if (!el) return '';
    const inner = String(el.innerText || '').trim();
    if (inner) return inner;
    return String(el.textContent || '').trim();
  };
  const listUserTurns = () => {
    const mains = [...new Set(document.querySelectorAll('main, [role="main"]'))].filter(isVisible);
    if (mains.length !== 1) throw Error('transcript_scope_missing_or_ambiguous');
    const main = mains[0];
    let nodes = [...main.querySelectorAll('[data-message-author-role="user"], [data-turn="user"]')];
    nodes = nodes.filter(n => !nodes.some(parent => parent !== n && parent.contains(n)));
    if (!nodes.length) {
      const articles = [...main.querySelectorAll('article[data-turn-id], article[data-testid^="conversation-turn-"]')];
      for (const a of articles) {
        // Trust a UI role header in a turn container, never strings in body/message content.
        const head = a.querySelector(':scope > h5, :scope > h6, :scope > .sr-only');
        const label = headerLabel(head);
        if (userLabel(label)) nodes.push(a);
        else if (!assistantLabel(label)) throw Error('unreadable_turn_role');
      }
    }
    if (!nodes.length) {
      const headers = [...main.querySelectorAll('h4.sr-only')].filter(h => userLabel(headerLabel(h)));
      if (headers.length) {
        let identity = window.__bridgeChatGptTurnIds;
        if (!identity || identity.root !== main || identity.pinned !== pinned) {
          identity = {root:main,pinned,ids:new WeakMap()};
          window.__bridgeChatGptTurnIds = identity;
        }
        return headers.map(head => {
          const block = head.parentElement;
          const bubbles = [...block.children].filter(n =>
            (n.getAttribute('class') || '').split(/\s+/).includes('group/user-message'));
          if (bubbles.length !== 1) throw Error('unverifiable_h4_user_container');
          const bubble = bubbles[0];
          const allContents = [...bubble.querySelectorAll('.whitespace-pre-wrap')];
          // Rich text may contain nested whitespace-preserving spans inside the
          // single user message. Only independent outer containers are ambiguous.
          const contents = allContents.filter(n => !allContents.some(p => p !== n && p.contains(n)));
          if (contents.length !== 1) throw Error('unverifiable_h4_user_content');
          let id = identity.ids.get(bubble);
          if (!id) {
            window.__bridgeChatGptTurnSerial = (window.__bridgeChatGptTurnSerial || 0) + 1;
            id = 'node:' + window.__bridgeChatGptTurnSerial;
            identity.ids.set(bubble,id);
          }
          return {id,text:String(contents[0].innerText || '')};
        });
      }
    }
    const ids = new Set();
    return nodes.map(el => {
      const owner = el.closest('[data-message-id], [data-turn-id], article[data-testid]') || el;
      const mid = el.getAttribute('data-message-id') || owner.getAttribute('data-message-id');
      const tid = el.getAttribute('data-turn-id') || owner.getAttribute('data-turn-id');
      const aid = owner.tagName === 'ARTICLE' ? owner.getAttribute('data-testid') : '';
      const id = mid ? 'message:' + mid : tid ? 'turn:' + tid
        : (aid && /^conversation-turn-/.test(aid) ? 'article:' + aid : '');
      if (!id || ids.has(id)) throw Error('unverifiable_or_duplicate_user_turn_id');
      ids.add(id);
      const content = el.querySelector('[data-message-text], [data-message-content], .whitespace-pre-wrap') || el;
      return {id, text:String(content.innerText || '')};
    });
  };
  // ProseMirror may append one trailing \n after a successful exact write.
  const textsMatch = (a, b) => a === b || a === b + '\n' || b === a + '\n';
  // Transcript bubbles strip fences/backticks and tweak blank lines vs the composer.
  // Collapse for ACK only — composer ownership stays on exact/near-exact text.
  const forAckText = (s) => String(s || '')
    .replace(/\r\n/g, '\n').replace(/\r/g, '\n')
    .replace(/```[\w-]*\n?/g, '').replace(/```/g, '').replace(/`/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  // ChatGPT attachment user-turns prefix filename + "Документ/Document" before composer text.
  // Never require the attached file body in the DOM — only the short instruction.
  const stripAttachChrome = (s, expected) => {
    const raw = String(s || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');
    const prefix = raw.match(/^([^\n]+\.(?:txt|md|pdf|docx?|json|csv))\s*\n(?:Документ|Document|File)?\s*\n?/i);
    // Only a file named in this instruction can be discarded as attachment chrome.
    if (!prefix || !String(expected).includes(prefix[1])) return raw.trim();
    return raw.slice(prefix[0].length).trim();
  };
  const ackTextMatches = (got, expected) => {
    const e = forAckText(expected);
    if (!e) return false;
    const gRaw = forAckText(got);
    const gStrip = forAckText(stripAttachChrome(got, expected));
    if (gRaw === e || gStrip === e) return true;
    return false;
  };
  const ownedComposer = (token, expected) => {
    const op = readOp();
    if (!op || op.token !== token || !textsMatch(op.text, expected))
      return {ok:false,reason:'op_missing_or_changed'};
    const picked = pickUniqueComposer();
    if (!picked.ok) return picked;
    const el = picked.el;
    const root = composerScopeRoot(el);
    if (el !== op.el || root !== op.root || !root) return {ok:false,reason:'composer_or_scope_replaced'};
    const cur = readComposerExact(el);
    if (!textsMatch(cur, expected)) return {ok:false,reason:'composer_text_changed'};
    // Latch settled composer (incl. trailing \n) so later phases stay consistent.
    op.text = cur;
    return {ok:true,op,el,root};
  };
"""

BASELINE_USER_TURNS_JS_TMPL = r"""(() => {
  // BRIDGE_CG_PHASE=baseline
  const pinned = %%PINNED%%;
""" + _COMMON_HELPERS + r"""
  const bad = pinCheck(pinned); if (bad) return bad;
  const picked = pickUniqueComposer(); if (!picked.ok) return picked;
  if (readComposerExact(picked.el).trim()) return {ok:false,reason:'composer_draft'};
  if (!composerScopeRoot(picked.el)) return {ok:false,reason:'composer_scope_missing'};
  if (document.querySelector('.result-streaming, button[data-testid="stop-button"]'))
    return {ok:false,reason:'busy'};
  return {ok:true,turns:listUserTurns(),href:location.href,id:convId()};
})()"""

INSERT_JS_TMPL = r"""(() => {
  // BRIDGE_CG_PHASE=insert
  let text = %%TEXT%%;
  text = String(text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const pinned = %%PINNED%%;
  const opToken = %%OP_TOKEN%%;
  const baseline = %%BASELINE%%;
""" + _COMMON_HELPERS + r"""
  const bad = pinCheck(pinned); if (bad) return bad;
  const picked = pickUniqueComposer(); if (!picked.ok) return picked;
  const el = picked.el;
  if (readComposerExact(el).trim()) return {ok:false,reason:'composer_draft'};
  const root = composerScopeRoot(el);
  if (!root) return {ok:false,reason:'composer_scope_missing'};
  if (!sameTurns(listUserTurns(), baseline)) return {ok:false,reason:'transcript_changed_before_insert'};
  const previous = readOp();
  if (previous && previous.token === opToken) return {ok:false,reason:'operation_already_entered'};
  const op = {token:opToken,el,root,text,pinned,baseline,turnScope:document.querySelector('main, [role="main"]'),submitted:false,button:null};
  window.__bridgeChatGptSendOp = op;
  const bad2 = pinCheck(pinned); if (bad2) return bad2;
  el.focus({preventScroll:true});
  if (document.activeElement !== el && !el.contains(document.activeElement)) return {ok:false,reason:'focus_failed'};
  if (!writeComposerExact(el, text)) return {ok:false,reason:'composer_text_changed'};
  op.text = readComposerExact(el);
  const bad3 = pinCheck(pinned); if (bad3) return bad3;
  const owned = ownedComposer(opToken,op.text);
  if (!owned.ok) return owned;
  return {ok:true,phase:'insert',href:location.href,id:convId()};
})()"""

PROBE_SEND_JS_TMPL = r"""(() => {
  // BRIDGE_CG_PHASE=probe_send
  const pinned = %%PINNED%%;
  const opToken = %%OP_TOKEN%%;
  let expected = %%TEXT%%;
  expected = String(expected).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
""" + _COMMON_HELPERS + r"""
  const bad = pinCheck(pinned); if (bad) return bad;
  const owned = ownedComposer(opToken,expected); if (!owned.ok) return owned;
  if (owned.op.submitted) return {ok:false,reason:'already_submitted'};
  if (!sameTurns(listUserTurns(),owned.op.baseline)) return {ok:false,reason:'transcript_changed_before_submit'};
  const buttons = sendCandidates(owned.root);
  if (buttons.length > 1) return {ok:false,reason:'ambiguous_send'};
  if (!buttons.length) return {ok:true,ready:false,reason:'no_scoped_send'};
  if (!enabled(buttons[0])) return {ok:true,ready:false,reason:'send_disabled'};
  owned.op.button = buttons[0];
  return {ok:true,ready:true,href:location.href,id:convId()};
})()"""

CLICK_SEND_JS_TMPL = r"""(() => {
  // BRIDGE_CG_PHASE=click_send
  const pinned = %%PINNED%%;
  const opToken = %%OP_TOKEN%%;
  let expected = %%TEXT%%;
  expected = String(expected).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
""" + _COMMON_HELPERS + r"""
  const bad = pinCheck(pinned); if (bad) return bad;
  const owned = ownedComposer(opToken,expected); if (!owned.ok) return owned;
  const op = owned.op;
  if (op.submitted) return {ok:false,reason:'already_submitted',clicked:false};
  if (!sameTurns(listUserTurns(),op.baseline)) return {ok:false,reason:'transcript_changed_before_submit'};
  const buttons = sendCandidates(owned.root);
  if (buttons.length !== 1 || buttons[0] !== op.button || !enabled(buttons[0]))
    return {ok:false,reason:'send_changed_before_click',clicked:false};
  const bad2 = pinCheck(pinned); if (bad2) return bad2;
  // Latch BEFORE dispatch: a lost CDP result must not permit a second click.
  // click() may block the isolate while ChatGPT handles submit — dispatcher gives
  // click_send a higher CDP budget (live hello timed out at the old 2s cap).
  op.submitted = true;
  buttons[0].click();
  return {ok:true,clicked:true,href:location.href,id:convId()};
})()"""

ACK_USER_TURN_JS_TMPL = r"""(() => {
  // BRIDGE_CG_PHASE=ack
  const pinned = %%PINNED%%;
  const opToken = %%OP_TOKEN%%;
  let expected = %%TEXT%%;
  expected = String(expected).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const baseline = %%BASELINE%%;
""" + _COMMON_HELPERS + r"""
  const bad = pinCheck(pinned); if (bad) return bad;
  const op = readOp();
  if (!op || op.token !== opToken || !op.submitted || !sameTurns(op.baseline,baseline))
    return {ok:false,reason:'op_missing_or_changed'};
  if (document.querySelector('main, [role="main"]') !== op.turnScope) return {ok:false,reason:'transcript_scope_replaced'};
  const current = listUserTurns();
  if (sameTurns(current,baseline)) return {ok:true,confirmed:false,reason:'no_new_user_turn'};
  // Virtualization may drop an old prefix; require contiguous overlap with baseline tail.
  const prefix = current.slice(0,-1);
  const dropped = baseline.length - prefix.length;
  if (dropped < 0 || (baseline.length > 0 && prefix.length === 0)
      || !sameTurns(prefix, baseline.slice(dropped)))
    return {ok:false,reason:'ambiguous_user_turn_delta',baselineCount:baseline.length,currentCount:current.length};
  const last = current[current.length-1];
  if (baseline.some(t=>t.id === last.id) || !ackTextMatches(last.text, expected))
    return {ok:false,reason:'new_turn_text_or_id_mismatch'};
  return {ok:true,confirmed:true,turnId:last.id,href:location.href,id:convId()};
})()"""


def baseline_js(pinned: str) -> str:
    return _inject(BASELINE_USER_TURNS_JS_TMPL, PINNED=json.dumps(pinned))


def insert_js(text: str, pinned: str, op_token: str, baseline_turns: list[dict] | None = None) -> str:
    text = normalize_composer_text(text)
    return _inject(INSERT_JS_TMPL, TEXT=json.dumps(text), PINNED=json.dumps(pinned),
                   OP_TOKEN=json.dumps(op_token), BASELINE=json.dumps(baseline_turns or []))


def probe_send_js(text: str, pinned: str, op_token: str) -> str:
    text = normalize_composer_text(text)
    return _inject(PROBE_SEND_JS_TMPL, TEXT=json.dumps(text), PINNED=json.dumps(pinned), OP_TOKEN=json.dumps(op_token))


def click_send_js(text: str, pinned: str, op_token: str) -> str:
    text = normalize_composer_text(text)
    return _inject(CLICK_SEND_JS_TMPL, TEXT=json.dumps(text), PINNED=json.dumps(pinned), OP_TOKEN=json.dumps(op_token))


def ack_js(text: str, pinned: str, op_token: str, baseline_turns: list[dict]) -> str:
    text = normalize_composer_text(text)
    return _inject(ACK_USER_TURN_JS_TMPL, TEXT=json.dumps(text), PINNED=json.dumps(pinned),
                   OP_TOKEN=json.dumps(op_token), BASELINE=json.dumps(baseline_turns))
