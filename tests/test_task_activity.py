"""Offline task activity stream for Codex + Cursor ACP (no live model calls)."""
from __future__ import annotations

from cli_dispatcher.cli_events import CliEvent
from cli_dispatcher.multi_agent import MultiAgentHub
from cli_dispatcher.task_activity import (
    TaskActivityStore,
    activity_from_acp_update,
    activity_from_cli_event,
    redact_secrets,
)


def test_redact_secrets_strips_tokens_and_env_assignments():
    raw = 'export OPENAI_API_KEY=sk-secret123 Bearer eyJhbGciOi token=abc-def Authorization: Bearer xyz'
    clean = redact_secrets(raw)
    assert 'sk-secret123' not in clean
    assert 'eyJhbGciOi' not in clean
    assert 'abc-def' not in clean
    assert 'xyz' not in clean
    assert 'OPENAI_API_KEY=[redacted]' in clean or '[redacted]' in clean


def test_classify_cli_events_into_required_kinds():
    assert activity_from_cli_event(CliEvent('tool', 'done command_execution', 'pytest -q', provider='Codex'))['kind'] == 'test'
    assert activity_from_cli_event(CliEvent('tool', 'done command_execution', 'git status', provider='Codex'))['kind'] == 'command'
    assert activity_from_cli_event(CliEvent('tool', 'done file_change', 'src/a.py', provider='Codex'))['kind'] == 'file_write'
    assert activity_from_cli_event(CliEvent('message', 'assistant message', 'hello', provider='Codex'))['kind'] == 'message'
    assert activity_from_cli_event(CliEvent('error', 'failed', 'boom', provider='Codex'))['kind'] == 'error'


def test_classify_acp_tool_updates():
    read = activity_from_acp_update({
        'sessionUpdate': 'tool_call', 'title': 'Read MAP.md', 'kind': 'read',
        'locations': [{'path': 'MAP.md'}],
    })
    assert read['kind'] == 'file_read'
    assert 'MAP.md' in read['summary']
    write = activity_from_acp_update({
        'sessionUpdate': 'tool_call_update', 'title': 'Edit file', 'kind': 'edit',
        'rawInput': {'path': 'cli_dispatcher/x.py'},
    })
    assert write['kind'] == 'file_write'
    shell = activity_from_acp_update({
        'sessionUpdate': 'tool_call', 'title': 'Shell', 'kind': 'execute',
        'rawInput': {'command': 'pytest tests/test_task_activity.py -q'},
    })
    assert shell['kind'] == 'test'


def test_store_caps_per_task_and_survives_reopen(tmp_path):
    store = TaskActivityStore(tmp_path / 'activity', max_events_per_task=5, max_tasks=3)
    for index in range(8):
        store.record(task_id='t1', alias='Codex', kind='command', summary=f'step {index}',
                     detail=f'cmd {index}')
    items = store.list(task_id='t1')['items']
    assert len(items) == 5
    assert items[0]['summary'] == 'step 3'
    assert items[-1]['summary'] == 'step 7'
    restored = TaskActivityStore(tmp_path / 'activity', max_events_per_task=5, max_tasks=3)
    assert [row['summary'] for row in restored.list(task_id='t1')['items']] == [
        'step 3', 'step 4', 'step 5', 'step 6', 'step 7']


def test_list_isolates_aliases_and_includes_task_id_time(tmp_path):
    store = TaskActivityStore(tmp_path / 'activity')
    store.record(task_id='a1', alias='alpha', kind='message', summary='from alpha')
    store.record(task_id='b1', alias='beta', kind='command', summary='from beta')
    alpha = store.list(alias='alpha')
    assert [row['task_id'] for row in alpha['items']] == ['a1']
    assert all(row['alias'] == 'alpha' and row['at_ms'] > 0 for row in alpha['items'])
    assert store.list(alias='beta', task_id='b1')['items'][0]['summary'] == 'from beta'


def test_hub_records_codex_protocol_events_without_model_calls(tmp_path):
    events = []

    def deliver(task):
        hub = deliver.hub
        hub.activity.record_cli(task.task_id, task.alias, CliEvent(
            'tool', 'done command_execution', 'pytest -q', provider='Codex'))
        hub.activity.record_cli(task.task_id, task.alias, CliEvent(
            'message', 'assistant message', 'done offline', provider='Codex'))
        events.append(task.alias)
        return 'sent'

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=lambda: [], deliver=deliver,
                        probe_executor=lambda _: {'available': True})
    deliver.hub = hub
    hub.register(alias='CodexA', repo=str(tmp_path / 'a'), project_id='pa', executor='codex')
    hub.register(alias='CodexB', repo=str(tmp_path / 'b'), project_id='pb', executor='codex')
    from cli_dispatcher.auto_transfer import parse_addressed_command

    def task(alias, body, marker):
        return (f'<<<CURSOR_TASK>>>\ntarget: {alias}\n{body} {marker}\n<<<END_CURSOR_TASK>>>')

    assert hub.route(parse_addressed_command(task('CodexA', 'Run', '1')), source_id='1')['ok']
    assert hub.route(parse_addressed_command(task('CodexB', 'Run', '2')), source_id='2')['ok']
    reports = hub.process_ready()
    assert {item['task']['alias'] for item in reports} == {'CodexA', 'CodexB'}
    a = hub.activity.list(alias='CodexA')['items']
    b = hub.activity.list(alias='CodexB')['items']
    assert {row['kind'] for row in a} >= {'test', 'message'}
    assert all(row['task_id'] for row in a)
    assert {row['alias'] for row in a} == {'CodexA'}
    assert {row['alias'] for row in b} == {'CodexB'}
    assert 'CodexA' in events and 'CodexB' in events


def test_desktop_list_task_activity_api(tmp_path):
    from cli_dispatcher.desktop_service import DesktopService

    svc = DesktopService(tmp_path / 'state', [], lambda *_: None, '', is_fixture=True)
    hub = svc._multi_agent()
    hub.activity.record(task_id='task-1', alias='Codex', kind='command', summary='git status')
    hub.activity.record(task_id='task-2', alias='CursorCLI', kind='file_read', summary='Read MAP.md')
    view = svc.list_task_activity(alias='Codex', limit=10)
    assert view['alias'] == 'Codex'
    assert [row['summary'] for row in view['items']] == ['git status']
    assert view['items'][0]['task_id'] == 'task-1'
    both = svc.list_task_activity(limit=10)
    assert {row['alias'] for row in both['items']} == {'Codex', 'CursorCLI'}


def test_store_redacts_on_record(tmp_path):
    store = TaskActivityStore(tmp_path / 'activity')
    store.record(task_id='t', alias='Codex', kind='command', summary='export',
                 detail='OPENAI_API_KEY=sk-secret123 token=abc-def')
    detail = store.list(task_id='t')['items'][0]['detail']
    assert 'sk-secret123' not in detail
    assert 'abc-def' not in detail
    assert '[redacted]' in detail


def test_acp_client_emits_tool_activity_without_model(tmp_path):
    from cli_dispatcher.acp_cursor import AcpCursorClient

    seen = []
    client = AcpCursorClient(['python', '-c', 'pass'], tmp_path, on_activity=seen.append)
    client._collecting = True
    client._collect_session = 'sess-1'
    client.session_id = 'sess-1'
    line = (
        '{"method":"session/update","params":{"sessionId":"sess-1","update":'
        '{"sessionUpdate":"tool_call","title":"Read MAP.md","kind":"read",'
        '"locations":[{"path":"MAP.md"}]}}}'
    )
    client._on_line(line)
    assert len(seen) == 1
    assert seen[0]['kind'] == 'read'
    assert seen[0]['title'] == 'Read MAP.md'
