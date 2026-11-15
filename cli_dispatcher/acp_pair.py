"""One GPT → hidden ACP → GPT pair. Offline-verifiable; production wiring with injected fakes.

Selection alone never arms. Exact one-use grant, journal legs, Stop, denied tools.
Does not masquerade ACP as a native Cursor Agent Chat.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import threading
from types import SimpleNamespace

from bridge.send_journal import SendJournal
from bridge.host_send_gate import bound_submit
from cli_dispatcher.acp_cursor import AcpCursorClient, AcpError, hidden_agent_acp_command, protocol_gap
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.auto_transfer import (
    Message, OfflineAutoTransfer, addressed_command, sha,
)
from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
from cli_dispatcher.observation_order import (
    candidate_commands, record_order_witnesses, resolve_observation_window,
)

ACP_PIN = 'acp:bridge'
ACP_TARGET = 'acp-hidden'


class AcpCursorEndpoint:
    """Hidden ACP destination. Text prompt only; tool requests stay rejected by the client."""

    pin = ACP_PIN
    journal_identity = 'acp:bridge|hidden'

    def __init__(self, owner, client_factory):
        self.owner = owner
        self.client_factory = client_factory
        self.target = SimpleNamespace(target_id=ACP_TARGET)
        self.messages: list[Message] = []
        self.deliveries: list[str] = []
        self.fail = False
        self.last_result = None
        self.client = None

    def deliver(self, text: str, delivery_id: str):
        auth = self.owner.auth
        if auth is None:
            raise RuntimeError('Нет разрешения ACP-пары')
        auth.leg = 'cursor'
        with bound_submit(auth, payload=text):
            auth.consume(text, 'acp_pair.py')
            if self.owner.cancel.is_set():
                raise AcpError('Stop до отправки в ACP')
            client = self.client_factory(self.owner.directory)
            self.client = client
            try:
                client.start()
                if self.owner.cancel.is_set():
                    raise AcpError('Stop до session/new')
                client.new_session()
                if self.owner.cancel.is_set():
                    raise AcpError('Stop до prompt')
                result = client.prompt(text, timeout=120, should_stop=self.owner.cancel.is_set)
            finally:
                self.client = None
                try:
                    client.close()
                except Exception:
                    pass
            self.last_result = result
            gap = protocol_gap(result)
            if gap:
                raise AcpError(gap)
            answer = str(result.get('text') or '')
            self.deliveries.append(text)
            self.messages.append(Message(
                self.pin, f'acp-{delivery_id}', len(self.messages) + 1,
                'assistant', answer, True, delivery_id,
            ))
            if self.fail:
                raise TimeoutError('ACP результат потерян после ответа')

    def refresh_report(self):
        return

    def close(self):
        client = self.client
        self.client = None
        if client is not None:
            try:
                client.cancel_session()
            except Exception:
                pass
            try:
                client.close()
            except Exception:
                pass


class AcpPairEngine(OfflineAutoTransfer):
    transport = 'acp'
    live_available = True

    def __init__(self, directory, gpt, cursor, journal):
        self._initialize(directory, gpt, cursor, journal)

    def _save(self):
        import json
        write_state(self.path, json.dumps(self.data, ensure_ascii=False))


def _default_client_factory(directory: Path) -> AcpCursorClient:
    return AcpCursorClient(
        hidden_agent_acp_command(),
        directory / 'acp_pair_workspace',
        session_path=directory / 'acp_pair_session.json',
    )


class AcpAutoTransfer:
    """GPT CDP read/return + hidden ACP prompt. No Cursor Agent Chat / Cursor CDP."""

    def __init__(self, directory: Path, *, legacy_check, gpt_factory, client_factory=None, journal=None):
        self.directory = Path(directory)
        self.legacy_check = legacy_check
        self.gpt_factory = gpt_factory
        self.client_factory = client_factory or _default_client_factory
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
        self.error_domain = ''
        self.baseline_required = True
        self.observation_note = None
        self.ordering_status = 'disconnected'

    def check_legacy(self):
        from bridge.adapters.base import AdapterAmbiguity
        if not self.gpt or self.legacy_check(self.gpt.pin) is not True:
            raise AdapterAmbiguity('Старый journal/pending/uncertain блокирует передачу')

    def _read_source(self):
        data=self.gpt.read()
        if not data.get('ok') or data.get('pin') != self.gpt.pin:
            raise ValueError('GPT pin/composer не подтверждён')
        ids=[r['id'] for r in data.get('rows',[])]
        if not ids or len(ids)!=len(set(ids)):
            raise ValueError('Неоднозначные GPT message IDs')
        return data

    def connect(self, gpt_endpoint):
        if self.worker and self.worker.is_alive():
            raise ValueError('Сначала Stop')
        if self.engine:
            raise ValueError('ACP-пара уже подключена. Сначала отключите.')
        self.cancel.clear()
        self.gpt = gpt_endpoint
        self.cursor = AcpCursorEndpoint(self, self.client_factory)
        try:
            self.check_legacy()
            if self.journal.find_blocking_operation():
                raise ValueError('Общий journal содержит pending/uncertain')
            g = self._read_source()
            if g.get('draft') or g.get('streaming'):
                raise ValueError('Сначала завершите генерацию/сохраните черновик')
            self.engine = AcpPairEngine(self.directory, self.gpt, self.cursor, self.journal)
            self._resume_baseline()
        except Exception:
            if self.engine:self.engine.close()
            if self.gpt:self.gpt.close()
            self.gpt = self.cursor = self.engine = None
            raise
        return self.snapshot()

    def _resume_baseline(self):
        state = self.engine.data.get('state')
        if state not in ('idle', 'complete', 'stopped'):
            self.baseline = []
            self.anchor = None
            self.baseline_required = True
            self.observing = False
            self.ordering_status = 'blocked'
            self.error_domain = 'baseline'
            self.error = 'Незавершённая попытка. Новую границу сам не ставлю и ничего не отправляю.'
            return
        g = self._read_source()
        if g.get('draft') or g.get('streaming'):
            raise ValueError('GPT изменился во время подключения. Дождитесь завершения ответа.')
        window = resolve_observation_window(g.get('rows') or [], self.engine.data, self.gpt.pin)
        self.ordering_status = window['status']
        self.observation_note = window.get('note')
        if window['status'] == 'baseline_required':
            self.baseline = []
            self.anchor = None
            self.baseline_required = True
            self.observing = False
            self.error = ''
            self.error_domain = ''
            return
        self.anchor = window['anchor']
        self.baseline = deepcopy(g['rows'])
        self.gpt.messages = [
            Message(self.gpt.pin, r['id'], i, r['role'], r['text'], True)
            for i, r in enumerate(self.baseline)
        ]
        self.baseline_required = False
        if window['status'] in ('ready', 'witness_ready', 'idle_offscreen'):
            self._remember_window(window)
            self.observing = True
            self.error = ''
            self.error_domain = ''
        elif window['status'] == 'ordering_unproven':
            self.observing = True  # Keep reading for proof; never grant while unproven.
            self.error_domain = 'baseline'
            self.error = window['note']['message']
        else:
            self.observing = False

    def initialize_gpt_baseline(self, gpt_pin, confirm=False):
        """Mark the current GPT transcript read. Does not send or replay old tasks."""
        if confirm is not True or not self.engine or not self.gpt:
            raise ValueError('Подтвердите установку границы для подключённого GPT')
        if (self.worker and self.worker.is_alive()) or self.engine.grant or (self.auth and not self.auth.revoked):
            raise ValueError('Сначала завершите передачу; baseline при отправке не меняется')
        if self.engine.data['state'] not in ('idle', 'complete', 'stopped'):
            raise ValueError('Незавершённая попытка блокирует baseline')
        if self.error and self.error_domain != 'baseline':
            raise ValueError('Сначала устраните ошибку подключения')
        if gpt_pin != self.gpt.pin:
            raise ValueError('Выбранный GPT pin изменился')
        self.check_legacy()
        if self.journal.find_blocking_operation():
            raise ValueError('Journal pending/uncertain блокирует baseline')
        self.auth = None
        self.cancel.clear()
        first = self._read_source()
        second = self._read_source()
        if first != second or first.get('pin') != gpt_pin:
            raise ValueError('GPT изменился во время проверки. Повторите установку после завершения ответа')
        if first.get('streaming') or first.get('draft'):
            raise ValueError('Дождитесь завершения ответа и уберите черновик перед установкой границы')
        rows = first.get('rows') or []
        if not rows or rows[-1].get('role') != 'assistant' or any(row.get('complete') is False for row in rows):
            raise ValueError('Нужно последнее завершённое сообщение GPT')
        if self.cancel.is_set():
            raise ValueError('Stop: установка baseline отменена')
        import time
        import uuid
        previous = deepcopy(self.engine.data)
        data = deepcopy(previous)
        ids = [row['id'] for row in rows]
        ignored = []
        for row in rows:
            if row.get('role') != 'assistant' or row.get('non_text'):
                continue
            try:
                body = addressed_command(row.get('text') or '')
            except ValueError:
                body = None
            if body is not None:
                ignored.append(sha(body))
        receipt = dict(
            id=uuid.uuid4().hex, gpt_pin=gpt_pin, cursor_pin=ACP_PIN,
            gpt_target=self.gpt.target.target_id, cursor_target=ACP_TARGET,
            anchor_id=ids[-1], skipped_ids=ids, ignored_payloads=ignored, at=time.time(),
        )
        data['seen'] = list(dict.fromkeys(data.get('seen', []) + ids))
        data['baseline_ignored_payloads'] = list(dict.fromkeys(data.get('baseline_ignored_payloads', []) + ignored))
        data.setdefault('observation_baselines', []).append(receipt)
        data.setdefault('history', []).append(dict(event='acp_gpt_baseline_initialized', **receipt))
        window = resolve_observation_window(rows, data, gpt_pin)
        replay = candidate_commands(window['rows'], data)
        if window['status'] != 'ready' or window['anchor'] != ids[-1] or window['rows'] or replay:
            raise ValueError('Проверка границы не доказала, что старые задания остались до неё')
        with self.engine.lock:
            self.engine.data = data
            try:
                self.engine._save()
            except Exception:
                self.engine.data = previous
                raise
        self.baseline = deepcopy(rows)
        self.anchor = ids[-1]
        self.gpt.messages = [
            Message(gpt_pin, row['id'], index, row['role'], row['text'], True)
            for index, row in enumerate(self.baseline)
        ]
        self.engine.preview = None
        self.command = None
        self.stable = None
        self.error = ''
        self.error_domain = ''
        self.baseline_required = False
        self.observing = True
        self.ordering_status = 'ready'
        self.observation_note = None
        return self.snapshot()

    def _remember_window(self, window):
        if window['status'] not in ('ready', 'witness_ready') or not window['rows']:
            return
        with self.engine.lock:
            previous = self.engine.data
            witnesses = record_order_witnesses(previous, self.gpt.pin, window['rows'])
            if witnesses == previous.get('order_witnesses', []):
                return
            self.engine.data = dict(previous, order_witnesses=witnesses)
            try:
                self.engine._save()
            except Exception:
                self.engine.data = previous
                raise

    def observe(self):
        if not self.observing or not self.engine or self.engine.preview:
            return
        if self.cancel.is_set():
            self.baseline_required = True
            self.observing = False
            return
        try:
            self.check_legacy()
            if self.journal.find_blocking_operation():
                raise ValueError('Journal pending/uncertain блокирует наблюдение')
            g = self._read_source()
            if g.get('streaming') or g.get('draft'):
                self.stable = None
                return
            window = resolve_observation_window(g.get('rows') or [], self.engine.data, self.gpt.pin)
            self.ordering_status = window['status']
            self.observation_note = window.get('note')
            if window['status'] == 'ordering_unproven':
                self.error = window['note']['message']
                self.error_domain = 'baseline'
                self.stable = None
                self.engine.preview = None
                return
            if window['status'] in ('baseline_required',):
                self.baseline_required = True
                self.observing = False
                return
            if window['status'] == 'idle_offscreen':
                self.stable = None
                if self.error_domain == 'baseline':
                    self.error = self.error_domain = ''
                return
            if self.error_domain=='baseline':
                self.error='';self.error_domain=''
            # Record witnesses only for rows already proven after the boundary.
            self._remember_window(window)
            candidates = candidate_commands(window['rows'], self.engine.data)
            if len(candidates) > 1:
                raise ValueError('Несколько заданий @Cursor; автоматический выбор запрещён')
            if not candidates:
                self.stable = None
                return
            row = candidates[0]
            signature = (row['id'], row['text'])
            if signature != self.stable:
                self.stable = signature
                return
            self.command = dict(row)
            snap = self.engine.prepare(row['text'])
            preview = snap['preview']
            if preview:
                preview.update(
                    source_message_id=row['id'],
                    cursor_pin=ACP_PIN,
                    destination=ACP_PIN,
                    gpt_pin=self.gpt.pin,
                    ordering_status=window['status'],
                    floor_id=window.get('floor_id'),
                )
                self.engine.preview = preview
        except Exception as exc:
            self.error = str(exc)
            self.error_domain = 'gpt'
            self.observing = False

    def authorize(self, operation_id, consent, gpt_pin, cursor_pin):
        if cursor_pin != ACP_PIN:
            raise ValueError('ACP-пара принимает только назначение acp:bridge')
        if not self.engine or not self.command or not self.observing or self.error:
            raise ValueError('Нет нового проверенного задания')
        self.check_legacy()
        current = self._read_source()
        if current.get('streaming') or current.get('draft'):
            raise ValueError('Preview устарел; чат/черновик изменился')
        window = resolve_observation_window(current.get('rows') or [], self.engine.data, self.gpt.pin)
        if window['status'] not in ('ready', 'witness_ready'):
            raise ValueError('Порядок сообщений не доказан; разрешите снова когда граница или witness видны')
        candidates = candidate_commands(window['rows'], self.engine.data)
        if len(candidates) != 1 or candidates[0]['id'] != self.command['id']:
            raise ValueError('Источник preview больше не является единственным новым заданием')
        live = candidates[0]
        if live.get('text') != self.command['text']:
            raise ValueError('Текст задания изменился')
        if current['rows'][-1]['id'] != self.command['id'] or live.get('complete') is False:
            raise ValueError('После preview GPT изменился; исходный ход должен оставаться последним завершённым')
        # Reconnecting must not count an unconsumed post-boundary command as old
        # history merely because it is already present in this process's first read.
        self.gpt.messages=[m for m in self.gpt.messages if m.id != self.command['id']]
        self.engine.allow(operation_id, consent, gpt_pin=gpt_pin, cursor_pin=ACP_PIN)
        # Force destination pin on the grant (OfflineAutoTransfer stores preview pins).
        self.engine.grant['cursor_pin'] = ACP_PIN
        self.gpt.messages.append(Message(
            gpt_pin, self.command['id'], len(self.baseline) + 1, 'assistant', self.command['text'], True))
        self.auth = AcpPairAuthorization(self.engine, dict(
            gpt_pin=gpt_pin, cursor_pin=ACP_PIN,
            gpt_target=self.gpt.target.target_id, cursor_target=ACP_TARGET,
        ))
        self.observing = False
        return self.auth

    def launch(self, on_done):
        def work():
            try:
                while not self.cancel.wait(0.2):
                    state = self.engine.tick()
                    if state['state'] not in ('watching', 'waiting_cursor'):
                        break
            except Exception as exc:
                self.error = str(exc)
                self.engine.grant = None
                self.engine.data.update(state='blocked', error=str(exc))
                self.engine._save()
            finally:
                if self.auth:
                    self.auth.revoke()
                self.baseline_required = True
                on_done()
        self.worker = threading.Thread(target=work, name='acp-pair', daemon=True)
        self.worker.start()

    def snapshot(self):
        state = self.engine.snapshot() if self.engine else dict(state='disconnected', preview=None)
        safe = bool(self.engine and state['state'] in ('idle', 'complete', 'stopped'))
        needs_baseline = bool(safe and (self.baseline_required or self.cancel.is_set()))
        blocked_reason = ''
        try:
            blocker = self.journal.find_blocking_operation()
        except Exception as exc:
            blocker = True
            blocked_reason = str(exc)
        if blocker and not blocked_reason:
            blocked_reason = 'Journal pending/uncertain блокирует установку границы'
        preview = state.get('preview')
        live = bool(
            self.engine and not self.error and not needs_baseline
            and self.ordering_status in ('ready', 'witness_ready')
            and preview is not None
        )
        return dict(
            state,
            transport='acp',
            cursor_transport='acp',
            confirmed_gpt_pin=self.gpt.pin if self.gpt and (not self.error or self.error_domain == 'baseline') else None,
            opened_gpt_target_id=self.gpt.target.target_id if self.gpt else None,
            acp_live_armed=False,
            error=self.error or state.get('error', ''),
            gpt_target_id=self.gpt.target.target_id if self.gpt else None,
            cursor_target_id=ACP_TARGET if self.cursor else None,
            cursor_pin=ACP_PIN if self.cursor else None,
            observing=self.observing and not needs_baseline,
            live_available=live,
            baseline_required=needs_baseline,
            baseline_anchor=self.anchor,
            observation_note=self.observation_note,
            ordering_status=self.ordering_status,
            acp_handoff_available=True,
            source_ready=bool(self.observing and not needs_baseline and self.ordering_status in (
                'ready', 'witness_ready', 'idle_offscreen')),
            can_initialize_baseline=bool(
                needs_baseline and (not self.error or self.error_domain == 'baseline')
                and not state.get('permitted') and not blocker
            ),
            baseline_block_reason=blocked_reason,
            state=('observing' if self.observing and not needs_baseline and not self.engine.preview
                   else state['state']),
        )

    def stop(self, operation_id):
        if not self.engine or operation_id != self.engine.data.get('operation_id'):
            raise ValueError('Stop другой операции')
        self.cancel.set()
        if self.cursor:
            self.cursor.close()
        if self.auth:
            self.auth.revoke()
        self.observing = False
        self.baseline_required = True
        return self.engine.stop()

    def close(self):
        self.cancel.set()
        if self.auth:
            self.auth.revoke()
        if self.cursor:
            self.cursor.close()
        if self.worker:
            self.worker.join(timeout=5)
        if self.worker and self.worker.is_alive():
            raise RuntimeError('ACP-пара ещё останавливается; данные не закрыты')
        if self.engine:
            self.engine.close()
        else:
            self.journal.close()
        if self.gpt:
            try:
                self.gpt.close()
            except Exception:
                pass
        self.engine = self.gpt = self.cursor = None
