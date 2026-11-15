"""One GPT → hidden Cursor CLI/ACP → GPT pair. Offline-verifiable; production wiring with injected fakes.

Selection alone never arms. Exact one-use grant, journal legs, Stop.
Disposable selected project cwd uses working `agent -p`; plain ACP workspace stays text-only
(tool requests rejected). Does not masquerade as a native Cursor Agent Chat.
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
    Message, OfflineAutoTransfer, SendNotAttempted,
)
from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
from cli_dispatcher.observation_order import (
    absorb_visible_ids, arm_observation, candidate_commands, resolve_observation_window,
)

ACP_PIN = 'acp:bridge'
ACP_TARGET = 'acp-hidden'


class AcpCursorEndpoint:
    """Hidden Cursor destination for the ACP pair lane.

    Selected disposable/hello project cwd → `agent -p` execute.
    Otherwise → ACP text prompt with tools rejected.
    """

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

    def deliver(self, text: str, delivery_id: str, on_adapter_start=None):
        auth = self.owner.auth
        if auth is None:
            raise SendNotAttempted('Нет разрешения ACP-пары')
        grant = self.owner.engine.grant if self.owner.engine else None
        if not grant:
            raise SendNotAttempted('Нет grant ACP-пары')
        auth.leg = 'cursor'
        self._cli_started = False
        with bound_submit(auth, payload=text):
            # Single consume owner: exactly once here, immediately before launch.
            try:
                auth.consume(text, 'acp_pair.py')
            except Exception as exc:
                raise SendNotAttempted(str(exc)) from exc
            if self.owner.cancel.is_set():
                raise SendNotAttempted('Stop до отправки в Cursor')
            client = self.client_factory(self.owner.directory)
            project = grant.get('project')
            if getattr(client, 'prefer_agent_p', False):
                if not project:
                    raise SendNotAttempted('В grant не закреплён проект')
                workspace = Path(client.cwd).resolve()
                if workspace != Path(project).resolve():
                    raise SendNotAttempted('Проект изменился после разрешения; передача отменена')
                from bridge import host_send_gate
                host_send_gate.mark_acp_pair_submit_open(text)
                answer = self._deliver_via_agent_p(client, text, workspace, on_adapter_start)
                result = dict(text=answer, via='agent_p', bound=True)
            else:
                result = self._deliver_via_acp(client, text, on_adapter_start)
                gap = protocol_gap(result)
                if gap:
                    raise AcpError(gap)
                answer = str(result.get('text') or '')
        self.last_result = result
        self.deliveries.append(text)
        self.messages.append(Message(
            self.pin, f'acp-{delivery_id}', len(self.messages) + 1,
            'assistant', answer, True, delivery_id,
        ))
        if self.fail:
            raise TimeoutError('ACP результат потерян после ответа')

    def _deliver_via_agent_p(self, client, text: str, workspace: Path, on_adapter_start=None) -> str:
        from cli_dispatcher.providers.cursor_cli import CursorCliProvider

        provider = CursorCliProvider(workspace, model='auto', idle_timeout=180.0)
        self.client = provider
        self._cli_started = False
        try:
            if self.owner.cancel.is_set():
                raise SendNotAttempted('Stop до agent -p')
            if on_adapter_start:
                on_adapter_start()
            self._cli_started = True
            result = provider.execute(
                text,
                workspace=workspace,
                should_stop=self.owner.cancel.is_set,
                idle_timeout=180.0,
            )
        finally:
            self.client = None
            try:
                provider.stop()
            except Exception:
                pass
        if self.owner.cancel.is_set() or result.outcome == 'stopped':
            raise AcpError('Stop во время agent -p')
        if result.outcome != 'ok' or result.error:
            raise AcpError(result.error or f'agent -p завершился с outcome={result.outcome}')
        # Require a real CLI result event — assistant chunks alone are not success.
        events = list(result.raw_events or [])
        has_result = any(isinstance(ev, dict) and ev.get('type') == 'result' and not ev.get('is_error')
                         for ev in events)
        if events and not has_result:
            raise AcpError('Нет подтверждённого result от Cursor CLI')
        answer = str(result.text or '').strip()
        if not answer:
            raise AcpError('Пустой ответ agent -p')
        return answer

    def _deliver_via_acp(self, client, text: str, on_adapter_start=None) -> dict:
        self.client = client
        self._cli_started = False
        try:
            client.start()
            if self.owner.cancel.is_set():
                raise SendNotAttempted('Stop до session/new')
            client.new_session()
            if self.owner.cancel.is_set():
                raise SendNotAttempted('Stop до prompt')
            if on_adapter_start:
                on_adapter_start()
            self._cli_started = True
            return client.prompt(text, timeout=120, should_stop=self.owner.cancel.is_set)
        finally:
            self.client = None
            try:
                client.close()
            except Exception:
                pass

    def refresh_report(self):
        return

    def close(self):
        client = self.client
        self.client = None
        if client is None:
            return
        for name in ('cancel_session', 'stop', 'close'):
            action = getattr(client, name, None)
            if callable(action):
                try:
                    action()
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
    client = AcpCursorClient(
        hidden_agent_acp_command(),
        directory / 'acp_pair_workspace',
        session_path=directory / 'acp_pair_session.json',
    )
    client.prefer_agent_p = False
    return client


class AcpAutoTransfer:
    """GPT CDP read/return + hidden ACP prompt. No Cursor Agent Chat / Cursor CDP."""

    def __init__(self, directory: Path, *, legacy_check, gpt_factory, client_factory=None, journal=None,
                 project_resolver=None):
        self.directory = Path(directory)
        self.legacy_check = legacy_check
        self.gpt_factory = gpt_factory
        self.client_factory = client_factory or _default_client_factory
        self.project_resolver = project_resolver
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

    def _resolved_project(self) -> str | None:
        if not callable(self.project_resolver):
            return None
        raw = self.project_resolver()
        if not raw:
            return None
        return str(Path(raw).resolve())

    def _invalidate_preview_if_project_changed(self):
        if not self.engine or not self.engine.preview:
            return
        pinned = self.engine.preview.get('project')
        current = self._resolved_project()
        if pinned and current and pinned != current:
            self.engine.preview = None
            self.command = None
            self.stable = None
            self.error = 'Проект изменился; подготовленная передача отменена'
            self.error_domain = 'project'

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
            self._arm_watching()
        except Exception:
            if self.engine:self.engine.close()
            if self.gpt:self.gpt.close()
            self.gpt = self.cursor = self.engine = None
            raise
        return self.snapshot()

    def _arm_watching(self):
        """On connect: mark visible history read and watch only tip-new messages."""
        state = self.engine.data.get('state')
        if state not in ('idle', 'complete', 'stopped'):
            self.baseline = []
            self.anchor = None
            self.baseline_required = True
            self.observing = False
            self.ordering_status = 'blocked'
            self.error_domain = 'baseline'
            self.error = 'Незавершённая попытка. Новое наблюдение сам не ставлю и ничего не отправляю.'
            return
        g = self._read_source()
        if g.get('draft') or g.get('streaming'):
            raise ValueError('GPT изменился во время подключения. Дождитесь завершения ответа.')
        rows = g.get('rows') or []
        previous = deepcopy(self.engine.data)
        data = arm_observation(rows, previous, self.gpt.pin)
        window = resolve_observation_window(rows, data, self.gpt.pin)
        replay = candidate_commands(window['rows'], data)
        if window['status'] != 'idle' or replay:
            raise ValueError('После отметки видимых сообщений всё ещё есть новое задание; сначала уберите его из чата')
        with self.engine.lock:
            self.engine.data = data
            try:
                self.engine._save()
            except Exception:
                self.engine.data = previous
                raise
        self.anchor = (data.get('observation_arms') or [{}])[-1].get('tip_id')
        self.baseline = deepcopy(rows)
        self.gpt.messages = [
            Message(self.gpt.pin, r['id'], i, r['role'], r['text'], True)
            for i, r in enumerate(self.baseline)
        ]
        self.baseline_required = False
        self.observing = True
        self.ordering_status = 'idle'
        self.observation_note = None
        self.error = ''
        self.error_domain = ''

    def initialize_gpt_baseline(self, gpt_pin, confirm=False):
        """Re-arm tip watching on the current DOM. Does not send or replay old tasks."""
        if confirm is not True or not self.engine or not self.gpt:
            raise ValueError('Подтвердите обновление наблюдения для подключённого GPT')
        if (self.worker and self.worker.is_alive()) or self.engine.grant or (self.auth and not self.auth.revoked):
            raise ValueError('Сначала завершите передачу; наблюдение при отправке не меняется')
        if self.engine.data['state'] not in ('idle', 'complete', 'stopped'):
            raise ValueError('Незавершённая попытка блокирует обновление наблюдения')
        if self.error and self.error_domain != 'baseline':
            raise ValueError('Сначала устраните ошибку подключения')
        if gpt_pin != self.gpt.pin:
            raise ValueError('Выбранный GPT pin изменился')
        self.check_legacy()
        if self.journal.find_blocking_operation():
            raise ValueError('Journal pending/uncertain блокирует наблюдение')
        self.auth = None
        self.cancel.clear()
        first = self._read_source()
        second = self._read_source()
        if first != second or first.get('pin') != gpt_pin:
            raise ValueError('GPT изменился во время проверки. Повторите после завершения ответа')
        if first.get('streaming') or first.get('draft'):
            raise ValueError('Дождитесь завершения ответа и уберите черновик')
        rows = first.get('rows') or []
        if not rows or any(row.get('complete') is False for row in rows):
            raise ValueError('Нужны завершённые сообщения GPT')
        if self.cancel.is_set():
            raise ValueError('Stop: обновление наблюдения отменено')
        previous = deepcopy(self.engine.data)
        data = arm_observation(rows, previous, gpt_pin)
        window = resolve_observation_window(rows, data, gpt_pin)
        replay = candidate_commands(window['rows'], data)
        if window['status'] != 'idle' or replay:
            raise ValueError('После отметки видимых сообщений всё ещё есть новое задание')
        with self.engine.lock:
            self.engine.data = data
            try:
                self.engine._save()
            except Exception:
                self.engine.data = previous
                raise
        self.baseline = deepcopy(rows)
        self.anchor = (data.get('observation_arms') or [{}])[-1].get('tip_id')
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
        self.ordering_status = 'idle'
        self.observation_note = None
        return self.snapshot()

    def _persist_seen(self, rows):
        with self.engine.lock:
            previous = self.engine.data
            updated = absorb_visible_ids(previous, rows)
            if updated is previous:
                return
            self.engine.data = updated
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
            rows = g.get('rows') or []
            window = resolve_observation_window(rows, self.engine.data, self.gpt.pin)
            self.ordering_status = window['status']
            self.observation_note = window.get('note')
            if window['status'] == 'watching_required':
                self.baseline_required = True
                self.observing = False
                return
            if window['status'] == 'idle':
                self._persist_seen(rows)
                self.stable = None
                if self.error_domain == 'baseline':
                    self.error = self.error_domain = ''
                return
            if self.error_domain == 'baseline':
                self.error = ''
                self.error_domain = ''
            candidates = candidate_commands(window['rows'], self.engine.data)
            if len(candidates) > 1:
                raise ValueError('Несколько заданий @Cursor; автоматический выбор запрещён')
            if not candidates:
                # Tip grew with non-command rows; absorb once stable empty.
                self._persist_seen(rows)
                self.stable = None
                return
            self._invalidate_preview_if_project_changed()
            if self.engine.preview:
                return
            row = candidates[0]
            signature = (row['id'], row['text'])
            if signature != self.stable:
                self.stable = signature
                return
            project = self._resolved_project()
            if not project:
                raise ValueError('Выберите disposable-проект перед подготовкой передачи')
            self.command = dict(row)
            snap = self.engine.prepare(row['text'])
            preview = snap['preview']
            if preview:
                preview.update(
                    source_message_id=row['id'],
                    source_chat_pin=self.gpt.pin,
                    project=project,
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
        preview = self.engine.preview
        if not preview or preview.get('operation_id') != operation_id:
            raise ValueError('Нет точного preview для разрешения')
        pinned_project = preview.get('project') or self._resolved_project()
        current_project = self._resolved_project()
        if not pinned_project:
            raise ValueError('В preview не закреплён проект')
        if not current_project or current_project != pinned_project:
            self.engine.preview = None
            self.command = None
            raise ValueError('Проект изменился после подготовки; передача отменена')
        current = self._read_source()
        # Draft/streaming blocks consent UI confirm, but later chat after the pinned
        # @Cursor must NOT cancel: locate by message id, not tip-last.
        if current.get('streaming'):
            raise ValueError('Дождитесь завершения текущего ответа GPT')
        if current.get('draft'):
            raise ValueError('Сначала уберите черновик из composer; Bridge его не перезаписывает')
        rows = current.get('rows') or []
        live = next((r for r in rows if r.get('id') == self.command['id']), None)
        if live is None:
            raise ValueError('Закреплённое сообщение @Cursor больше не видно в чате')
        if live.get('text') != self.command['text']:
            raise ValueError('Текст закреплённого задания изменился')
        if live.get('complete') is False:
            raise ValueError('Закреплённое задание ещё не завершено')
        if live.get('role') != 'assistant':
            raise ValueError('Закреплённое задание должно быть ответом GPT')
        # Pin survives tip growth: later user/assistant turns after @Cursor are OK.
        self.gpt.messages = [m for m in self.gpt.messages if m.id != self.command['id']]
        self.engine.allow(operation_id, consent, gpt_pin=gpt_pin, cursor_pin=ACP_PIN)
        grant = self.engine.grant
        grant['cursor_pin'] = ACP_PIN
        grant['project'] = pinned_project
        grant['source_message_id'] = self.command['id']
        grant['source_chat_pin'] = gpt_pin
        grant['text'] = self.command['text']
        self.gpt.messages.append(Message(
            gpt_pin, self.command['id'], len(self.baseline) + 1, 'assistant', self.command['text'], True))
        self.auth = AcpPairAuthorization(self.engine, dict(
            gpt_pin=gpt_pin, cursor_pin=ACP_PIN,
            gpt_target=self.gpt.target.target_id, cursor_target=ACP_TARGET,
            project=pinned_project,
            source_message_id=self.command['id'],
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
            and self.ordering_status == 'ready'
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
                'ready', 'idle')),
            can_initialize_baseline=bool(
                self.engine and safe and (not self.error or self.error_domain == 'baseline')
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
