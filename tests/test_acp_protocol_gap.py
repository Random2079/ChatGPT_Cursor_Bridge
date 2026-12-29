"""ACP answer size is not an execution failure; delivery keeps the stored text."""
import json

from cli_dispatcher.acp_cursor import acp_assistant_error, protocol_gap
from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.gpt_return import format_return
from cli_dispatcher.multi_agent import MultiAgentHub
from experiments.chrome_handoff.return_wire import MAX_FRAME


BOUND = '05291313-a10d-42b5-9cad-05aff6e4c9a2'
ACP = '96504aa4-82e7-4df1-9385-b10acd01917d'
LARGE = 'я' * 14000  # 28000 UTF-8 bytes
CURSOR_ERROR = 'Error: RetriableError: [canceled] http/2 stream closed with error code CANCEL (0x8)'
ERROR_ANSWER = 'Сверяю документы.\n\n' + CURSOR_ERROR
QUEUED = ('pending', 'sent', 'held_busy', 'held_draft', 'held_streaming', 'held_pin')


def bound_result(text, **extra):
    payload = dict(
        bound=True,
        session_id=ACP,
        expected_session_id=ACP,
        prompt_request_id=4,
        completed_request_id=4,
        stopReason='end_turn',
        permissions=[],
        actions=['tool_call'],
        text=text,
    )
    payload.update(extra)
    return payload


def block(body):
    return f'<<<CURSOR_TASK>>>\ntarget: BridgeCursor\nmode: Agent\nsession: {ACP}\n{body}\n<<<END_CURSOR_TASK>>>'


def make_hub(tmp_path, deliver):
    hub = MultiAgentHub(tmp_path, deliver=deliver, probe_executor=lambda _: {'available': True})
    hub.register(alias='BridgeCursor', chat_id=BOUND, repo=str(tmp_path), executor='cursor_cli',
                 bound_at_ms=10, cursor_acp=True)
    hub.bind_cursor_acp_session('BridgeCursor', BOUND, ACP)
    return hub


def stored(hub, report):
    task = report['task']
    row = hub.results.get(task['project_id'], task['task_id'])
    assert row is not None
    return row


def test_protocol_gap_accepts_a_completed_28kb_answer():
    assert len(LARGE.encode('utf-8')) == 28000
    assert protocol_gap(bound_result(LARGE), read_only=False) == ''


def test_protocol_gap_still_accepts_an_ordinary_answer():
    assert protocol_gap(bound_result('Готово.'), read_only=False) == ''


def test_protocol_gap_still_rejects_an_empty_answer():
    assert protocol_gap(bound_result(''), read_only=False) == 'Пустой ответ ACP'


def test_protocol_gap_still_accepts_a_bound_retriable_error_text():
    assert protocol_gap(bound_result(ERROR_ANSWER), read_only=False) == ''
    assert acp_assistant_error(ERROR_ANSWER) == CURSOR_ERROR
    assert acp_assistant_error('Готово.') == ''
    assert acp_assistant_error(CURSOR_ERROR + '\nПродолжаю работу.') == ''


def test_28kb_answer_fits_the_existing_gpt_return_frame():
    payload = format_return(
        project_id='BridgeCursor', chat_id=BOUND, task_id='task-561',
        alias='BridgeCursor', text=LARGE)
    offer = dict(ok=True, offer=dict(
        item_id='item', binding_id='binding', payload=payload,
        payload_sha256='a' * 64, grant='b' * 64))
    assert MAX_FRAME == 128_000
    assert len(json.dumps(offer).encode('utf-8')) < MAX_FRAME


def test_hub_stores_a_28kb_sent_answer(tmp_path):
    calls = []

    def deliver(task):
        calls.append(task.task_id)
        return {'status': 'sent', 'text': LARGE, 'session_id': ACP}

    hub = make_hub(tmp_path, deliver)
    assert hub.route(parse_addressed_command(block('Write a long report.')), source_id='large',
                     received_at_ms=11, gpt_binding='binding')['ok']
    reports = hub.process_ready(wait=False, join_timeout=8)
    assert reports[0]['result'] == 'sent'
    assert reports[0]['answer'] == LARGE
    row = stored(hub, reports[0])
    assert row['status'] == 'sent'
    assert row['text'] == LARGE
    assert len(row['text'].encode('utf-8')) == 28000
    hub.process_ready(wait=False, join_timeout=8)
    assert calls == [row['task_id']]


def test_delivery_error_does_not_erase_a_stored_28kb_answer(tmp_path, monkeypatch):
    from cli_dispatcher.desktop_service import DesktopService

    svc = DesktopService(tmp_path / 'state', [], lambda *_: None, '', is_fixture=True)
    hub = svc._multi_agent()
    stored_row = hub.results.store(
        project_id='BridgeCursor', chat_id=BOUND, task_id='task-561', alias='BridgeCursor',
        status='sent', text=LARGE, session_id=ACP)
    monkeypatch.setattr(svc, '_gpt_return', lambda: (_ for _ in ()).throw(RuntimeError('delivery failed')))
    try:
        svc._publish_gpt_return(stored_row, LARGE, 'binding')
    except RuntimeError as exc:
        assert str(exc) == 'delivery failed'
    row = hub.results.get('BridgeCursor', 'task-561')
    assert row['text'] == LARGE
    assert row['status'] == 'sent'


def test_hub_keeps_execution_error_when_error_text_can_be_delivered(tmp_path):
    def deliver(task):
        return {'status': 'error', 'detail': CURSOR_ERROR, 'text': ERROR_ANSWER, 'session_id': ACP}

    hub = make_hub(tmp_path, deliver)
    assert hub.route(parse_addressed_command(block('Continue.')), source_id='err',
                     received_at_ms=11, gpt_binding='binding', binding_epoch=2,
                     inbox_event_id=563)['ok']
    reports = hub.process_ready(wait=False, join_timeout=8)
    row = stored(hub, reports[0])
    assert reports[0]['ok'] is False
    assert row['status'] == 'error'
    assert row['text'] == ERROR_ANSWER
    assert type(row.get('return_intent_ns')) is int and row['return_intent_ns'] > 0
    hub.process_ready(wait=False, join_timeout=8)
    assert hub.results.get(row['project_id'], row['task_id'])['status'] == 'error'


def test_queued_error_delivery_does_not_rewrite_execution_as_answered(tmp_path):
    from cli_dispatcher.desktop_service import DesktopService

    svc = DesktopService(tmp_path / 'state', [], lambda *_: None, '', is_fixture=True)
    hub = svc._multi_agent()
    stored_row = hub.results.store(
        project_id='BridgeCursor', chat_id=BOUND, task_id='task-563', alias='BridgeCursor',
        status='error', detail=CURSOR_ERROR, text=ERROR_ANSWER, session_id=ACP,
        gpt_binding='binding', binding_epoch=2)
    svc._publish_gpt_return(stored_row, ERROR_ANSWER, 'binding')
    row = hub.results.get('BridgeCursor', 'task-563')
    assert row['status'] == 'error'
    assert row['text'] == ERROR_ANSWER
    queued = [item for item in svc._gpt_return().queue.snapshot()['items']
              if item.get('task_id') == 'task-563']
    assert queued and ERROR_ANSWER in str(queued[0].get('text') or queued[0].get('payload') or '')
    history = svc.list_multi_agent_history()['items']
    item = next(entry for entry in history if entry['task_id'] == 'task-563')
    assert item['execution_status'] == 'error'
    assert item.get('gpt_return_status') in QUEUED


def test_production_recover_queues_error_text_without_marking_success(tmp_path, monkeypatch):
    from cli_dispatcher.desktop_service import DesktopService

    svc = DesktopService(tmp_path / 'state', [], lambda *_: None, '', is_fixture=True)
    svc.production = True
    monkeypatch.setattr(svc, '_native_epoch', lambda config=None: dict(epoch=0))
    hub = svc._multi_agent()
    stored_row = hub.results.store(
        project_id='BridgeCursor', chat_id=BOUND, task_id='task-563r', alias='BridgeCursor',
        status='error', detail=CURSOR_ERROR, text=ERROR_ANSWER, session_id=ACP,
        gpt_binding='binding', binding_epoch=2, return_intent_ns=1)
    svc._publish_gpt_return(stored_row, ERROR_ANSWER, 'binding')
    row = hub.results.get('BridgeCursor', 'task-563r')
    assert row['status'] == 'error'
    assert row['text'] == ERROR_ANSWER
    assert row.get('return_intent_ns') in (0, None)
    history = svc.list_multi_agent_history()['items']
    item = next(entry for entry in history if entry['task_id'] == 'task-563r')
    assert item['execution_status'] == 'error'
    assert item.get('gpt_return_status') in QUEUED


def test_successful_execution_and_delivery_stay_successful(tmp_path):
    from cli_dispatcher.desktop_service import DesktopService

    svc = DesktopService(tmp_path / 'state', [], lambda *_: None, '', is_fixture=True)
    hub = svc._multi_agent()
    stored_row = hub.results.store(
        project_id='BridgeCursor', chat_id=BOUND, task_id='task-ok', alias='BridgeCursor',
        status='sent', text='Готово.', session_id=ACP,
        gpt_binding='binding', binding_epoch=2)
    svc._publish_gpt_return(stored_row, 'Готово.', 'binding')
    row = hub.results.get('BridgeCursor', 'task-ok')
    assert row['status'] in ('sent', 'answered')
    assert row['text'] == 'Готово.'
    history = svc.list_multi_agent_history()['items']
    item = next(entry for entry in history if entry['task_id'] == 'task-ok')
    assert item['execution_status'] == 'completed'
    assert item.get('gpt_return_status') in QUEUED


def test_hub_keeps_full_text_when_delivery_is_uncertain_and_does_not_retry(tmp_path):
    calls = []

    def deliver(task):
        calls.append(task.task_id)
        return {'status': 'uncertain', 'detail': 'return_payload_too_large', 'text': LARGE}

    hub = make_hub(tmp_path, deliver)
    assert hub.route(parse_addressed_command(block('Keep the answer.')), source_id='keep',
                     received_at_ms=11, gpt_binding='binding')['ok']
    reports = hub.process_ready(wait=False, join_timeout=8)
    assert reports[0]['ok'] is False
    row = stored(hub, reports[0])
    assert row['status'] == 'uncertain'
    assert row['text'] == LARGE
    assert row.get('return_intent_ns') in (None, 0)
    hub.process_ready(wait=False, join_timeout=8)
    assert calls == [row['task_id']]
