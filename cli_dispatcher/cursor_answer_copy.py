"""Copy each newly completed answer from the pinned Cursor chat once.

No window focus, no Send, no command delivery. Startup seeds a baseline so
history already on screen is never copied. Streaming and unstable text are
ignored. The same completed answer is never written to the clipboard twice.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

# Pin-scoped read: owning shell by identity only (background panels allowed),
# side chats excluded. Mirrors send-path uniqueness without clicking or typing.
_READ_ANSWER_JS = r'''(()=>{
  const cursorPromptPin = PIN;
  const shellSel='.agent-panel-conversation-shell[data-glass-agent-id]';
  const promptSel='[aria-label="Prompt"]';
  const editorId='data-sidebar-file-drop-editor-agent-id';
  const sideSel='[data-chat-surface="side"],[data-chat-type="side"],[data-testid="side-chat"],[aria-label="Side Chat"],.side-chat,.sidechat';
  const shells=[];
  for (const root of document.querySelectorAll(shellSel+',.agent-panel')) {
    if (root.closest(sideSel)) continue;
    const prompts=[...root.querySelectorAll(promptSel)];
    let pin;
    if (root.matches(shellSel)) {
      pin=root.getAttribute('data-glass-agent-id');
      if (prompts.some(e=>e.hasAttribute(editorId) && e.getAttribute(editorId)!==pin)) continue;
    } else {
      if (root.closest(shellSel) || root.querySelector(shellSel+',.agent-panel') || prompts.length!==1) continue;
      const e=prompts[0];
      if (!e.isContentEditable) continue;
      pin=e.getAttribute(editorId);
    }
    if (pin && pin!=='empty-state-draft' && pin===cursorPromptPin) shells.push(root);
  }
  if (shells.length!==1) return {ok:false,reason:shells.length?'ambiguous':'panel_not_found'};
  const root=shells[0];
  const stopVisible=e=>{
    if (!e.getClientRects().length) return false;
    for (let n=e;n;n=n.parentElement){
      const s=getComputedStyle(n);
      if (n.hidden||n.matches('[data-keep-alive-hidden],[inert],[aria-hidden="true"]')||
          s.display==='none'||s.visibility==='hidden'||s.opacity==='0') return false;
    }
    return true;
  };
  // Real generation Stop only (composer submit). Human-message "Stop Ctrl+…"
  // action slots linger after the reply and must NOT keep streaming=true.
  const inComposerSubmit=b=>!!b.closest(
    '.ui-prompt-input, .agent-prompt-input-root, .ui-prompt-input-submit-button');
  const isActiveGenerationStop=b=>{
    if (!b||b.disabled||b.getAttribute('aria-disabled')==='true'||!stopVisible(b)) return false;
    const a=(b.getAttribute('aria-label')||'').trim();
    if (!a) return false;
    if (b.closest('.human-message-action-slot, .composer-human-message, .human-message-with-todos-wrapper')) {
      return false;
    }
    if (!inComposerSubmit(b)) return false;
    if (/^stop generation$/i.test(a)||/^stop streaming$/i.test(a)) return true;
    if (/^stop\b/i.test(a)&&/ctrl|generat|stream/i.test(a)) return true;
    if (/^остановить/i.test(a)&&/генерац|stream|ctrl/i.test(a)) return true;
    return false;
  };
  const stops=[...root.querySelectorAll('button')].filter(isActiveGenerationStop);
  const streaming=stops.length>0;
  // Idle composer shows Send (or localized equivalent), not Stop.
  const sendReady=[...root.querySelectorAll('button')].some(b=>{
    if (b.disabled||b.getAttribute('aria-disabled')==='true'||!stopVisible(b)) return false;
    if (!inComposerSubmit(b)) return false;
    const a=(b.getAttribute('aria-label')||'').trim();
    return /^(send|отправить|send message|send now)$/i.test(a);
  });
  let candidates=[...root.querySelectorAll('[data-message-role="assistant"], [data-role="assistant"]')];
  if (!candidates.length) candidates=[...root.querySelectorAll('.agent-transcript-row-markdown')];
  if (!candidates.length) candidates=[...root.querySelectorAll('.anysphere-markdown-container-root')];
  candidates=candidates.filter(el=>!candidates.some(p=>p!==el&&p.contains(el)));
  let last='';
  if (candidates.length) last=(candidates[candidates.length-1].innerText||'').trim();
  last=last.split(/\nNew Chat\n/)[0].trim();
  return {ok:true,streaming,sendReady,visibleStopCount:stops.length,last,lastLen:last.length};
})()'''


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _read_pref(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return True
    if not isinstance(data, dict):
        return True
    enabled = data.get('enabled')
    return True if not isinstance(enabled, bool) else enabled


def _write_pref(path: Path, enabled: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_state(path, json.dumps(dict(version=1, enabled=bool(enabled)), ensure_ascii=False))


class CursorAnswerCopy:
    """In-process watcher. Preference is durable; copied digests are not replayed after restart."""

    def __init__(self, path, *, copy_text=None, open_client=None, background=None):
        self.path = Path(path)
        self.copy_text = copy_text
        self.open_client = open_client
        self.background = background
        self.enabled = _read_pref(self.path)
        self._seeded_pin = ''
        self._seeded_digest = ''
        self._pending_text = ''
        self._pending_digest = ''
        self._copied_digest = ''
        self._last_text = ''
        self.clipboard_status = ''
        self.clipboard_error = ''
        self.detail = 'Автокопирование ответа: ВКЛ' if self.enabled else 'Автокопирование ответа: ВЫКЛ'

    def view(self):
        out = dict(
            answer_auto_copy=dict(
                enabled=bool(self.enabled),
                detail=self.detail,
                clipboard_status=self.clipboard_status,
                clipboard_error=self.clipboard_error,
            ),
        )
        # Only publish when we actually hold a copied answer — never clear an
        # existing engine return_text with an empty value.
        if self._last_text:
            out['return_text'] = self._last_text
        return out

    def rebind(self):
        """The pinned chat changed. Seed the new one later; do not copy either history."""
        self._seeded_pin = ''
        self._seeded_digest = ''
        self._pending_text = ''
        self._pending_digest = ''
        self._copied_digest = ''
        self._last_text = ''
        self.clipboard_error = ''
        self.detail = 'Автокопирование ответа: ВКЛ · ждёт подтверждения чата' if self.enabled else 'Автокопирование ответа: ВЫКЛ'
        return self.view()

    def set_enabled(self, enabled: bool):
        self.enabled = bool(enabled)
        _write_pref(self.path, self.enabled)
        self.detail = 'Автокопирование ответа: ВКЛ' if self.enabled else 'Автокопирование ответа: ВЫКЛ'
        return self.view()

    def poll(self, cursor) -> dict:
        """Observe the pinned chat once. Safe to call from the transfer poll loop."""
        status = self.view()
        if not self.enabled:
            return status
        if cursor is None or getattr(cursor, '_busy', False):
            return status
        pin = getattr(cursor, 'pin', '') or ''
        if not pin or getattr(cursor, 'reason', '') != 'same_chat' or getattr(cursor, 'available', False) is not True:
            self.detail = 'Автокопирование ответа: ВКЛ · чат Cursor не подтверждён'
            return self.view()
        try:
            snap = self._snap(cursor)
        except Exception as exc:
            self.detail = 'Автокопирование ответа: ВКЛ · чтение недоступно'
            self.clipboard_error = str(exc)[:200]
            return self.view()
        if not isinstance(snap, dict) or snap.get('ok') is not True:
            self.detail = 'Автокопирование ответа: ВКЛ · панель не подтверждена'
            return self.view()
        text = str(snap.get('last') or '').strip()
        digest = _digest(text) if text else ''
        if pin != self._seeded_pin:
            # First sight of this pin (or pin change): remember current last answer,
            # never copy history that was already finished before Bridge started.
            self._seeded_pin = pin
            self._seeded_digest = digest
            self._pending_text = ''
            self._pending_digest = ''
            self._copied_digest = digest
            self.detail = 'Автокопирование ответа: ВКЛ · ожидает новый ответ'
            return self.view()
        # Same generation gate as gpt_return.AnswerTracker: composer Stop alone
        # is not enough when Send is already back (stuck Stop after completion).
        still_generating = bool(snap.get('streaming')) and snap.get('sendReady') is not True
        if still_generating:
            self._pending_text = ''
            self._pending_digest = ''
            self.detail = 'Автокопирование ответа: ВКЛ · генерация'
            return self.view()
        if not text:
            self.detail = 'Автокопирование ответа: ВКЛ · ожидает новый ответ'
            return self.view()
        if digest == self._copied_digest or digest == self._seeded_digest:
            self.detail = 'Автокопирование ответа: ВКЛ · ожидает новый ответ'
            return self.view()
        # Require two consecutive identical completed snaps so mid-stream partials
        # that briefly lose the Stop button are not copied.
        if digest != self._pending_digest:
            self._pending_text = text
            self._pending_digest = digest
            self.detail = 'Автокопирование ответа: ВКЛ · проверяет стабильность'
            return self.view()
        return self._copy_once(text, digest)

    def _copy_once(self, text: str, digest: str) -> dict:
        copy = self.copy_text
        if copy is None:
            from cli_dispatcher.result_delivery import copy_result
            copy = copy_result
        try:
            copy(text)
        except Exception as exc:
            self.clipboard_status = 'error'
            self.clipboard_error = str(exc)[:200]
            self.detail = 'Автокопирование ответа: ошибка буфера'
            # Remember the digest so a bad clipboard does not spam retries every poll.
            self._copied_digest = digest
            self._pending_text = ''
            self._pending_digest = ''
            return self.view()
        self._copied_digest = digest
        self._seeded_digest = digest
        self._pending_text = ''
        self._pending_digest = ''
        self._last_text = text
        self.clipboard_status = 'copied'
        self.clipboard_error = ''
        self.detail = 'Автокопирование ответа: скопирован новый ответ'
        return self.view()

    def _snap(self, cursor) -> dict:
        rows = list(getattr(cursor, 'rows', []) or [])
        row = next((item for item in rows
                    if item.get('pin') == cursor.pin
                    and item.get('target_id') == cursor.target_id
                    and item.get('ws_url')), None)
        if row is None:
            # verify()/list may have filled rows under a new target; refresh once.
            refresh = getattr(cursor, 'refresh_list', None)
            if callable(refresh):
                rows = list(refresh() or [])
                apply = getattr(cursor, '_apply', None)
                if callable(apply):
                    apply(rows)
            row = next((item for item in rows
                        if item.get('pin') == cursor.pin
                        and item.get('available') is True
                        and item.get('ws_url')), None)
        if row is None:
            raise ValueError('панель Cursor не найдена')
        open_client = self.open_client or getattr(cursor, 'open_client', None)
        if not callable(open_client):
            raise ValueError('нет CDP-клиента Cursor')
        background = self.background
        if background is None:
            from bridge.cdp.background import background_page
            background = background_page
        script = _READ_ANSWER_JS.replace('PIN', json.dumps(cursor.pin), 1)
        client = open_client(row)
        try:
            with background(client):
                return client.evaluate(script, await_promise=False, timeout=4)
        finally:
            closer = getattr(client, 'close', None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass
