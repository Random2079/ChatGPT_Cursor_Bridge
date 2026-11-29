"""One addressed command and one report. OFFLINE ONLY, no model adapters.

Reuse SendJournal and InstanceLock, never register a real host send grant.
Live observation needs a new completed-turn reader, not copy_last_response
(the current Dispatcher reader requires an ACK to its own outbound).
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import inspect
import json
from pathlib import Path
import re
import threading
import time
import uuid

from bridge.send_journal import SendJournal, SendResult
from cli_dispatcher.desktop_lock import InstanceLock
from cli_dispatcher.atomic_state import write_state


def sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


CURSOR_TASK_START = '<<<CURSOR_TASK>>>'
CURSOR_TASK_END = '<<<END_CURSOR_TASK>>>'


def _extract_task_block(text: str) -> str | None:
    """Content of exactly one closed <<<CURSOR_TASK>>>…<<<END_CURSOR_TASK>>> block.

    Returns None when the answer contains no block markers at all (not a block —
    the caller may still try the legacy @Cursor header). Raises ValueError for a
    block that is malformed: empty, unclosed, out of order, nested, or more than
    one — one answer carries at most one command. Normal prose without markers is
    never a command.
    """
    starts = text.count(CURSOR_TASK_START)
    ends = text.count(CURSOR_TASK_END)
    if not starts and not ends:
        return None
    if starts != 1 or ends != 1:
        raise ValueError('Ровно один закрытый блок CURSOR_TASK на ответ')
    si = text.index(CURSOR_TASK_START)
    ei = text.index(CURSOR_TASK_END)
    if ei < si + len(CURSOR_TASK_START):
        raise ValueError('Блок CURSOR_TASK незакрыт или END раньше START')
    body = text[si + len(CURSOR_TASK_START):ei].strip()
    if not body:
        raise ValueError('Пустой блок CURSOR_TASK')
    return body


def parse_addressed_command(text: str):
    """Parse one command and its leading metadata inside CURSOR_TASK.

    Returns a ParsedCommand or None when the answer is ordinary
    prose. ``addressed_command`` stays body-only for callers that ignore routing.
    """
    from cli_dispatcher.multi_agent import CHAT, MODEL_ID, ParsedCommand, peel_target
    if not isinstance(text, str) or len(text.encode('utf-8')) > 20000:
        raise ValueError('Сообщение слишком большое или неверного типа')
    block = _extract_task_block(text)
    if block is not None:
        target, body = peel_target(block)
        metadata = {}
        while body:
            first, _, rest = body.partition('\n')
            key, sep, value = first.strip().partition(':')
            key, value = key.lower(), value.strip()
            if not sep or key not in ('model', 'mode', 'session'):
                break
            if key in metadata or not value:
                raise ValueError(f'Нужна одна корректная строка {key}:')
            metadata[key] = value
            body = rest.lstrip()
        model, mode, session = (metadata.get(key) for key in ('model', 'mode', 'session'))
        if model and not MODEL_ID.fullmatch(model):
            raise ValueError('Нужна корректная строка model:')
        mode = mode.lower() if mode else None
        if (mode is not None or session is not None) and (not target or mode not in ('ask', 'agent')):
            raise ValueError('Для mode: или session: укажите target: и режим Ask или Agent')
        if session and (mode != 'agent' or not CHAT.fullmatch(session) or session.lower() == 'new'):
            raise ValueError('session: принимает ID существующей сессии ACP в режиме Agent')
        if mode == 'agent' and not session:
            raise ValueError('В режиме Agent укажите session: <ID существующей ACP-сессии>')
        if not body:
            raise ValueError('После заголовков нужно непустое задание')
        return ParsedCommand(body=body, target=target, model=model, from_block=True, mode=mode, session=session)
    if not text.startswith('@'):
        return None
    match = re.fullmatch(r'(?ai:@Cursor)\r?\n([\s\S]+)', text)
    if not match:
        raise ValueError('Нужна строка @Cursor, затем текст. Другие получатели не поддержаны.')
    body = match[1]
    if not body.strip() or re.search(r'(?m)^@[A-Za-z]', body):
        raise ValueError('Пустое задание или несколько адресатов')
    return ParsedCommand(body=body, target=None)


def addressed_command(text: str) -> str | None:
    """One command per answer. Prefer a single closed CURSOR_TASK block; otherwise a
    standalone ASCII @Cursor header on the first line. Body preserved; prose ignored.
    Routing metadata ``target:`` is stripped from the body returned here."""
    parsed = parse_addressed_command(text)
    from cli_dispatcher.gpt_agent_commands import is_control
    if parsed and parsed.from_block and (parsed.model or parsed.mode or parsed.session or is_control(parsed.body)):
        raise ValueError('Управление агентами доступно через расширение Bridge')
    return None if parsed is None else parsed.body


@dataclass(frozen=True)
class Message:
    pin: str
    id: str
    seq: int
    role: str
    text: str
    complete: bool
    reply_to: str = ''


class SendNotAttempted(Exception):
    """Failed before any Cursor CLI / adapter side effect. Not journal-uncertain."""


class GptReturnHeld(SendNotAttempted):
    """Cursor answer kept in Bridge; GPT composer was not overwritten / not sent."""

    def __init__(self, status: str, detail: str = ''):
        super().__init__(detail or status)
        if status not in ('awaiting_action', 'unconfirmed'):
            raise ValueError('gpt return status')
        self.status = status
        self.detail = detail or status


class OfflineMailbox:
    """In-memory artificial chat. Has no browser/process/clipboard capability."""
    def __init__(self, pin: str):
        if pin not in ('offline:gpt', 'offline:cursor'):
            raise ValueError('Доступны только искусственные чаты')
        self.pin = pin
        self.journal_identity = pin
        self.messages: list[Message] = []
        self.deliveries: list[tuple[str, str]] = []
        self.fail = False

    def deliver(self, text: str, delivery_id: str):
        self.deliveries.append((delivery_id, text))
        if self.fail:
            raise TimeoutError('Искусственная неопределённая доставка')


class OfflineAutoTransfer:
    """Finite state machine. A process-local, exact-preview, single-pair grant.

    State and replay ledger are durable; permission never survives restart.
    There is intentionally NO route accepting a real provider or arbitrary pin.
    """
    def __init__(self, directory: Path, gpt: OfflineMailbox, cursor: OfflineMailbox):
        if type(gpt) is not OfflineMailbox or type(cursor) is not OfflineMailbox:
            raise ValueError('Реальные адаптеры в офлайн-прототипе запрещены')
        if (gpt.pin, cursor.pin) != ('offline:gpt', 'offline:cursor'):
            raise ValueError('Неверные pin')
        self._initialize(directory, gpt, cursor)

    def _initialize(self, directory, gpt, cursor, journal=None):
        self.instance = InstanceLock(directory)
        self.lock = threading.RLock()
        self.path = directory / 'state.json'
        self.journal = journal if journal is not None else SendJournal(directory / 'attempts.sqlite3')
        self.gpt, self.cursor = gpt, cursor
        self.grant = None
        self.preview = None
        self.stable = {}
        try:
            self.data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {
                'version': 1, 'state': 'idle', 'seen': [], 'used_payloads': [],
                'recipient': '', 'error': '', 'history': []}
            if (self.data.get('version') != 1 or not isinstance(self.data.get('seen'), list)
                    or not isinstance(self.data.get('used_payloads'), list)):
                raise ValueError('Повреждено состояние автопередачи')
            if self.data['state'] in ('watching', 'waiting_cursor', 'sending_cursor', 'sending_gpt'):
                self.data.update(state='paused_restart', error='После перезапуска продолжение запрещено; проверьте журнал.')
                self._save()
        except Exception:
            self.journal.close()
            self.instance.close()
            raise

    def _save(self):
        write_state(self.path, json.dumps(self.data, ensure_ascii=False))

    def snapshot(self):
        with self.lock:
            elapsed=(max(0,(self.data.get('finished_at') or time.time())-self.data['started_at'])
                     if self.data.get('started_at') else None)
            return dict(json.loads(json.dumps(self.data)), elapsed_seconds=elapsed, transport=getattr(self, 'transport', 'offline'),
                        live_available=getattr(self, 'live_available', False),
                        gpt_pin=self.gpt.pin, cursor_pin=self.cursor.pin,
                        preview=json.loads(json.dumps(self.preview)), permitted=self.grant is not None)

    def prepare(self, exact_message: str):
        with self.lock:
            if self.data['state'] not in ('idle', 'complete', 'stopped'):
                raise ValueError('Прежняя операция не завершена; повтор запрещён')
            if self.journal.find_blocking_operation():
                raise ValueError('В журнале pending/uncertain; запуск заблокирован')
            body = addressed_command(exact_message)
            if body is None:
                raise ValueError('Первая строка должна быть @Cursor')
            if sha(body) in self.data.get('baseline_ignored_payloads',[]):
                raise ValueError('Задание относится к прочитанной истории baseline; повтор запрещён')
            if sha(body) in self.data['used_payloads']:
                raise ValueError('Этот текст задания уже передавался; повтор запрещён')
            self.preview = dict(operation_id=str(uuid.uuid4()), text=exact_message,
                                payload=body, sha256=sha(body), gpt_pin=self.gpt.pin,
                                cursor_pin=self.cursor.pin, seconds=600, max_pairs=1)
            if self.preview['operation_id'] in self.data.get('abandoned_operation_ids',[]):
                self.preview=None
                raise ValueError('Завершённый operation ID запрещён навсегда')
            return self.snapshot()

    def allow(self, operation_id: str, consent: bool, *, gpt_pin: str, cursor_pin: str):
        with self.lock:
            p = self.preview
            if operation_id in self.data.get('abandoned_operation_ids',[]):
                raise ValueError('Повтор завершённой операции запрещён')
            if (consent is not True or not p or p['operation_id'] != operation_id
                    or (gpt_pin, cursor_pin) != (p['gpt_pin'], p['cursor_pin']) or self.grant):
                raise ValueError('Нужно явное разрешение именно этого preview и pin')
            if self.journal.find_blocking_operation():
                raise ValueError('pending/uncertain: передача запрещена')
            # Snapshot ALL old turns, including incomplete ones. Never bootstrap an old task.
            baseline = [m.id for m in self.gpt.messages]
            floor = max((m.seq for m in self.gpt.messages), default=0)
            self.grant = dict(p, deadline=time.monotonic()+600, floor=floor,
                              baseline=baseline)
            self.data.update(state='watching', recipient='Cursor', error='',
                             operation_id=operation_id, command_id='', return_text='',
                             started_at=time.time(), finished_at=None, cursor_started_at=None,
                             cursor_finished_at=None, cursor_status='pending',
                             gpt_return_status=None, gpt_return_detail='', closure_outcome=None)
            self.data['seen'] = sorted(set(self.data['seen']+baseline))
            self.data['history'].append(dict(event='owner_consent', operation_id=operation_id))
            self._save()
            self.preview = None
            return self.snapshot()

    def _require(self):
        g = self.grant
        if g and g['operation_id'] in self.data.get('abandoned_operation_ids',[]):
            raise ValueError('Завершённая операция не может выполняться повторно')
        if not g or time.monotonic() >= g['deadline']:
            raise ValueError('Разрешение отсутствует или истекло')
        if (self.gpt.pin, self.cursor.pin) != (g['gpt_pin'], g['cursor_pin']):
            raise ValueError('Изменился pin; передача запрещена')
        return g

    def _settled(self, m: Message):
        if m.complete is not True or m.role != 'assistant':
            self.stable.pop(m.id, None)
            return False
        signature = (m.pin, m.seq, m.text, m.reply_to)
        previous = self.stable.get(m.id)
        self.stable[m.id] = signature
        return previous == signature

    def _send(self, source, target, raw: str, payload: str, phase: str, *, on_adapter_start=None):
        """Deliver one leg. Caller must NOT hold self.lock across this call for live CLI."""
        self._require()
        with self.lock:
            self.data.update(state=phase, recipient='Cursor' if target is self.cursor else 'GPT')
            self._save()
            op = self.journal.begin_send(source=source, recipient=target,
                                         raw_source_response=raw, send_payload=payload)
        started = False

        def note_start():
            nonlocal started
            if started:
                return
            self.journal.mark_adapter_started(op)
            started = True
            if phase == 'sending_cursor':
                with self.lock:
                    self.data.update(cursor_status='running',cursor_started_at=time.time())
                    self._save()
            if on_adapter_start:
                on_adapter_start()

        try:
            deliver = target.deliver
            parameters = inspect.signature(deliver).parameters
            if 'on_adapter_start' in parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
                deliver(payload, op, on_adapter_start=note_start)
            else:
                # Offline mailbox / older fakes have no on_adapter_start kw.
                # Never retry after an internal TypeError in a real adapter.
                note_start()
                deliver(payload, op)
            self._require()
            self.journal.complete_success(op)
        except GptReturnHeld as exc:
            # Auto Transfer GPT leg only: keep answer locally, never retry insert/send.
            self.grant = None
            with self.lock:
                self.data.update(
                    state='complete', recipient='', return_text=payload,
                    gpt_return_status=exc.status, gpt_return_detail=exc.detail, error='')
                self.data['history'].append(dict(
                    event='gpt_return_held', attempt=op, status=exc.status, detail=exc.detail))
                self._save()
            if started:
                self.journal.complete_draft_unconfirmed(op, exc.detail)
            else:
                self.journal.release_not_attempted(op, exc.detail)
            return op
        except SendNotAttempted as exc:
            self.grant = None
            with self.lock:
                self.data['state'] = 'blocked'
                self.data['error'] = str(exc)
                self._save()
            self.journal.release_not_attempted(op, str(exc))
            raise
        except Exception as exc:
            # GPT return uses draft insert (no Send). Lost CDP after start → save answer,
            # finish without uncertain blocker/retry. Cursor leg keeps uncertain rules.
            if phase == 'sending_gpt' and started:
                self.grant = None
                with self.lock:
                    self.data.update(
                        state='complete', recipient='', return_text=payload,
                        gpt_return_status='unconfirmed', gpt_return_detail=str(exc), error='')
                    self.data['history'].append(dict(
                        event='gpt_return_unconfirmed', attempt=op, detail=str(exc)))
                    self._save()
                self.journal.complete_draft_unconfirmed(op, str(exc))
                return op
            self.grant = None
            with self.lock:
                if started:
                    self.data['state'] = 'uncertain'
                    self.journal.mark_unresolved(op, result=SendResult.UNCERTAIN, exception_text=str(exc))
                else:
                    self.data['state'] = 'blocked'
                    self.data['error'] = str(exc)
                    self.journal.release_not_attempted(op, str(exc))
                self._save()
            raise
        status = getattr(target, 'gpt_return_status', None) or (
            'draft_inserted' if phase == 'sending_gpt' else None)
        with self.lock:
            self.data['history'].append(dict(event=phase, attempt=op))
            if status:
                self.data['gpt_return_status'] = status
            self._save()
        return op

    def tick(self):
        send_args = None
        with self.lock:
            phase = self.data['state']
            if phase not in ('watching', 'waiting_cursor'):
                return self.snapshot()
            try:
                g = self._require()
                if self.journal.find_blocking_operation():
                    raise ValueError('pending/uncertain: повтор запрещён')
                if phase == 'watching':
                    # Bound grant already fixed text/sha/pins; match the consented command once.
                    candidates = [m for m in self.gpt.messages if m.id not in self.data['seen'] and m.seq > g['floor']]
                    if any(m.pin != g['gpt_pin'] for m in self.gpt.messages):
                        raise ValueError('Сообщения другого GPT-чата')
                    ready = []
                    for m in candidates:
                        if not self._settled(m):
                            continue
                        body = addressed_command(m.text)
                        if body is None:
                            self.data['seen'].append(m.id)
                            continue
                        ready.append((m, body))
                    if len(ready) > 1:
                        raise ValueError('Несколько заданий: выбор автоматически запрещён')
                    if not ready:
                        self._save()
                        return self.snapshot()
                    m, body = ready[0]
                    if m.text != g['text'] or sha(body) != g['sha256']:
                        raise ValueError('Задание отличается от разрешённого preview')
                    if sha(body) in self.data['used_payloads'] or sha(body) in self.data.get('baseline_ignored_payloads',[]):
                        raise ValueError('Повтор задания запрещён')
                    if self.data.get('cli_launched_operation_id') == g['operation_id']:
                        raise ValueError('Эта операция уже запускала Cursor; повтор запрещён')
                    # Mark message seen so we do not re-queue; used_payloads only when CLI starts.
                    self.data['seen'].append(m.id)
                    self.data['command_id'] = m.id
                    self.data['command_sha256'] = sha(body)
                    self.data['history'].append(dict(event='consume', message_id=m.id))
                    self._save()
                    body_sha = sha(body)
                    op_id = g['operation_id']

                    def on_start():
                        with self.lock:
                            if body_sha not in self.data['used_payloads']:
                                self.data['used_payloads'].append(body_sha)
                            self.data['cli_launched_operation_id'] = op_id
                            self._save()

                    send_args = ('cursor', self.gpt, self.cursor, m.id + '\n' + m.text, body,
                                 'sending_cursor', on_start)
                else:
                    if any(m.pin != g['cursor_pin'] for m in self.cursor.messages):
                        raise ValueError('Ответ из другого Cursor-чата')
                    replies = [m for m in self.cursor.messages if m.reply_to == self.data['dispatch'] and self._settled(m)]
                    if len(replies) > 1:
                        raise ValueError('Несколько ответов Cursor')
                    if not replies:
                        return self.snapshot()
                    reply = replies[0]
                    if not reply.text.strip() or (not getattr(self,'local_result_delivery',False) and len(reply.text.encode('utf-8')) > 20000):
                        raise ValueError('Пустой или слишком большой ответ Cursor')
                    self.data.update(cursor_status='succeeded',
                                     cursor_finished_at=self.data.get('cursor_finished_at') or time.time())
                    if g.get('diagnostic_expected') or getattr(self,'local_result_delivery',False):
                        if g.get('diagnostic_expected') and reply.text != g['diagnostic_expected']:
                            raise ValueError('Ответ диагностики не совпал с меткой')
                        event = dict(event='local_cli_result', operation_id=g['operation_id'],
                            source_message_id=self.data['command_id'], project=g.get('project'), dispatch=self.data['dispatch'],
                            text=reply.text)
                        cursor_result = getattr(self.cursor, 'last_result', None) or {}
                        if (cursor_result.get('via') == 'agent_p' and cursor_result.get('result_event_verified') is True
                                and self.data.get('cli_launched_operation_id') == g['operation_id']):
                            event.update(verified_executor='agent_p', gpt_pin=g['gpt_pin'])
                        self.data['history'].append(event)
                        self.data.update(state='complete', recipient='', return_text=reply.text,
                                         gpt_return_status='local_only',finished_at=time.time())
                        self.grant = None
                        if getattr(self,'local_result_delivery',False):
                            # Persist before any OS side effect. Restart/poll never
                            # redelivers, even if the process dies during copying.
                            self.data.update(clipboard_status='attempted',clipboard_error='',
                                             notification_status='attempted',notification_error='')
                        self._save()
                        if getattr(self,'local_result_delivery',False):
                            send_args=('local',None,None,g['operation_id'],reply.text,None,None)
                        else:
                            return self.snapshot()
                    else:
                        send_args = ('gpt', self.cursor, self.gpt, reply.id + '\n' + reply.text, reply.text,
                                     'sending_gpt', None)
            except SendNotAttempted as exc:
                self.grant = None
                self.data.update(state='blocked', error=str(exc))
                self._save()
                return self.snapshot()
            except Exception as exc:
                self.grant = None
                uncertain = self.data['state'] in ('sending_cursor', 'sending_gpt', 'uncertain')
                self.data.update(state='uncertain' if uncertain else 'blocked', error=str(exc))
                self._save()
                return self.snapshot()

        if send_args is None:
            return self.snapshot()
        kind, source, target, raw, payload, phase, on_start = send_args
        if kind=='local':
            from cli_dispatcher.result_delivery import deliver_result
            status=deliver_result(payload)  # Outside engine lock: Stop stays responsive.
            with self.lock:
                if self.data.get('operation_id')==raw:
                    self.data.update(status)
                    self.data['history'].append(dict(event='result_delivery',operation_id=raw,**status))
                    self._save()
            return self.snapshot()
        try:
            # Do not hold the engine lock across live Cursor CLI / CDP submit.
            dispatch = self._send(source, target, raw, payload, phase, on_adapter_start=on_start)
            with self.lock:
                if kind == 'cursor':
                    self.data.update(state='waiting_cursor', dispatch=dispatch, recipient='Cursor')
                elif self.data.get('state') != 'complete':
                    # GptReturnHeld / unconfirmed may already have finalized.
                    self.data.update(state='complete', recipient='', return_text=payload,
                                     gpt_return_status=self.data.get('gpt_return_status') or 'draft_inserted')
                    self.grant = None
                else:
                    self.grant = None
                if kind == 'gpt':
                    self.data['finished_at']=time.time()
                self._save()
        except SendNotAttempted:
            return self.snapshot()
        except Exception:
            return self.snapshot()
        return self.snapshot()

    def stop(self):
        with self.lock:
            self.grant = None
            self.preview = None
            if self.data['state'] not in ('uncertain', 'paused_restart', 'blocked', 'finalizing_unsent', 'complete'):
                self.data.update(state='stopped', recipient='')
            self._save()
            return self.snapshot()

    def close(self):
        with self.lock:
            self.grant = None
            self.journal.close()
            self.instance.close()
