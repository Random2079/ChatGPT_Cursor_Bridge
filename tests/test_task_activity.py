"""Offline task activity stream for Codex + Cursor ACP (no live model calls)."""
from __future__ import annotations

import json
import os
import sqlite3

import pytest

from cli_dispatcher.cli_events import CliEvent, normalize_codex_event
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
    assert {row['status'] for row in hub.activity.list()['executions'].values()} == {'submitted'}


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


def test_sparse_acp_updates_retain_the_original_operation_across_reopen(tmp_path):
    root = tmp_path / 'activity'
    store = TaskActivityStore(root, max_events_per_task=1)
    for identifier, path in (('a', 'MAP.md'), ('b', 'ARCHITECTURE.md')):
        store.record_acp('t', 'Cursor', dict(sessionUpdate='tool_call', toolCallId=identifier,
                                             kind='read', title=f'Read {path}', status='in_progress',
                                             locations=[dict(path=path)]))
    store = TaskActivityStore(root, max_events_per_task=1)
    assert {row['operation_id'] for row in store.list(task_id='t')['active_operations']} == {'a', 'b'}
    end = dict(sessionUpdate='tool_call_update', toolCallId='a', status='completed')
    store.record_acp('t', 'Cursor', end)
    before_duplicate = store.list(task_id='t')
    store.record_acp('t', 'Cursor', end)
    store.record_acp('t', 'Cursor', dict(end, status='in_progress'))
    assert store.list(task_id='t') == before_duplicate
    done = before_duplicate['items'][-1]
    assert (done['operation_id'], done['kind'], done['detail'], done['state']) == (
        'a', 'file_read', 'MAP.md', 'completed')
    assert done['summary'] != 'completed tool'
    assert [row['operation_id'] for row in before_duplicate['active_operations']] == ['b']


def test_other_tasks_do_not_evict_a_quiet_active_operation(tmp_path):
    store = TaskActivityStore(tmp_path, max_tasks=2)
    store.record_acp('quiet', 'Cursor', dict(sessionUpdate='tool_call', toolCallId='tool',
                                             kind='execute', title='Shell', status='in_progress'))
    for identifier in ('old', 'latest'):
        store.record(task_id=identifier, alias='Codex', kind='message', summary='answer')
    assert store.list(task_id='quiet')['active_operations'][0]['operation_id'] == 'tool'
    assert store.list(task_id='old')['items'] == []
    assert store.list(task_id='latest')['items']


def test_restart_trims_stale_operations_but_keeps_live_tasks(tmp_path):
    store = TaskActivityStore(tmp_path, max_tasks=2, max_events_per_task=1)
    for task in ('old', 'recent', 'live'):
        for operation in ('first', 'second'):
            store.record_acp(task, 'Cursor', dict(sessionUpdate='tool_call', toolCallId=operation,
                                                  title='Shell', status='in_progress'))
    restored = TaskActivityStore(tmp_path, max_tasks=2, max_events_per_task=1)
    # A reader reopening the store must not interfere with a live writer.
    assert len(restored.list(task_id='live')['active_operations']) == 2
    restored.recover_interrupted(live_task_ids={'live'})
    assert not restored.list(task_id='old')['items']
    recent = restored.list(task_id='recent')
    assert not recent['active_operations']
    assert [row['state'] for row in recent['items']] == ['unconfirmed']
    assert not recent['executions']
    assert len(restored.list(task_id='live')['active_operations']) == 2
    restored = TaskActivityStore(tmp_path, max_tasks=2, max_events_per_task=1)
    assert restored.list(task_id='recent')['items'][0]['closed_by'] == 'restart'
    assert len(list((tmp_path / 'tasks').glob('*.json'))) == 2


@pytest.mark.parametrize('identity', ['matching', 'missing', 'reused'])
def test_desktop_startup_keeps_executor_still_alive_in_inbox(tmp_path, monkeypatch, identity):
    from cli_dispatcher.desktop_service import DesktopService
    from cli_dispatcher.process_identity import process_creation

    state = tmp_path / 'state'
    store = TaskActivityStore(state / 'multi_agent' / 'activity')
    for task in ('stale', 'live'):
        store.record_acp(task, 'Cursor', dict(sessionUpdate='tool_call', toolCallId='tool',
                                             title='Shell', status='in_progress'))
    inbox = tmp_path / 'inbox.sqlite3'
    pid = os.getpid()
    created = process_creation(pid)
    assert created
    metadata = dict(route_task_id='live', executor_pid=pid)
    if identity != 'missing':
        metadata['executor_created'] = created if identity == 'matching' else 'different-' + created
    with sqlite3.connect(inbox) as db:
        db.execute('CREATE TABLE events(state TEXT, result TEXT)')
        db.execute('INSERT INTO events VALUES (?, ?)', ('pending', json.dumps(metadata)))
    config = tmp_path / 'extension.json'
    config.write_text(json.dumps(dict(inbox=str(inbox), pin='chat')), encoding='utf-8')
    monkeypatch.setattr(DesktopService, '_extension_config', lambda _: config)
    service = DesktopService(state, [], lambda *_: None, '', is_fixture=True)
    try:
        view = service.list_task_activity()
        expected = ['live'] if identity == 'matching' else []
        assert [row['task_id'] for row in view['active_operations']] == expected
        assert next(row for row in view['items'] if row['task_id'] == 'stale')['state'] == 'unconfirmed'
    finally:
        service.close()


def test_partial_plan_without_steps_does_not_break_next_update(tmp_path):
    store = TaskActivityStore(tmp_path)
    store.record_acp('t', 'Cursor', dict(sessionUpdate='plan', entries=[dict(content='Read', status='pending')]))
    path = tmp_path / 'tasks' / 't.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    del data['items'][0]['steps']
    path.write_text(json.dumps(data), encoding='utf-8')
    restored = TaskActivityStore(tmp_path)
    assert restored.list(task_id='t')['plans'][0]['steps'] == []
    restored.record_acp('t', 'Cursor', dict(sessionUpdate='plan'))
    restored.record_acp('t', 'Cursor', dict(sessionUpdate='plan', entries=[dict(content='Write', status='pending')]))
    assert restored.list(task_id='t')['plans'][0]['steps'] == [dict(text='Write', state='pending')]
    assert not restored.list(task_id='t')['plans'][0].get('revisions')


def test_corrupt_text_rows_do_not_hide_valid_history(tmp_path):
    store = TaskActivityStore(tmp_path)
    store.record(task_id='t', alias='Cursor', kind='command', summary='valid older row')
    path = tmp_path / 'tasks' / 't.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    for kind in ('message', 'reasoning_summary', 'error'):
        data['items'].append(dict(task_id='t', alias='Cursor', type=kind, protocol='cursor_acp', at_ms=2))
    path.write_text(json.dumps(data), encoding='utf-8')
    rows = TaskActivityStore(tmp_path).list(task_id='t')['items']
    assert len(rows) == 1
    assert rows[0]['summary'] == 'valid older row'


def test_codex_structure_keeps_paths_plan_and_public_summary(tmp_path):
    store = TaskActivityStore(tmp_path)

    def item(identifier, kind, event_type='item.completed', **fields):
        ev = normalize_codex_event(dict(type=event_type, item=dict(id=identifier, type=kind, **fields)))
        store.record_cli('t', 'Codex', ev)

    item('edit', 'file_change', changes=[dict(path='a.py', kind='add', diff='private diff'),
                                        dict(path='b.py', kind='update')], status='completed')
    item('plan', 'todo_list', 'item.updated', items=[dict(text='Tests', completed=False)])
    item('plan', 'todo_list', 'item.updated', items=[dict(text='Tests', completed=True)])
    item('summary', 'reasoning', text='Public summary', content=['private raw reasoning'])
    result = store.list(task_id='t')['items']
    edit, plan, summary = result
    assert edit['paths'] == ['a.py', 'b.py']
    assert edit['changes'] == [dict(path='a.py', kind='add'), dict(path='b.py', kind='update')]
    assert plan['steps'] == [dict(text='Tests', state='completed')]
    assert plan['revisions'][0]['steps'] == [dict(text='Tests', state='pending')]
    assert (summary['kind'], summary['detail']) == ('reasoning_summary', 'Public summary')
    persisted = next((tmp_path / 'tasks').glob('*.json')).read_text(encoding='utf-8')
    assert 'private' not in persisted
    assert 'reasoning_summary' in persisted and 'operation_id' in persisted


def test_activity_excludes_replay_private_and_foreign_updates(tmp_path):
    from cli_dispatcher.acp_cursor import AcpCursorClient

    store = TaskActivityStore(tmp_path)
    client = AcpCursorClient(['agent'], tmp_path,
                             on_activity=lambda frame: store.record_acp('t', 'Cursor', frame))

    def frame(kind, session='local', **fields):
        client._on_line(json.dumps(dict(method='session/update', params=dict(
            sessionId=session, update=dict(sessionUpdate=kind, **fields)))))

    frame('tool_call', toolCallId='old', title='replayed')
    client._collecting = True
    client._collect_session = 'local'
    frame('tool_call', 'other', toolCallId='foreign', title='foreign')
    frame('tool_call', None, toolCallId='unscoped', title='unscoped')
    frame('agent_thought_chunk', content=dict(text='private reasoning'))
    frame('plan', entries=[dict(content='Read', status='pending', priority='medium')])
    frame('plan', entries=[dict(content='Read', status='in_progress', priority='medium')])
    assert [row['kind'] for row in store.list(task_id='t')['items']] == ['plan']
    assert store.list(task_id='t')['items'][0]['steps'] == [dict(text='Read', state='in_progress', priority='medium')]


def test_codex_merges_parallel_lifecycles_and_keeps_failed_exit(tmp_path):
    store = TaskActivityStore(tmp_path)

    def item(identifier, phase, **fields):
        ev = normalize_codex_event(dict(type=f'item.{phase}', item=dict(
            id=identifier, type='command_execution', **fields)))
        return store.record_cli('t', 'Codex', ev)

    item('a', 'started', command='pytest -q', status='in_progress')
    item('b', 'started', command='git status', status='in_progress')
    assert item('b', 'updated', status='in_progress') is None
    assert item('b', 'updated', status='pending') is None
    done = item('a', 'completed', exit_code=1, status='failed')
    assert (done['state'], done['exit_code'], done['detail']) == ('failed', 1, 'exit=1 pytest -q')
    assert [step['state'] for step in done['transitions']] == ['in_progress', 'failed']
    assert [row['operation_id'] for row in store.list(task_id='t')['active_operations']] == ['b']
    assert store.record_acp('t', 'WrongAlias', dict(
        sessionUpdate='tool_call', toolCallId='b', title='foreign')) is None
    assert len(store.list(task_id='t')['items']) == 2


def test_stop_closes_only_its_active_operations_and_preserves_legacy_rows(tmp_path):
    store = TaskActivityStore(tmp_path)
    store.record(task_id='old', alias='Cursor', kind='command', summary='legacy')
    for task, alias in (('stop-me', 'Cursor'), ('next', 'Cursor'), ('peer', 'Codex')):
        store.record_acp(task, alias, dict(sessionUpdate='tool_call', toolCallId='same',
                                          kind='execute', title='Shell', status='in_progress'))
    store.finish_execution('stop-me', 'Cursor', 'stopped')
    store.record_acp('stop-me', 'Cursor', dict(sessionUpdate='tool_call_update', toolCallId='same',
                                               status='completed'))
    restored = TaskActivityStore(tmp_path)
    assert restored.list(task_id='old')['items'][0]['summary'] == 'legacy'
    stopped = restored.list(task_id='stop-me')
    assert stopped['executions']['stop-me']['status'] == 'stopped'
    assert not stopped['active_operations']
    assert stopped['items'][0]['state'] == 'cancelled'
    assert len(restored.list(alias='Cursor')['active_operations']) == 1
    assert len(restored.list(alias='Codex')['active_operations']) == 1
    assert 'gpt_return_status' not in stopped['executions']['stop-me']


def test_dispatcher_stop_is_recorded_separately_from_delivery(tmp_path):
    from cli_dispatcher.auto_transfer import parse_addressed_command

    def deliver(task):
        ev = normalize_codex_event(dict(type='item.started', item=dict(
            id='running', type='command_execution', status='in_progress', command='pytest -q')))
        hub.activity.record_cli(task.task_id, task.alias, ev)
        assert hub.activity.list(task_id=task.task_id)['active_operations']
        hub.stop_agent(task.alias)
        return dict(status='stopped')

    hub = MultiAgentHub(tmp_path, deliver=deliver, probe_executor=lambda _: {'available': True})
    hub.register(alias='Codex', repo=str(tmp_path), project_id='p', executor='codex')
    command = parse_addressed_command('<<<CURSOR_TASK>>>\ntarget: Codex\nCheck\n<<<END_CURSOR_TASK>>>')
    assert hub.route(command, source_id='offline-stop')['ok']
    report, = hub.process_ready(join_timeout=5)
    assert report['result'] == 'stopped'
    task_id = report['task']['task_id']
    view = hub.activity.list(task_id=task_id)
    assert view['executions'][task_id]['status'] == 'stopped'
    assert view['items'][0]['state'] == 'cancelled'
    assert not view['active_operations']
