"""One saved Cursor chat and one background CDP send.

The file remembers pin + target only. It does not read or write the GPT pin,
the observation baseline, or the send journal. Delivery never asks for a grant
and never moves the OS focus.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

_TOKEN = re.compile(r'[A-Za-z0-9_-]{1,128}')
_FIELDS = (
    'key', 'pin', 'target_id', 'title', 'available', 'selectable', 'status',
    'source', 'unavailable_reason',
)
DESKTOP_SOURCE = 'desktop-cdp'
_DETAILS = {
    'not_selected': 'Чат Cursor не выбран',
    'not_checked': 'Сохранённый чат ещё не проверен',
    'same_chat': 'Тот же чат подтверждён',
    'not_same_chat': 'Это не тот же чат — отправка выключена',
    'not_in_window': 'Этого чата нет в текущем окне Cursor. Выберите чат из списка — команда в другой чат не уйдёт.',
    'panel_not_found': 'Панель выбранного чата не открыта. Откройте её в боковой панели Cursor — отправка ждёт.',
    'ambiguous': 'Выбор неоднозначен — отправка выключена',
    'cdp_down': 'Desktop CDP недоступен (:9226). Это не пустой список чатов — источник desktop-cdp offline.',
    'desktop_cdp_unsupported': 'Desktop CDP на этой сборке Cursor не поддержан. Рабочий путь — CLI/ACP resume своей сессии.',
    'wrong_install': 'Запущена другая установка Cursor. Закрой Cursor обычным способом и восстанови подключения.',
    'draft_exists': 'В Cursor сохранён черновик — открытие и отправка заблокированы',
}
_STATUS = {
    'not_selected': 'не выбран',
    'not_checked': 'ещё не проверен',
    'same_chat': 'подтверждён',
    'not_same_chat': 'чат не совпал',
    'not_in_window': 'нет в текущем окне',
    'panel_not_found': 'панель не открыта',
    'ambiguous': 'несколько окон',
    'cdp_down': 'Desktop CDP недоступен',
    'desktop_cdp_unsupported': 'Desktop CDP не поддержан',
    'wrong_install': 'другая установка Cursor',
    'draft_exists': 'в композере черновик',
}


def cursor_open_script(pin, *, click=False):
    """Exact sidebar identity only. Never type, send or activate a native window."""
    from bridge.adapters.cdp_cursor import CURSOR_RECIPIENTS_JS
    return '(()=>{const selectedPin=' + json.dumps(pin) + ';const openChat=' + json.dumps(click) + ';' + CURSOR_RECIPIENTS_JS + r'''
      /* cursor_open_probe_v1 */
      const visible=e=>{if(!e.getClientRects().length)return false;for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);if(n.hidden||n.hasAttribute('inert')||n.hasAttribute('data-keep-alive-hidden')||n.getAttribute('aria-hidden')==='true'||s.display==='none'||s.visibility==='hidden'||s.opacity==='0')return false;}return true;};
      const prompts=[...document.querySelectorAll('[aria-label="Prompt"]')].filter(e=>visible(e)&&!e.disabled&&!e.readOnly&&e.isContentEditable);
      // Never switch away from a user's draft, including the new-chat editor.
      if(prompts.some(e=>(e.textContent||'').trim()))return {ok:false,reason:'draft_exists'};
      // Stop only inside the selected chat. Another chat's generation must not block this open.
      const stops=[...document.querySelectorAll('button')].filter(e=>visible(e)&&!e.disabled&&/^(stop|остановить)/i.test(e.getAttribute('aria-label')||''));
      if(stops.some(btn=>cursorRecipients().filter(o=>o.pin===selectedPin).some(o=>o.root.contains(btn))))return {ok:false,reason:'busy'};
      const owners=cursorRecipients().filter(o=>o.pin===selectedPin);
      if(owners.length>1)return {ok:false,reason:'ambiguous'};
      if(owners.length===1){
        const editors=prompts.filter(e=>owners[0].root.contains(e));
        if(editors.length!==1)return {ok:false,reason:'ambiguous'};
        const editorPin=editors[0].getAttribute('data-sidebar-file-drop-editor-agent-id');
        if(editorPin!==selectedPin||editorPin==='empty-state-draft')return {ok:false,reason:'pin_mismatch'};
        return {ok:true,pin:editorPin};
      }
      if(!openChat)return {ok:false,reason:'panel_not_found'};
      const rows=[...document.querySelectorAll('[data-sidebar-file-drop-agent-id]')].filter(e=>visible(e)&&e.getAttribute('data-sidebar-file-drop-agent-id')===selectedPin);
      if(rows.length!==1)return {ok:false,reason:rows.length?'ambiguous':'panel_not_found'};
      if(rows[0].getAttribute('aria-disabled')==='true')return {ok:false,reason:'panel_not_found'};
      const controls=[...rows[0].querySelectorAll('[role="button"]')].filter(e=>visible(e)&&e.getAttribute('aria-disabled')!=='true');
      (controls.length===1?controls[0]:rows[0]).click();
      return {ok:false,reason:'opening'};
    })()'''


def open_cursor_chat(row, *, open_client=None, seconds=6):
    """One DOM click, bounded read-only polling, exact Prompt identity after open."""
    from bridge.cdp.background import background_page
    pin = row.get('pin')
    if not isinstance(pin, str) or not _TOKEN.fullmatch(pin) or pin.startswith('bc-') or pin == 'empty-state-draft':
        raise ValueError('Выбран неподдерживаемый чат Cursor')
    client = (open_client or open_cursor_client)(row)
    try:
        with background_page(client):
            deadline = time.monotonic() + seconds
            try:
                result = client.evaluate(cursor_open_script(pin, click=True), await_promise=False, timeout=3)
            except TimeoutError:
                # The click may already have opened the panel. Never repeat it.
                result = dict(ok=False, reason='opening')
            while isinstance(result, dict) and result.get('reason') in ('opening', 'panel_not_found') and time.monotonic() < deadline:
                time.sleep(.1)
                try:
                    result = client.evaluate(cursor_open_script(pin), await_promise=False,
                                             timeout=min(3, max(.1, deadline-time.monotonic())))
                except TimeoutError:
                    result = dict(ok=False, reason='panel_not_found')
            if not isinstance(result, dict) or result.get('ok') is not True or result.get('pin') != pin:
                reason = result.get('reason', 'unconfirmed') if isinstance(result, dict) else 'unconfirmed'
                raise ValueError('Cursor-чат не открыт/не подтверждён: ' + str(reason))
    finally:
        client.close()


def cursor_chat_rows(port=9226):
    """Read-only list of Cursor chats. Does not activate a window or a target."""
    from bridge.cdp.background import background_page
    from bridge.cdp.client import SyncCdp
    from bridge.cdp.discover import list_cursor_workbenches
    from cli_dispatcher.auto_transfer_chats import CURSOR_LIST_JS

    rows = []
    failures = []
    saw_window = False
    for target in list_cursor_workbenches(port):
        try:
            client = SyncCdp(target.ws_url, enable_runtime=False)
        except Exception as exc:
            # A closed window from the previous repository must not hide the live one.
            failures.append(exc)
            continue
        try:
            try:
                with background_page(client):
                    raw = client.evaluate(CURSOR_LIST_JS, await_promise=False, timeout=4)
            except Exception as exc:
                failures.append(exc)
                continue
        finally:
            client.close()
        if not isinstance(raw, dict) or not isinstance(raw.get('rows'), list):
            failures.append(ValueError('Неизвестная разметка списка Cursor'))
            continue
        saw_window = True
        seen = set()
        for item in raw['rows']:
            pin = item.get('pin')
            if not isinstance(pin, str) or not _TOKEN.fullmatch(pin) or pin in seen:
                continue
            seen.add(pin)
            cloud = pin.startswith('bc-')
            active = pin in (raw.get('active') or [])
            cached = pin in (raw.get('cached') or [])
            if cloud:
                status = 'Облачный чат · не поддержан'
            elif active:
                status = 'Открыт'
            elif cached:
                status = 'Читается в фоне'
            else:
                status = 'Доступен в Cursor'
            rows.append(dict(
                key='cursor-chat:' + target.target_id + ':' + pin,
                pin=pin,
                target_id=target.target_id,
                title=str(item.get('title') or pin)[:120],
                available=not cloud and active and raw['active'].count(pin) == 1,
                selectable=not cloud and pin != 'empty-state-draft',
                status=status,
                source=DESKTOP_SOURCE,
                unavailable_reason=None if (not cloud and active) else (
                    'cloud_unsupported' if cloud else 'panel_not_mounted'),
                ws_url=target.ws_url,
            ))
    if not saw_window and failures:
        # Missing :9226 / broken CDP must surface as a source failure, not "no chats".
        raise failures[-1]
    return rows


def open_cursor_client(row):
    from bridge.cdp.client import SyncCdp
    return SyncCdp(row['ws_url'], enable_runtime=False)


def _open_blocks_switch(exc):
    """A draft or an ambiguous row must not become the saved chat."""
    text = str(exc)
    return 'draft_exists' in text or 'ambiguous' in text or 'pin_mismatch' in text


class AutomaticCursor:
    def __init__(self, path, *, list_chats=None, open_client=None, settle=0.55):
        self.path = Path(path)
        self.list_chats = list_chats or cursor_chat_rows
        self.open_client = open_client or open_cursor_client
        self.settle = settle
        self.pin = ''
        self.target_id = ''
        self.title = ''
        self.rows = []
        self.available = False
        self.checked = False
        self.reason = 'not_selected'
        self.last_result = ''
        self.refusal_reason = ''
        self.cancel = None
        self.inserts = 0
        self.sends = 0
        self._busy = False
        self.bound_at_ms = 0
        self.source = DESKTOP_SOURCE
        self.unavailable_reason = None
        self.checked_at_ms = 0
        self._load()

    @property
    def key(self):
        if not self.pin or not self.target_id:
            return ''
        return 'cursor-chat:' + self.target_id + ':' + self.pin

    def bind(self, cancel):
        self.cancel = cancel

    def _saved_unavailable_row(self):
        if not self.pin:
            return None
        return dict(
            key=self.key or ('cursor-chat:saved:' + self.pin),
            pin=self.pin,
            target_id=self.target_id,
            title=self.title or self.pin,
            available=False,
            selectable=False,
            status=_STATUS.get(self.reason, self.reason),
            source=DESKTOP_SOURCE,
            unavailable_reason=self.unavailable_reason or self.reason,
            saved=True,
        )

    def view(self):
        from cli_dispatcher.automatic_send_auth import status
        chats = [{field: row.get(field) for field in _FIELDS} for row in self.rows]
        if self.pin and not any(row.get('pin') == self.pin for row in chats):
            saved = self._saved_unavailable_row()
            if saved is not None:
                chats = [saved] + chats
        return dict(
            automatic_cursor=dict(
                key=self.key, pin=self.pin, target_id=self.target_id, title=self.title,
                available=self.available is True, verified=self.reason == 'same_chat',
                reason=self.reason, status=_STATUS.get(self.reason, self.reason),
                detail=_DETAILS.get(self.reason, self.reason),
                source=DESKTOP_SOURCE,
                unavailable_reason=self.unavailable_reason or (
                    None if self.available is True or self.reason in ('not_selected', 'same_chat')
                    else self.reason),
                checked_at_ms=self.checked_at_ms,
            ),
            automatic_cursor_chats=chats,
            automatic_send=status(),
        )

    def refresh_list(self):
        self.rows = list(self.list_chats())
        for row in self.rows:
            row.setdefault('source', DESKTOP_SOURCE)
        self.checked_at_ms = int(time.time() * 1000)
        return self.rows

    def mark_source_down(self, reason='cdp_down', *, detail=None):
        """CDP/source failure: keep saved identity, never pretend the catalog is empty."""
        self.rows = []
        self.available = False
        self.checked = True
        self.reason = reason if reason in _STATUS else 'cdp_down'
        self.unavailable_reason = detail or self.reason
        self.checked_at_ms = int(time.time() * 1000)

    def verify(self):
        """Confirm the saved pin and target are still exactly one chat. No send."""
        self.checked = True
        self.checked_at_ms = int(time.time() * 1000)
        if not self.pin or not self.target_id:
            self.available = False
            self.reason = 'not_selected'
            self.unavailable_reason = None
            return False
        try:
            rows = self.refresh_list()
        except Exception as exc:
            self.mark_source_down('cdp_down', detail=type(exc).__name__)
            return False
        self.unavailable_reason = None
        return self._apply(rows)

    def select(self, key):
        """Remember one listed chat, or clear the choice. Raises before replacing a good choice."""
        if self._busy:
            raise ValueError('Идёт отправка, выбор чата сейчас нельзя сменить')
        self._busy = True
        try:
            return self._select(key)
        finally:
            self._busy = False

    def _select(self, key):
        if key in ('', None):
            self.pin = ''
            self.target_id = ''
            self.title = ''
            self.available = False
            self.reason = 'not_selected'
            self.checked = True
            self._save()
            return
        if not isinstance(key, str):
            raise ValueError('Выберите чат Cursor')
        previous_pin = self.pin
        # A confirmed open panel is kept when the next open fails. A pin that is
        # already absent from this window must not trap the user there.
        confirmed_before = self.available is True and self.reason == 'same_chat'
        try:
            rows = self.refresh_list()
        except Exception as exc:
            raise ValueError('Cursor недоступен — выбор не сохранён') from exc
        matches = [row for row in rows if row.get('key') == key and row.get('selectable', row.get('available')) is True and row.get('ws_url')]
        if not matches and key == self.key:
            # A saved target may have disappeared on Cursor restart; pin is the identity.
            matches = [row for row in rows if row.get('pin') == self.pin
                       and row.get('selectable', row.get('available')) is True and row.get('ws_url')]
        same = [row for row in rows if matches and row.get('pin') == matches[0].get('pin') and row.get('target_id') == matches[0].get('target_id')]
        if len(matches) != 1 or len(same) != 1:
            raise ValueError('Чат Cursor не найден или выбор неоднозначен')
        chosen = matches[0]
        if chosen.get('available') is not True:
            # Only explicit selection opens a sidebar chat. verify()/poll/delivery remain read-only.
            try:
                open_cursor_chat(chosen, open_client=self.open_client)
                rows = self.refresh_list()
            except Exception as exc:
                if confirmed_before or _open_blocks_switch(exc):
                    if confirmed_before:
                        self.available = False
                        self.reason = 'panel_not_found'
                    raise
                # The click did not mount a panel. Remember the explicit choice
                # anyway: delivery still requires that exact panel, so nothing is sent.
                self._remember_unmounted(chosen, previous_pin)
                return
        previous = (self.pin, self.target_id, self.title, self.available, self.reason)
        self.pin = chosen['pin']
        self.target_id = chosen['target_id']
        self.title = chosen.get('title') or chosen['pin']
        self.checked = True
        if not self._apply(rows):
            failure_reason = self.reason
            if confirmed_before or failure_reason == 'ambiguous':
                self.pin, self.target_id, self.title, self.available, self.reason = previous
                self.available = False
                self.reason = failure_reason
                raise ValueError('Чат Cursor не найден или выбор неоднозначен')
            self.available = False
            self.reason = failure_reason or 'panel_not_found'
            self._stamp_retarget(previous_pin)
            self._save()
            return
        self._stamp_retarget(previous_pin)
        self._save()

    def _remember_unmounted(self, chosen, previous_pin):
        self.pin = chosen['pin']
        self.target_id = chosen['target_id']
        self.title = chosen.get('title') or chosen['pin']
        self.available = False
        self.checked = True
        self.reason = 'panel_not_found'
        self._stamp_retarget(previous_pin)
        self._save()

    def _stamp_retarget(self, previous_pin):
        if previous_pin and self.pin != previous_pin:
            # Commands captured for the previous chat must not follow this pin.
            self.bound_at_ms = int(time.time() * 1000)

    def _timing(self, stage, **fields):
        sink = getattr(self, 'timing_sink', None)
        if callable(sink) and getattr(self, '_trace_id', ''):
            try:
                sink(stage, message_id=self._trace_id, monotonic=time.monotonic(), **fields)
            except Exception:
                pass

    def deliver_auto(self, text, permit=None, trace_id=''):
        """Insert and send once. An unknown result is not raised and is not retried here."""
        from cli_dispatcher.automatic_send_auth import redeem
        if self._busy:
            if permit is not None:
                redeem(permit)
            self.last_result = 'uncertain'
            return
        self._busy = True
        self._trace_id = trace_id
        started = time.monotonic()
        try:
            self._once(text, permit)
        except Exception:
            if not self.last_result:
                self.last_result = 'uncertain'
        finally:
            self._timing('cursor_delivery_end', seconds=time.monotonic()-started, result=self.last_result)
            self._trace_id = ''
            self._busy = False

    def _apply(self, rows):
        """Confirm the saved chat by identity (the chat pin), not by the window target.

        The Cursor window target is a transient CDP id that changes when the window
        is reopened or reloaded. One available row with the saved pin is the same
        chat even under a new target — adopt the current target. No available row
        blocks as ``not_same_chat``; more than one is ``ambiguous``. Both refuse.
        """
        if not self.pin:
            self.available = False
            self.reason = 'not_selected'
            return False
        identity = [row for row in rows if row.get('pin') == self.pin]
        usable = [row for row in identity if row.get('available') is True and row.get('ws_url')]
        if len(usable) > 1:
            self.available = False
            self.reason = 'ambiguous'
            return False
        if len(usable) != 1:
            self.available = False
            if identity and not self.pin.startswith('bc-'):
                self.reason = 'panel_not_found'
            elif identity:
                self.reason = 'not_same_chat'
            else:
                self.reason = 'not_in_window'
            return False
        row = usable[0]
        target = row.get('target_id')
        if isinstance(target, str) and target and target != self.target_id:
            # Same chat identity under a new window target: safe, evidence-backed rebind.
            self.target_id = target
        self.title = row.get('title') or self.title or self.pin
        self.available = True
        self.reason = 'same_chat'
        return True

    def _stopped(self):
        from cli_dispatcher.automatic_send_auth import stopped
        return stopped() or (self.cancel is not None and self.cancel.is_set())

    def _halt(self):
        from cli_dispatcher.automatic_send_auth import stop
        stop()
        self.last_result = 'stopped'

    def _release(self, permit, result):
        if permit is not None:
            from cli_dispatcher.automatic_send_auth import redeem
            redeem(permit)
        self.last_result = result

    def _once(self, text, permit):
        from cli_dispatcher.automatic_send_auth import claim, redeem
        self.last_result = ''
        self.refusal_reason = ''
        if self._stopped():
            self._halt()
            return
        if not isinstance(text, str) or not text.strip() or not self.pin or not self.target_id:
            self.available = False
            self.reason = 'not_selected' if not self.pin else self.reason
            self._release(permit, 'no_destination')
            return
        verification_started = time.monotonic()
        try:
            rows = self.refresh_list()
        except Exception:
            self.rows = []
            self.available = False
            self.reason = 'cdp_down'
            self._release(permit, 'no_destination')
            return
        if not self._apply(rows):
            self._release(permit, 'no_destination')
            return
        self._timing('cursor_verified', seconds=time.monotonic()-verification_started)
        if self._stopped():
            self._halt()
            return
        if permit is None:
            permit = claim()
        if not redeem(permit):
            self.last_result = 'stopped' if self._stopped() else 'disarmed'
            if self.last_result == 'stopped':
                self._halt()
            return
        if self._stopped():
            self._halt()
            return
        from bridge.adapters.cdp_cursor import _CLICK_SEND_JS, _INSERT_JS_TMPL
        from bridge.cdp.background import background_page

        row = next(item for item in rows if item.get('pin') == self.pin and item.get('target_id') == self.target_id and item.get('ws_url'))
        # Scope both insert and click to the selected chat's shell (data-glass-agent-id
        # == pin). If that shell is not uniquely present, the JS refuses rather than
        # typing into any other visible Cursor composer.
        pin_literal = json.dumps(self.pin)
        insert_js = _INSERT_JS_TMPL.format(text=json.dumps(text)).replace(
            'const cursorPromptPin = null;', 'const cursorPromptPin = ' + pin_literal + ';', 1)
        click_js = (_CLICK_SEND_JS
                    .replace('const expected = null;', 'const expected = ' + json.dumps(text) + ';', 1)
                    .replace('const cursorPromptPin = null;', 'const cursorPromptPin = ' + pin_literal + ';', 1))
        client = None
        try:
            connected = time.monotonic()
            client = self.open_client(row)
            with background_page(client):
                self._timing('cursor_connected', seconds=time.monotonic()-connected)
                if self._stopped():
                    self._halt()
                    return
                inserted_at = time.monotonic()
                inserted = client.evaluate(insert_js, await_promise=False, timeout=30)
                self._timing('cursor_inserted', seconds=time.monotonic()-inserted_at,
                             confirmed=isinstance(inserted, dict) and inserted.get('ok') is True)
                self.inserts += 1
                if not isinstance(inserted, dict) or not inserted.get('ok'):
                    reason = inserted.get('reason') if isinstance(inserted, dict) else None
                    self.refusal_reason = {
                        'panel_not_found': 'panel_not_found',
                        'panel_ambiguous': 'panel_ambiguous',
                        'no editable Prompt': 'prompt_not_found',
                        'composer_draft': 'draft_exists',
                    }.get(reason, 'unexpected_reply') if isinstance(reason, str) else 'unexpected_reply'
                    self.last_result = 'refused'
                    return
                if self.settle:
                    time.sleep(self.settle)
                self._timing('cursor_settled', configured_seconds=self.settle)
                if self._stopped():
                    self._halt()
                    return
                try:
                    send_started = time.monotonic()
                    result = client.evaluate(click_js, await_promise=False, timeout=15)
                except Exception:
                    self._timing('cursor_send_ack', seconds=time.monotonic()-send_started, confirmed=False)
                    self.sends += 1
                    self.last_result = 'uncertain'
                    return
                self.sends += 1
                clicked = isinstance(result, dict) and result.get('clicked') is True
                self._timing('cursor_send_ack', seconds=time.monotonic()-send_started,
                    confirmed=clicked and result.get('ok') is True)
                if clicked and result.get('ok') is True:
                    self.last_result = 'sent'
                    return
                # A structured reply with clicked:false is proof Send was never pressed:
                # a deterministic not-sent (safe to retry a fresh capture), not the
                # blocking "uncertain" that wedges the inbox. Keep the reason.
                if isinstance(result, dict) and result.get('clicked') is False:
                    reason = result.get('reason')
                    self.refusal_reason = reason if isinstance(reason, str) and reason else 'send_not_clicked'
                    self.last_result = 'refused'
                    return
                self.last_result = 'uncertain'
        finally:
            closer = getattr(client, 'close', None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(data, dict):
            return
        pin = data.get('pin')
        target = data.get('target_id')
        if pin == '' and target == '':
            return
        if not isinstance(pin, str) or not _TOKEN.fullmatch(pin) or not isinstance(target, str) or not _TOKEN.fullmatch(target):
            self.reason = 'not_same_chat'
            return
        self.pin = pin
        self.target_id = target
        title = data.get('title')
        self.title = title if isinstance(title, str) else pin
        self.available = False
        self.reason = 'not_checked'

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            dict(version=1, pin=self.pin, target_id=self.target_id, title=self.title),
            ensure_ascii=False,
        )
        temporary = self.path.with_suffix('.json.tmp')
        temporary.write_text(payload, encoding='utf-8')
        temporary.replace(self.path)
