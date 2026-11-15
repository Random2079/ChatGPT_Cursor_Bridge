"""Explicit owner-only abandonment of a proven pre-click Cursor failure.
No send adapters, grants, journal reconciliation or writes during preview.
"""
import ast
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid

from bridge.send_journal import SendJournal, ManualOutcome
from bridge.send_journal.store import OperationRecord, operation_fingerprint, _pid_alive, _is_unresolved_row
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.auto_transfer import addressed_command, sha


def digest(data):
    return sha(json.dumps(data,sort_keys=True,ensure_ascii=False))


class UnsentClosure:
    def __init__(self,state_path,journal_path,selection,inspect_cursor,guard):
        self.state_path=Path(state_path);self.journal_path=Path(journal_path)
        self.selection=selection;self.inspect_cursor=inspect_cursor;self.guard=guard
        self.preview=None;self.cancelled=threading.Event()

    def cancel(self):
        self.cancelled.set();self.preview=None

    def _load(self):
        data=json.loads(self.state_path.read_text(encoding='utf-8'))
        if data.get('version')!=1 or data.get('state') not in ('uncertain','finalizing_unsent'):
            raise ValueError('Нет незавершённой uncertain-попытки')
        if not all(isinstance(data.get(k),list) for k in ('history','seen','used_payloads')):
            raise ValueError('Непроверенное состояние; сброс запрещён')
        if not any(h.get('event')=='owner_consent' and h.get('operation_id')==data.get('operation_id') for h in data['history']) or not any(h.get('event')=='consume' and h.get('message_id')==data.get('command_id') for h in data['history']):
            raise ValueError('Связь операции с исходным разрешением/сообщением не доказана')
        db=sqlite3.connect(self.journal_path.resolve().as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row
        try:records=[OperationRecord.from_row(r) for r in db.execute('SELECT * FROM send_operations')]
        finally:db.close()
        candidates=[]
        for r in records:
            if sha(r.send_payload)!=data.get('command_sha256'):continue
            raw=r.raw_source_response.split('\n',1)
            if len(raw)!=2 or raw[0]!=data.get('command_id'):continue
            if addressed_command(raw[1])!=r.send_payload:continue
            candidates.append(r)
        if len(candidates)!=1:raise ValueError('Связь task → journal не доказана однозначно')
        record=candidates[0]
        if record.owner_pid and _pid_alive(record.owner_pid):raise ValueError('Попыткой ещё владеет живой процесс')
        if any(r.operation_id!=record.operation_id and _is_unresolved_row(r.phase,r.result) for r in records):
            raise ValueError('Есть другая незавершённая journal-попытка')
        try:failure=ast.literal_eval((record.exception_text or '').split('Cursor send failed: ',1)[1])
        except Exception:raise ValueError('Нет сохранённого доказательства отказа до Send')
        if not isinstance(failure,dict) or failure.get('clicked') is not False or failure.get('reason')!='composer_changed_before_click':
            raise ValueError('Недоставка не доказана; uncertain сохраняется')
        match=re.fullmatch(r'cursor\|port=9226\|target=([^|]+)\|chat=([^|]+)',record.recipient_identity)
        source=re.fullmatch(r'chatgpt\|pin=([^|]+)',record.source_identity)
        if not match or not source:raise ValueError('Native pins журнала не подтверждены')
        chosen=self.selection()
        if chosen.get('cursor_pin')!=match[2] or chosen.get('gpt_pin')!=source[1]:
            raise ValueError('Выбран другой чат; завершение запрещено')
        intent=data.get('unsent_resolution')
        if record.phase=='resolved':
            if not intent or record.manual_outcome!='abandoned' or record.manual_note!=intent.get('journal_note'):
                raise ValueError('Journal уже завершён другим действием')
        elif record.result!='uncertain':raise ValueError('Journal не в ожидаемом uncertain')
        if intent and (intent.get('task_id')!=data['operation_id'] or intent.get('attempt_id')!=record.operation_id or intent.get('payload_sha256')!=sha(record.send_payload)):
            raise ValueError('Повреждён intent завершения')
        return data,record,chosen

    def _evidence(self,data,record,chosen):
        evidence=self.inspect_cursor(chosen,record.send_payload,data['operation_id'],record.operation_id)
        required=('native_pin_verified','draft_exact','history_complete','payload_absent','ids_absent','idle')
        if any(evidence.get(k) is not True for k in required) or evidence.get('pin')!=chosen['cursor_pin']:
            raise ValueError('Недостаточно свежих доказательств недоставки; блокировка сохранена')
        return evidence

    def prepare(self):
        self.guard();self.cancelled.clear();self.preview=None
        data,record,chosen=self._load();evidence=self._evidence(data,record,chosen)
        if self.cancelled.is_set():raise ValueError('Проверка отменена Stop')
        public=dict(preview_id=str(uuid.uuid4()),task_id=data['operation_id'],attempt_id=record.operation_id,
            payload_sha256=sha(record.send_payload),cursor_pin=chosen['cursor_pin'],gpt_pin=chosen['gpt_pin'],
            summary='Send не был нажат; точный payload остаётся черновиком; в истории отправки нет. Черновик сохранится.')
        self.preview=dict(public=public,state_hash=digest(data),record_hash=operation_fingerprint(record),
            selection_hash=digest(chosen),evidence_hash=digest(evidence),expires=time.monotonic()+120)
        return public

    def confirm(self,preview_id,consent):
        self.guard();p=self.preview
        if consent is not True or not p or p['public']['preview_id']!=preview_id or time.monotonic()>p['expires'] or self.cancelled.is_set():
            raise ValueError('Нужно новое отдельное подтверждение владельца')
        self.preview=None  # One confirmation is consumed even if verification fails.
        data,record,chosen=self._load()
        if (digest(data)!=p['state_hash'] or operation_fingerprint(record)!=p['record_hash'] or digest(chosen)!=p['selection_hash']):
            raise ValueError('Preview устарел; выполните проверку заново')
        evidence=self._evidence(data,record,chosen)
        if digest(evidence)!=p['evidence_hash'] or self.cancelled.is_set():raise ValueError('Фактическое состояние изменилось или Stop')
        latest,latest_record,latest_selection=self._load()
        if (digest(latest)!=p['state_hash'] or operation_fingerprint(latest_record)!=p['record_hash']
                or digest(latest_selection)!=p['selection_hash']):
            raise ValueError('Состояние изменилось во время проверки; завершение запрещено')
        intent=data.get('unsent_resolution')
        if intent is None:
            resolution_id=str(uuid.uuid4())
            intent=dict(resolution_id=resolution_id,task_id=data['operation_id'],attempt_id=record.operation_id,
                payload_sha256=sha(record.send_payload),evidence_sha256=digest(evidence),owner_confirmed_at=time.time(),
                journal_note='auto_transfer_unsent_v1:'+resolution_id+':'+data['operation_id']+':'+sha(record.send_payload))
            data['unsent_resolution']=intent
        intent.setdefault('confirmations',[]).append(dict(at=time.time(),preview_id=preview_id,evidence_sha256=digest(evidence)))
        # Durable block and replay tombstones BEFORE changing the shared journal.
        data['state']='finalizing_unsent'
        data['used_payloads']=list(dict.fromkeys(data['used_payloads']+[sha(record.send_payload)]))
        data['seen']=list(dict.fromkeys(data['seen']+[data['command_id']]))
        data['abandoned_operation_ids']=list(dict.fromkeys(data.get('abandoned_operation_ids',[])+[data['operation_id'],record.operation_id]))
        write_state(self.state_path,json.dumps(data,ensure_ascii=False))
        if self.cancelled.is_set():raise ValueError('Stop: завершение приостановлено, повтор отправки запрещён')
        if record.phase!='resolved':
            journal=SendJournal(self.journal_path)
            try:journal.manual_resolve(record.operation_id,ManualOutcome.ABANDONED,intent['journal_note'],
                expected_fingerprint=p['record_hash'],cancelled=self.cancelled.is_set)
            finally:journal.close()
        if self.cancelled.is_set():raise ValueError('Stop после journal; требуется повторная проверка завершения')
        data.update(state='stopped',recipient='',error='',closure_outcome='abandoned')
        if not any(h.get('event')=='owner_abandoned_unsent' and h.get('resolution_id')==intent['resolution_id'] for h in data['history']):
            data['history'].append(dict(event='owner_abandoned_unsent',**intent))
        write_state(self.state_path,json.dumps(data,ensure_ascii=False))
        return dict(state='stopped',closure_outcome='abandoned',operation_id=data['operation_id'],attempt_id=record.operation_id,
            preview=None,live_available=False,permitted=False,message='Попытка завершена без отправки. Старый payload запрещён навсегда; черновик не изменён.')


def inspect_cursor_unsent(selection,payload,task_id,attempt_id):
    """Fresh selected native shell + indexed local history; no UI actions."""
    import os
    from bridge.cdp.discover import list_cursor_workbenches
    from bridge.cdp.client import SyncCdp
    from bridge.cdp.background import background_page
    from bridge.adapters.cdp_cursor import _CURSOR_COMPOSER_HELPERS
    pin=selection['cursor_pin']
    targets=[t for t in list_cursor_workbenches(9226) if t.target_id==selection.get('cursor_target_id')]
    if len(targets)!=1:raise ValueError('Выбранный Cursor target недоступен')
    client=SyncCdp(targets[0].ws_url,enable_runtime=False)
    script='(()=>{'+_CURSOR_COMPOSER_HELPERS+'const pin='+json.dumps(pin)+r""";
    const visible=e=>{for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);if(n.hidden||n.hasAttribute('data-keep-alive-hidden')||n.hasAttribute('inert')||n.getAttribute('aria-hidden')==='true'||s.display==='none'||s.visibility==='hidden')return false;}return !!e.getClientRects().length;};
    const shells=[...document.querySelectorAll('.agent-panel-conversation-shell[data-glass-agent-id]')].filter(e=>e.getAttribute('data-glass-agent-id')===pin&&visible(e));
    if(shells.length!==1)return {verified:false};const shell=shells[0];
    const editors=[...shell.querySelectorAll('[aria-label="Prompt"]')].filter(visible);
    if(editors.length!==1||editors[0].getAttribute('data-sidebar-file-drop-editor-agent-id')!==pin||shell.closest('.agent-panel')?.getAttribute('data-glass-agent-id')!==pin)return {verified:false};
    const busy=[...shell.querySelectorAll('button')].some(e=>visible(e)&&!e.disabled&&e.closest('.ui-prompt-input,.agent-prompt-input-root,.ui-prompt-input-submit-button')&&!e.closest('.human-message-action-slot,.composer-human-message')&&/^stop/i.test(e.getAttribute('aria-label')||''));
    const roles=[...shell.querySelectorAll('[data-message-role],[data-role="human"],[data-role="ai"]')];
    const texts=roles.filter(e=>!roles.some(p=>p!==e&&p.contains(e))).map(e=>e.innerText||e.textContent||'');
    return {verified:true,draft:readPromptText(editors[0]),busy,texts};})()"""
    try:
        with background_page(client):dom=client.evaluate(script,await_promise=False,timeout=4)
    finally:client.close()
    if dom.get('verified') is not True:raise ValueError('Откройте выбранный Bridge Test; его native pin/composer не подтверждены')
    path=Path(os.environ['APPDATA'])/'Cursor'/'User'/'globalStorage'/'state.vscdb'
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        db.execute('BEGIN')
        row=db.execute('SELECT value FROM cursorDiskKV WHERE key=?',('composerData:'+pin,)).fetchone()
        if not row:raise ValueError('Нет локальной истории выбранного native chat ID')
        model=json.loads(row[0]);prefix='bubbleId:'+pin+':'
        records=[json.loads(r[0]) for r in db.execute('SELECT value FROM cursorDiskKV WHERE key>=? AND key<?',(prefix,prefix+'\uffff'))]
    finally:db.close()
    if model.get('composerId')!=pin or model.get('hasLoaded') is not True or model.get('status')!='completed':
        raise ValueError('Локальная история Cursor не подтверждена/не завершена')
    if not records or any(r.get('type') not in (1,2) or r.get('type')==1 and not isinstance(r.get('text'),str) for r in records):
        raise ValueError('Неполная/неизвестная локальная история; недоставка не доказана')
    texts=dom['texts']+[r.get('text','') for r in records if isinstance(r.get('text',''),str)]
    normalized=payload.replace('\r\n','\n').strip()
    absent=not any(normalized in t.replace('\r\n','\n').strip() for t in texts)
    return dict(pin=pin,target_id=targets[0].target_id,native_pin_verified=True,
        draft_exact=dom['draft'].encode('utf-8')==payload.encode('utf-8'),history_complete=True,payload_absent=absent,
        ids_absent=not any(task_id in t or attempt_id in t for t in texts),
        idle=not dom['busy'] and not model.get('generatingBubbleIds') and not model.get('queueItems'),
        draft_sha256=sha(dom['draft']),history_sha256=digest(sorted((r.get('bubbleId',''),sha(r.get('text',''))) for r in records)),
        dom_history_sha256=digest(dom['texts']))
