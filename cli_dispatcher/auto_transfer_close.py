"""Owner-only abandonment of pre-click CDP or one audited pre-Popen ACP failure.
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


# This is an audited historical pre-Popen failure, NOT a general rule that a
# consume exception proves non-delivery. Other ACP failures remain uncertain.
ACP_PRELAUNCH_CASE = dict(
    attempt_id='7269d9f8a49e442e864185e75aea9b31',
    task_id='df92b653-5e50-4ade-b206-db88d88d3423',
    message_id='0bf2c0be-4cbe-4ac6-ae89-03d74317735c',
    payload_sha256='27ac65dfa742425485aea68881fbc37774c1f80e1617aad301937bc8c0f07f18',
    source_identity='chatgpt|pin=6af2fef3-3c7c-83ed-80c8-b1e374a3d37f',
    recipient_identity='acp:bridge|hidden',
    exception_text='Не разрешён этот текст/повтор ACP-пары',
)

# Audited GPT-return ACK timeout. Cursor CLI already resolved ok. Do not mark
# this send as not_attempted and do not retry paste_and_send.
GPT_RETURN_ACK_CASE = dict(
    attempt_id='c0b8172775a8469288630be3be5680ca',
    task_id='b4f0855a-03ad-4376-a236-bb130621a7db',
    message_id='59a04f4f-2bed-4d41-bb0c-c990b62808db',
    cursor_attempt_id='46659260abe74a63895e767f5e02e7f3',
    payload='BRIDGE_OK c47e29b801f64aa5b3d09c728ef1456a',
    payload_sha256='68e248751d609ad8d1ddc6fc33458e6a88d2cbdf3555541d766f4dcb93a47876',
    source_identity='acp:bridge|hidden',
    recipient_identity='chatgpt|pin=6af2fef3-3c7c-83ed-80c8-b1e374a3d37f',
    exception_prefix='ChatGPT phase=ack: CDP result lost',
)


class UnsentClosure:
    def __init__(self,state_path,journal_path,selection,inspect_cursor,guard,*,acp_attempt_id=None,
                 gpt_return_attempt_id=None):
        if acp_attempt_id and gpt_return_attempt_id:
            raise ValueError('Один тип завершения за раз')
        self.state_path=Path(state_path);self.journal_path=Path(journal_path)
        self.selection=selection;self.inspect_cursor=inspect_cursor;self.guard=guard
        self.preview=None;self.cancelled=threading.Event()
        self.acp_attempt_id=acp_attempt_id
        self.gpt_return_attempt_id=gpt_return_attempt_id

    def _acp_evidence(self,data,record):
        case=ACP_PRELAUNCH_CASE
        if (self.acp_attempt_id!=case['attempt_id'] or record.operation_id!=case['attempt_id']
                or data.get('operation_id')!=case['task_id'] or data.get('command_id')!=case['message_id']
                or sha(record.send_payload)!=case['payload_sha256']
                or record.source_identity!=case['source_identity']
                or record.recipient_identity!=case['recipient_identity']
                or record.exception_text!=case['exception_text']
                or data.get('error')!=case['exception_text']):
            raise ValueError('Это не точная проверенная ACP-попытка; uncertain сохраняется')
        if data.get('dispatch') or data.get('cli_launched_operation_id'):
            raise ValueError('Есть признак возможного запуска/доставки; uncertain сохраняется')
        if any(h.get('event') in ('sending_cursor','sending_gpt','local_cli_result') and
               h.get('operation_id',case['task_id'])==case['task_id'] for h in data['history']):
            raise ValueError('Есть свидетельство исполнения; uncertain сохраняется')
        if record.phase not in ('inflight','resolved'):
            raise ValueError('Недопустимая фаза ACP-попытки')
        return dict(kind='audited_acp_double_consume_pre_popen',fix_commit='2b3b750',
                    attempt_id=record.operation_id,task_id=data['operation_id'],
                    message_id=data['command_id'],payload_sha256=sha(record.send_payload),
                    source_identity=record.source_identity,recipient_identity=record.recipient_identity)

    def _gpt_return_evidence(self,data,record,records):
        case=GPT_RETURN_ACK_CASE
        exception=record.exception_text or ''
        if (self.gpt_return_attempt_id!=case['attempt_id'] or record.operation_id!=case['attempt_id']
                or data.get('operation_id')!=case['task_id'] or data.get('command_id')!=case['message_id']
                or data.get('dispatch')!=case['cursor_attempt_id']
                or data.get('cli_launched_operation_id')!=case['task_id']
                or data.get('recipient')!='GPT'
                or record.send_payload!=case['payload'] or sha(record.send_payload)!=case['payload_sha256']
                or record.source_identity!=case['source_identity']
                or record.recipient_identity!=case['recipient_identity']
                or not exception.startswith(case['exception_prefix'])
                or 'refuse retry' not in exception):
            raise ValueError('Это не точная GPT-попытка с потерянным ACK; uncertain сохраняется')
        if record.result=='not_attempted' or record.manual_outcome:
            raise ValueError('Статус отправки уже изменён; uncertain сохраняется')
        if record.phase not in ('inflight','resolved'):
            raise ValueError('Недопустимая фаза GPT-попытки')
        cursor=next((r for r in records if r.operation_id==case['cursor_attempt_id']),None)
        if (cursor is None or cursor.phase!='resolved' or cursor.result!='ok'
                or cursor.recipient_identity!='acp:bridge|hidden'):
            raise ValueError('Успех Cursor-ноги не подтверждён журналом; uncertain сохраняется')
        if not any(h.get('event')=='sending_cursor' and h.get('attempt')==case['cursor_attempt_id']
                   for h in data['history']):
            raise ValueError('Нет записи sending_cursor; uncertain сохраняется')
        return dict(kind='audited_gpt_return_ack_timeout',attempt_id=record.operation_id,
                    task_id=data['operation_id'],message_id=data['command_id'],
                    cursor_attempt_id=case['cursor_attempt_id'],cursor_result='ok',
                    payload_sha256=sha(record.send_payload),send_attempted=True,
                    ack_confirmed=False,source_identity=record.source_identity,
                    recipient_identity=record.recipient_identity)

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
        if self.gpt_return_attempt_id is not None:
            matches=[r for r in records if r.operation_id==self.gpt_return_attempt_id]
            if len(matches)!=1:raise ValueError('Связь task → journal не доказана однозначно')
            record=matches[0]
            self._gpt_return_evidence(data,record,records)
            pin=record.recipient_identity.removeprefix('chatgpt|pin=')
            chosen=dict(gpt_pin=pin,cursor_pin='acp:bridge')
        else:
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
        if self.gpt_return_attempt_id is not None:
            pass
        elif self.acp_attempt_id is not None:
            self._acp_evidence(data,record)
            # Closing an old operation must not navigate/reselect current chats.
            chosen=dict(gpt_pin=record.source_identity.removeprefix('chatgpt|pin='),cursor_pin='acp:bridge')
        else:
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
        if intent and intent.get('task_id')!=data['operation_id']:
            if self.gpt_return_attempt_id is None:
                raise ValueError('Повреждён intent завершения')
            intent=None
        if record.phase=='resolved':
            if not intent or record.manual_outcome!='abandoned' or record.manual_note!=intent.get('journal_note'):
                raise ValueError('Journal уже завершён другим действием')
        elif record.result!='uncertain':raise ValueError('Journal не в ожидаемом uncertain')
        if intent and (intent.get('task_id')!=data['operation_id'] or intent.get('attempt_id')!=record.operation_id or intent.get('payload_sha256')!=sha(record.send_payload)):
            raise ValueError('Повреждён intent завершения')
        return data,record,chosen

    def _evidence(self,data,record,chosen):
        if self.gpt_return_attempt_id is not None:
            db=sqlite3.connect(self.journal_path.resolve().as_uri()+'?mode=ro',uri=True)
            db.row_factory=sqlite3.Row
            try:records=[OperationRecord.from_row(r) for r in db.execute('SELECT * FROM send_operations')]
            finally:db.close()
            return self._gpt_return_evidence(data,record,records)
        if self.acp_attempt_id is not None:
            return self._acp_evidence(data,record)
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
        if self.gpt_return_attempt_id is not None:
            public.update(kind='gpt_return_ack',result_text=record.send_payload,
                summary='Cursor уже вернул результат. Отправка в GPT была начата, ACK не подтверждён. Закрыть без повтора Send/CLI. Текст ответа сохранится в Bridge.')
        elif self.acp_attempt_id is not None:
            public['summary']='Проверенная ACP-ошибка двойного consume до Popen (исправление 2b3b750). Завершить как abandoned без запуска и повторов.'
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
        if intent and intent.get('task_id')!=data['operation_id']:
            intent=None
        if intent is None:
            resolution_id=str(uuid.uuid4())
            prefix='auto_transfer_gpt_return_ack_v1:' if self.gpt_return_attempt_id else 'auto_transfer_unsent_v1:'
            intent=dict(resolution_id=resolution_id,task_id=data['operation_id'],attempt_id=record.operation_id,
                payload_sha256=sha(record.send_payload),evidence_sha256=digest(evidence),owner_confirmed_at=time.time(),
                journal_note=prefix+resolution_id+':'+data['operation_id']+':'+sha(record.send_payload))
            data['unsent_resolution']=intent
            if self.gpt_return_attempt_id is not None:
                intent.update(evidence_kind='audited_gpt_return_ack_timeout',send_attempted=True,ack_confirmed=False)
            elif self.acp_attempt_id is not None:
                intent['evidence_kind']='audited_acp_double_consume_pre_popen'
                intent['fix_commit']='2b3b750'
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
        if self.gpt_return_attempt_id is not None:
            data.update(return_text=record.send_payload,gpt_return_status='unconfirmed',
                        gpt_return_detail='Отправка в GPT была начата, ACK не подтверждён. Повтор запрещён.')
        event='owner_closed_unconfirmed_gpt_return' if self.gpt_return_attempt_id else 'owner_abandoned_unsent'
        if not any(h.get('event')==event and h.get('resolution_id')==intent['resolution_id'] for h in data['history']):
            data['history'].append(dict(event=event,**intent))
        write_state(self.state_path,json.dumps(data,ensure_ascii=False))
        message=('Попытка закрыта. Отправка в GPT была начата, ACK не подтверждён. Повтор запрещён. Ответ Cursor сохранён в Bridge.'
                 if self.gpt_return_attempt_id else
                 'Попытка завершена без отправки. Старый payload запрещён навсегда; черновик не изменён.')
        return dict(state='stopped',closure_outcome='abandoned',operation_id=data['operation_id'],attempt_id=record.operation_id,
            preview=None,live_available=False,permitted=False,return_text=data.get('return_text',''),
            gpt_return_status=data.get('gpt_return_status'),message=message)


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
