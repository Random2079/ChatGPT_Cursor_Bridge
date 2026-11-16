"""Pinned CDP transport for ONE approved command/report. No OS focus calls.

Unknown DOM/chat identity fails closed; target title is never a chat pin.
"""
import json
from pathlib import Path
import threading
import time
import uuid
import re
from copy import deepcopy

from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
from bridge.cdp.background import background_page
from bridge.cdp.discover import list_chatgpt_chats, list_cursor_workbenches as list_cursor_targets
from bridge.send_journal import SendJournal
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.auto_transfer import OfflineAutoTransfer, Message, addressed_command, sha
from cli_dispatcher.auto_transfer_authorization import AutoTransferAuthorization


from cli_dispatcher.auto_transfer_dom import snapshot_js


class UnreadableTurn(AdapterAmbiguity):
    def __init__(self, pin, reason, message_id):
        self.pin = pin
        super().__init__(f'Чат подтверждён, но содержимое сообщения не прочитано: {reason}; message={message_id or "unknown"}')


class PinnedCdp:
    """Revalidate pin in the SAME JS evaluation as every old adapter action."""
    def __init__(self, raw, endpoint):
        self.raw, self.endpoint = raw, endpoint

    def evaluate(self, expression, **kwargs):
        if self.endpoint.owner.cancel.is_set():
            raise AdapterAmbiguity('Stop автопередачи')
        if self.endpoint.owner.auth:
            self.endpoint.owner.auth.require_active()
        check = snapshot_js(self.endpoint.kind,self.endpoint.pin if self.endpoint.kind=='cursor' else None)
        if self.endpoint.kind=='cursor':
            expression=expression.replace('const cursorPromptPin = null;','const cursorPromptPin = '+json.dumps(self.endpoint.pin)+';',1)
        guarded = ('(()=>{const check='+check+';if((!check.ok&&!check.identity_verified)||check.pin!=='+json.dumps(self.endpoint.pin)
                   +')throw new Error("auto_transfer_pin_unverified expected="+'+json.dumps(self.endpoint.pin)
                   +'+" actual="+(check.actualPin||check.pin||check.reason));'
                   +'if(!check.ok)throw new Error("auto_transfer_content_unverified pin="+check.pin+" reason="+check.reason+" message="+(check.messageId||"unknown"));return ('+expression+');})()')
        return self.raw.evaluate(guarded, **kwargs)

    def call(self, *args, **kwargs):
        if not args or args[0] != 'Emulation.setFocusEmulationEnabled':
            raise AdapterAmbiguity('Автопередача не активирует окна/вкладки')
        return self.raw.call(*args, **kwargs)

    def close(self):
        self.raw.close()


class CdpEndpoint:
    def __init__(self, target, owner):
        from bridge.adapters.cdp_cursor import CursorCdpAdapter
        from cli_dispatcher.providers.chrome_adapter import DispatcherChatGPTAdapter
        self.kind, self.target, self.owner = target.kind, target, owner
        self.adapter = (CursorCdpAdapter(target) if target.kind == 'cursor' else DispatcherChatGPTAdapter(target))
        self.messages = []
        self.ack = None
        self.dispatch = None
        self.pin = None
        self.expected_pin=getattr(owner,'connect_cursor_pin',None) if target.kind=='cursor' else None
        try:
            initial = self.read()
            if target.kind == 'chatgpt':
                from bridge.adapters.chatgpt_guard import extract_conversation_id
                expected = extract_conversation_id(target.url)
                if not expected or initial['pin'] != expected:
                    raise AdapterAmbiguity(f"Выбранный GPT-чат изменился: expected={expected}; actual={initial['pin']}")
            self.pin = initial['pin']
            self.adapter._cdp = PinnedCdp(self.adapter._cdp, self)
            if target.kind=='cursor':
                def selected_snapshot():
                    data=self.read()
                    return dict(data,hasPrompt=True,promptDraft=data['draft'])
                self.adapter._snapshot_reader=selected_snapshot
        except Exception:
            self.adapter.close()
            raise
        self.journal_identity = ('chatgpt|pin='+self.pin if self.kind == 'chatgpt'
            else f'cursor|port={target.port}|target={target.target_id}|chat={self.pin}')

    def read(self):
        cdp = self.adapter._cdp
        if self.kind == 'chatgpt' and isinstance(cdp, PinnedCdp):
            # This expression is the read itself. Wrapping it performs two DOM
            # reads and turns a structured content failure into a JS exception.
            if self.owner.cancel.is_set():
                raise AdapterAmbiguity('Stop автопередачи')
            if self.owner.auth:
                self.owner.auth.require_active()
            cdp = cdp.raw
        with background_page(cdp):
            data = cdp.evaluate(snapshot_js(self.kind,self.pin or self.expected_pin), await_promise=False, timeout=3)
        if (not isinstance(data, dict) or data.get('ok') is not True or not isinstance(data.get('pin'), str)
                or type(data.get('streaming')) is not bool or not isinstance(data.get('draft'), str)
                or not isinstance(data.get('rows'), list) or not data['rows']):
            reason=str(data.get('reason','invalid_snapshot') if isinstance(data,dict) else 'invalid_snapshot')
            if isinstance(data,dict) and data.get('expectedPin'):
                reason+=f"; expected={data['expectedPin']}; actual={data.get('actualPin','unknown')}"
            if isinstance(data,dict) and data.get('identity_verified') and isinstance(data.get('pin'),str) and (self.pin is None or data['pin']==self.pin):
                raise UnreadableTurn(data['pin'], reason, data.get('messageId'))
            raise AdapterAmbiguity('Не подтверждён чат/завершённость: '+reason)
        if self.pin is not None and data['pin'] != self.pin:
            raise AdapterAmbiguity(f"Изменился pin автопередачи: expected={self.pin}; actual={data['pin']}")
        seen = set()
        for row in data['rows']:
            if (not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']
                    or row['id'] in seen or row.get('role') not in ('assistant','user')
                    or not isinstance(row.get('text'), str)
                    or ('complete' in row and type(row['complete']) is not bool)):
                raise AdapterAmbiguity('Неоднозначный native message ID')
            if row.get('complete') is False:
                data['streaming']=True
            seen.add(row['id'])
        return data

    def deliver(self, text, delivery_id, on_adapter_start=None):
        from bridge.host_send_gate import bound_submit
        from cli_dispatcher.auto_transfer import GptReturnHeld, SendNotAttempted
        auth = self.owner.auth
        if auth is None:
            raise SendNotAttempted('Нет owner-разрешения')
        self.owner.check_legacy()
        before = self.read()
        grant = self.owner.engine.grant if self.owner.engine else None
        baseline = {r['id'] for r in before['rows']}
        leg = 'cursor' if self.kind == 'cursor' else 'gpt'
        if leg == 'gpt':
            return self._deliver_gpt_draft(text, delivery_id, before, grant, auth, on_adapter_start)
        if before['streaming'] or before['draft']:
            raise SendNotAttempted('Генерация или черновик: не перезаписываю')
        auth.require_payload(text)
        if on_adapter_start:
            on_adapter_start()
        with bound_submit(auth, payload=text), background_page(self.adapter._cdp):
            self.adapter.paste_and_send(text)
        deadline = time.monotonic()+10
        while time.monotonic()<deadline:
            if self.owner.cancel.wait(.1):
                raise AdapterSendUncertain('Stop после попытки отправки')
            data = self.read()
            users = [r for r in data['rows'] if r['id'] not in baseline and r['role']=='user']
            if len(users)>1 or (users and users[0]['text'] != text):
                raise AdapterSendUncertain('Неоднозначный ACK CDP: повтор запрещён')
            if users:
                self.ack, self.dispatch = users[0]['id'], delivery_id
                return
        raise AdapterSendUncertain('CDP ACK timeout: повтор запрещён')

    def _deliver_gpt_draft(self, text, delivery_id, before, grant, auth, on_adapter_start):
        """Auto Transfer only: insert Cursor answer into Main composer — never Send."""
        from bridge.host_send_gate import bound_submit
        from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain as Lost
        from cli_dispatcher.auto_transfer import GptReturnHeld, SendNotAttempted

        self.gpt_return_status = None
        if auth.consumed != {'cursor'}:
            raise SendNotAttempted('Возврат в GPT до успешной ноги Cursor запрещён')
        if grant and grant.get('source_chat_pin') and before.get('pin') != grant['source_chat_pin']:
            raise GptReturnHeld('awaiting_action', 'Исходный GPT-чат недоступен или pin не совпал; ответ сохранён в Bridge')
        if grant and grant.get('gpt_pin') and before.get('pin') != grant['gpt_pin']:
            raise GptReturnHeld('awaiting_action', 'Pin GPT-чата изменился; ответ сохранён в Bridge')
        if before.get('streaming'):
            raise GptReturnHeld('awaiting_action', 'GPT ещё отвечает; ответ сохранён в Bridge')
        if before.get('draft'):
            raise GptReturnHeld('awaiting_action', 'Черновик Main непустой; ответ сохранён в Bridge, вставка не выполнялась')
        auth.leg, auth.return_payload = 'gpt', text
        auth.require_payload(text)
        if on_adapter_start:
            on_adapter_start()
        insert = getattr(self.adapter, 'insert_composer_draft', None)
        if not callable(insert):
            raise SendNotAttempted('Адаптер GPT не умеет вставку в черновик')
        try:
            with bound_submit(auth, payload=text), background_page(self.adapter._cdp):
                insert(text, cancel=self.owner.cancel.is_set)
        except GptReturnHeld:
            raise
        except (AdapterAmbiguity, Lost, RuntimeError, ValueError, TimeoutError) as exc:
            detail = str(exc)
            if 'composer_draft' in detail or 'черновик' in detail.lower():
                raise GptReturnHeld('awaiting_action', 'Черновик Main непустой; ответ сохранён в Bridge') from exc
            if 'mismatch' in detail.lower() or 'pin' in detail.lower():
                raise GptReturnHeld('awaiting_action', 'Вкладка/pin GPT не подтверждены; ответ сохранён в Bridge') from exc
            raise GptReturnHeld('unconfirmed', f'Вставку не удалось подтвердить; ответ сохранён в Bridge ({detail})') from exc
        # Confirm via read draft — never via new user-turn ACK (no Send).
        from bridge.adapters.chatgpt_send_js import normalize_composer_text
        try:
            after = self.read()
        except Exception as exc:
            raise GptReturnHeld('unconfirmed', f'После вставки не прочитан composer; ответ сохранён ({exc})') from exc
        if after.get('pin') != before.get('pin'):
            raise GptReturnHeld('unconfirmed', 'Pin изменился после вставки; ответ сохранён в Bridge')
        draft = normalize_composer_text(after.get('draft') or '')
        if draft != normalize_composer_text(text):
            raise GptReturnHeld('unconfirmed', 'Текст в черновике не совпал; ответ сохранён в Bridge')
        self.gpt_return_status = 'draft_inserted'
        self.dispatch = delivery_id
        self.ack = None  # No sent user turn — draft only.

    def refresh_report(self):
        data = self.read()
        ids = [r['id'] for r in data['rows']]
        if not self.ack or self.ack not in ids:
            raise AdapterAmbiguity('Потерян ACK Cursor; отчёт не подтверждён')
        after = data['rows'][ids.index(self.ack)+1:]
        if len(after)>1 or any(r['role']!='assistant' for r in after):
            raise AdapterAmbiguity('Cursor-чат изменился после задания')
        self.messages = [Message(self.pin,r['id'],i,'assistant',r['text'],not data['streaming'],self.dispatch)
                         for i,r in enumerate(after)]

    def close(self):
        self.adapter.close()


class CdpPairEngine(OfflineAutoTransfer):
    transport = 'cdp'
    live_available = True

    def __init__(self, directory, gpt, cursor, journal):
        self._initialize(directory,gpt,cursor,journal)

    def _save(self):
        write_state(self.path, json.dumps(self.data, ensure_ascii=False))


class CdpAutoTransfer:
    def __init__(self, directory: Path, *, legacy_check, endpoint_factory=CdpEndpoint, journal=None):
        self.directory, self.legacy_check = directory, legacy_check
        self.endpoint_factory = endpoint_factory
        self.journal = journal if journal is not None else SendJournal()
        self.engine = self.gpt = self.cursor = None
        self.cancel = threading.Event()
        self.auth = None
        self.worker = None
        self.command = None
        self.anchor = None
        self.baseline = []
        self.observing = False
        self.stable = None
        self.error = ''
        self.baseline_required=True
        self.observation_note=None

    @staticmethod
    def discover():
        choices, errors = [], []
        for kind, port, getter in [('chatgpt',9222,list_chatgpt_chats),('cursor',9226,list_cursor_targets)]:
            try:
                choices += [dict(key=f'{kind}:{t.target_id}',kind=kind,title=t.title,target_id=t.target_id) for t in getter(port)]
            except Exception as exc:
                errors.append(f'{kind} CDP :{port}: {type(exc).__name__}')
        return dict(choices=choices,errors=errors)

    def check_legacy(self):
        if not self.gpt or self.legacy_check(self.gpt.pin) is not True:
            raise AdapterAmbiguity('Старый journal/pending/uncertain блокирует передачу')

    def connect(self, gpt_key, cursor_key, *, expected_cursor_pin=None):
        if self.worker and self.worker.is_alive():
            raise ValueError('Сначала Stop')
        if self.engine:
            raise ValueError('Подключение уже выбрано. Нажмите «Отключить чаты», затем выберите новые.')
        targets = list_chatgpt_chats(9222)+list_cursor_targets(9226)
        chosen = []
        for key,kind in [(gpt_key,'chatgpt'),(cursor_key,'cursor')]:
            found = [t for t in targets if t.kind==kind and f'{kind}:{t.target_id}'==key]
            if len(found)!=1:
                raise ValueError('Точный выбранный CDP target не найден')
            chosen.append(found[0])
        try:
            self.cancel.clear()
            self.connect_cursor_pin=expected_cursor_pin
            self.gpt = self.endpoint_factory(chosen[0], self)
            self.cursor = self.endpoint_factory(chosen[1], self)
            if expected_cursor_pin is not None and self.cursor.pin!=expected_cursor_pin:
                raise ValueError(f'Cursor-чат изменился: expected={expected_cursor_pin}; actual={self.cursor.pin}')
            self.check_legacy()
            if self.journal.find_blocking_operation():
                raise ValueError('Общий journal содержит pending/uncertain')
            g,c=self.gpt.read(),self.cursor.read()
            if g['draft'] or c['draft'] or g['streaming'] or c['streaming']:
                raise ValueError('Сначала завершите генерацию/сохраните черновик')
            self.engine=CdpPairEngine(self.directory,self.gpt,self.cursor,self.journal)
            self.cursor_surface=c.get('surface') or 'active'
            # A safe idle connection records the current GPT history by itself.
            # That is not a Send grant. A saved boundary for this GPT pin is restored
            # and is not reset when only the Cursor chat changes.
            self._resume_or_create_baseline()
        except Exception:
            for endpoint in (self.gpt,self.cursor):
                if endpoint:endpoint.close()
            self.gpt=self.cursor=None
            raise
        return self.snapshot()

    def _resume_or_create_baseline(self):
        state=self.engine.data.get('state')
        if state not in ('idle','complete','stopped'):
            self.baseline=[];self.anchor=None;self.baseline_required=True;self.observing=False
            self.error_domain='baseline'
            self.error='Незавершённая попытка. Новую границу сам не ставлю и ничего не отправляю.'
            return
        receipts=[r for r in self.engine.data.get('observation_baselines') or []
                  if isinstance(r,dict) and r.get('gpt_pin')==self.gpt.pin and r.get('anchor_id')]
        if receipts:
            g=self.gpt.read()
            self.anchor=receipts[-1]['anchor_id']
            self.baseline=deepcopy(g['rows'])
            self.gpt.messages=[Message(self.gpt.pin,r['id'],i,r['role'],r['text'],True) for i,r in enumerate(self.baseline)]
            self.baseline_required=False;self.observing=True;self.error='';self.error_domain=''
            if self.anchor not in [r['id'] for r in g['rows']]:
                self.observation_note=dict(code='anchor_offscreen',message_id=self.anchor,
                    message='Старая граница сейчас не в загруженном куске GPT. Уже сохранённые задания не повторяю.')
            return
        self.initialize_baseline(self.gpt.pin,self.cursor.pin,confirm=True)

    def initialize_baseline(self,gpt_pin,cursor_pin,confirm=False):
        if confirm is not True or not self.engine or not self.gpt or not self.cursor:
            raise ValueError('Подтвердите установку границы для подключённых чатов')
        if (self.worker and self.worker.is_alive()) or self.engine.grant or (self.auth and not self.auth.revoked):
            raise ValueError('Сначала завершите передачу; baseline при отправке не меняется')
        if self.engine.data['state'] not in ('idle','complete','stopped'):
            raise ValueError('Незавершённая/uncertain-попытка блокирует baseline')
        if self.error and getattr(self,'error_domain','')!='baseline':raise ValueError('Сначала устраните ошибку подключения')
        if (gpt_pin,cursor_pin)!=(self.gpt.pin,self.cursor.pin):raise ValueError('Выбранные pin изменились')
        self.check_legacy()
        if self.journal.find_blocking_operation():raise ValueError('Journal pending/uncertain блокирует baseline')
        # A finished pair may retain its revoked authorization object. It must
        # never gate fresh read-only baseline probes or be reused as a grant.
        self.auth=None
        self.cancel.clear()
        g=self.gpt.read();c=self.cursor.read();fresh=self.gpt.read()
        if g!=fresh or g['pin']!=gpt_pin or c['pin']!=cursor_pin:
            raise ValueError('GPT изменился во время проверки. Повторите установку после завершения ответа')
        if g['streaming'] or g['draft'] or c['streaming'] or c['draft']:
            raise ValueError('Дождитесь завершения ответа и уберите черновик перед установкой границы')
        if not g['rows'] or g['rows'][-1]['role']!='assistant' or any(r.get('complete') is False for r in g['rows']):
            raise ValueError('Нужно последнее завершённое сообщение GPT')
        if self.cancel.is_set():raise ValueError('Stop: установка baseline отменена')
        with self.engine.lock:
            previous=deepcopy(self.engine.data)
            data=deepcopy(previous);ids=[r['id'] for r in g['rows']]
            ignored=[]
            for row in g['rows']:
                if row['role']!='assistant' or row.get('non_text'):continue
                try:body=addressed_command(row['text'])
                except ValueError:body=None
                if body is not None:ignored.append(sha(body))
            receipt=dict(id=uuid.uuid4().hex,gpt_pin=gpt_pin,cursor_pin=cursor_pin,
                gpt_target=self.gpt.target.target_id,cursor_target=self.cursor.target.target_id,
                anchor_id=ids[-1],skipped_ids=ids,ignored_payloads=ignored,at=time.time())
            data['seen']=list(dict.fromkeys(data['seen']+ids))
            data['baseline_ignored_payloads']=list(dict.fromkeys(data.get('baseline_ignored_payloads',[])+ignored))
            data.setdefault('observation_baselines',[]).append(receipt)
            data['history'].append(dict(event='baseline_initialized',**receipt))
            self.engine.data=data
            try:self.engine._save()
            except Exception:self.engine.data=previous;raise
            self.baseline=deepcopy(g['rows']);self.anchor=ids[-1]
            self.gpt.messages=[Message(gpt_pin,r['id'],i,r['role'],r['text'],True) for i,r in enumerate(self.baseline)]
            self.engine.preview=None;self.command=None;self.stable=None;self.error='';self.error_domain=''
            self.baseline_required=False;self.observing=True
            self.observation_note=None
        return self.snapshot()

    def _lose_baseline(self):
        self.baseline_required=True;self.observing=False;self.stable=None;self.command=None
        self.engine.preview=None
        self.error_domain='baseline'
        self.error='Граница наблюдения исчезла из DOM. Установите baseline заново; старые задания не отправляются.'

    def observe(self):
        if not self.observing or not self.engine or self.engine.preview:
            return
        if self.cancel.is_set():
            self.baseline_required=True;self.observing=False;return
        read_side='gpt'
        try:
            self.check_legacy()
            g=self.gpt.read();read_side='cursor';c=self.cursor.read();read_side='pair'
            self.cursor_surface=c.get('surface') or 'active'
            ids=[r['id'] for r in g['rows']]
            seen=set(self.engine.data.get('seen') or [])
            if self.anchor not in ids:
                rows=[r for r in g['rows'] if r['id'] not in seen]
                self.observation_note=dict(code='anchor_offscreen',message_id=self.anchor,
                    message='Старая граница временно не видна. Уже прочитанные задания не повторяю; смотрю только сообщения, которых не было в сохранённом списке.')
            else:
                if self.observation_note and self.observation_note.get('code')=='anchor_offscreen':
                    self.observation_note=None
                rows=g['rows'][ids.index(self.anchor)+1:]
            if g['streaming'] or g['draft'] or c['streaming'] or c['draft']:
                self.stable=None
                return
            candidates=[]
            if not (self.observation_note and self.observation_note.get('code')=='anchor_offscreen'):
                self.observation_note=None
            for r in rows:
                if r['role']!='assistant' or r.get('non_text') or r.get('complete') is False or r['id'] in self.engine.data['seen']:continue
                body=addressed_command(r['text'])
                if body is None:
                    if re.search(r'(?m)^@Cursor\r?$',r['text']):
                        self.observation_note=dict(code='cursor_header_not_first',message_id=r['id'],
                            message='@Cursor найден внутри ответа. Задание не передаётся: первая строка всего сообщения должна быть @Cursor, без вступления.')
                    continue
                if sha(body) in self.engine.data.get('baseline_ignored_payloads',[]) or sha(body) in self.engine.data['used_payloads']:continue
                candidates.append(r)
            if len(candidates)>1:
                raise AdapterAmbiguity('Несколько заданий @Cursor')
            if not candidates:return
            if not (self.observation_note and self.observation_note.get('code')=='anchor_offscreen'):
                self.observation_note=None
            row=candidates[0]
            signature=(row['id'],row['text'])
            if signature!=self.stable:
                self.stable=signature
                return
            self.command=dict(row)
            self.engine.prepare(row['text'])
        except Exception as exc:
            self.error=str(exc)
            self.error_domain=read_side
            self.observing=False

    def authorize(self, operation_id, consent, gpt_pin, cursor_pin):
        if not self.engine or not self.command or not self.observing or self.error:
            raise ValueError('Нет нового проверенного задания')
        self.check_legacy()
        current=self.gpt.read(); c=self.cursor.read()
        self.cursor_surface=c.get('surface') or 'active'
        if c.get('surface')=='cached':
            raise ValueError('Cursor-чат закреплён в фоне, не на экране. Я его читаю и не переключаю. Отправка выключена: ввод забрал бы фокус редактора.')
        if self.anchor not in [r['id'] for r in current['rows']]:
            raise ValueError('Граница не видна в загруженных сообщениях. Прокрутите GPT к свежим ответам и разрешите снова. Старые задания не отправляю.')
        if current['streaming'] or c['streaming']:
            raise ValueError('Дождитесь завершения текущего ответа')
        if current['draft'] or c['draft']:
            raise ValueError('Сначала уберите черновик; Bridge его не перезаписывает')
        # Tip may move after the pinned @Cursor — locate by id, do not require tip-last.
        live = next((r for r in current['rows'] if r.get('id') == self.command['id']), None)
        if live is None:
            raise ValueError('Закреплённое сообщение @Cursor больше не видно')
        if live.get('text') != self.command['text'] or live.get('complete') is False:
            raise ValueError('Текст/завершённость закреплённого задания изменились')
        self.engine.allow(operation_id,consent,gpt_pin=gpt_pin,cursor_pin=cursor_pin)
        grant = self.engine.grant
        grant['source_message_id'] = self.command['id']
        grant['source_chat_pin'] = gpt_pin
        grant['text'] = self.command['text']
        self.gpt.messages.append(Message(gpt_pin,self.command['id'],len(self.baseline)+1,'assistant',self.command['text'],True))
        self.auth=AutoTransferAuthorization(self.engine,dict(gpt_pin=gpt_pin,cursor_pin=cursor_pin,
            gpt_target=self.gpt.target.target_id,cursor_target=self.cursor.target.target_id,
            source_message_id=self.command['id']))
        self.observing=False
        return self.auth

    def launch(self, on_done):
        def work():
            try:
                while not self.cancel.wait(.2):
                    if self.engine.data['state']=='waiting_cursor':
                        self.cursor.refresh_report()
                    state=self.engine.tick()
                    if state['state'] not in ('watching','waiting_cursor'):break
            except Exception as exc:
                self.error=str(exc)
                self.engine.grant=None
                self.engine.data.update(state='blocked',error=str(exc))
                self.engine._save()
            finally:
                if self.auth:self.auth.revoke()
                self.baseline_required=True
                on_done()
        self.worker=threading.Thread(target=work,daemon=True)
        self.worker.start()

    def snapshot(self):
        state=self.engine.snapshot() if self.engine else dict(state='disconnected',preview=None)
        safe=bool(self.engine and state['state'] in ('idle','complete','stopped'))
        needs_baseline=bool(safe and (self.baseline_required or self.cancel.is_set()))
        anchor_hidden=bool(self.observation_note and self.observation_note.get('code')=='anchor_offscreen')
        return dict(state,transport='cdp',error=self.error or state.get('error',''),
                    gpt_target_id=self.gpt.target.target_id if self.gpt else None,
                    cursor_target_id=self.cursor.target.target_id if self.cursor else None,
                    observing=self.observing and not needs_baseline, live_available=bool(self.engine and not self.error and not needs_baseline and not anchor_hidden and getattr(self,'cursor_surface','active')!='cached'),
                    baseline_required=needs_baseline,baseline_anchor=self.anchor,
                    cursor_surface=getattr(self,'cursor_surface','active'),
                    observation_note=self.observation_note,
                    can_initialize_baseline=bool(safe and (not self.error or getattr(self,'error_domain','')=='baseline') and not state.get('permitted')),
                    state=('observing' if self.observing and not needs_baseline and not self.engine.preview else state['state']))

    def stop(self, operation_id):
        if not self.engine or operation_id != self.engine.data.get('operation_id'):
            raise ValueError('Stop другой операции')
        self.cancel.set()
        if self.auth:self.auth.revoke()
        self.observing=False
        self.baseline_required=True
        return self.engine.stop()

    def close(self):
        self.cancel.set()
        if self.auth:self.auth.revoke()
        if self.worker:self.worker.join(timeout=5)
        if self.worker and self.worker.is_alive():
            raise RuntimeError('CDP ещё останавливается; данные не закрыты')
        if self.engine:self.engine.close()
        else:self.journal.close()
        for endpoint in (self.gpt,self.cursor):
            if endpoint:endpoint.close()
