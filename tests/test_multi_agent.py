"""Offline multi-agent routing: registry, target:, queues, results, no live Send."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from cli_dispatcher.auto_transfer import addressed_command, parse_addressed_command
from cli_dispatcher.multi_agent import MultiAgentHub, peel_target, probe_chat_availability


def task(alias, body, marker='x'):
    return (
        f'<<<CURSOR_TASK>>>\n'
        f'target: {alias}\n'
        f'{body} {marker}\n'
        f'<<<END_CURSOR_TASK>>>'
    )


def row(pin, *, available=True, selectable=True, target='wb1'):
    return dict(
        key=f'cursor-chat:{target}:{pin}',
        pin=pin, target_id=target, title=pin,
        available=available, selectable=selectable, status='Открыт',
        ws_url='ws://test',
    )


@pytest.fixture
def hub(tmp_path):
    sends = []
    chats = {
        'chat-a': row('chat-a'),
        'chat-b': row('chat-b'),
        'chat-c': row('chat-c', available=False),
    }

    def list_chats():
        return list(chats.values())

    def deliver(item):
        sends.append(item)
        return 'sent'

    def open_chat(item):
        chats[item['pin']] = row(item['pin'], available=True, target=item['target_id'])

    router = MultiAgentHub(tmp_path / 'multi', list_chats=list_chats, deliver=deliver, open_chat=open_chat)
    router.register(alias='alpha', chat_id='chat-a', repo=str(tmp_path / 'alpha'), title='Alpha', project_id='proj-a')
    router.register(alias='beta', chat_id='chat-b', repo=str(tmp_path / 'beta'), title='Beta', project_id='proj-b')
    router.register(alias='gamma', chat_id='chat-c', repo=str(tmp_path / 'gamma'), title='Gamma', project_id='proj-c')
    return router, sends, chats


def test_peel_target_and_addressed_command_compat():
    text = 'Привет\n<<<CURSOR_TASK>>>\ntarget: alpha\nСделай A\n<<<END_CURSOR_TASK>>>'
    parsed = parse_addressed_command(text)
    assert parsed.target == 'alpha'
    assert parsed.body == 'Сделай A'
    assert addressed_command(text) == 'Сделай A'
    assert peel_target('Сделай без target') == (None, 'Сделай без target')
    with pytest.raises(ValueError):
        peel_target('target: only')


def test_legacy_at_cursor_has_no_target():
    parsed = parse_addressed_command('@Cursor\nСтарое задание')
    assert parsed.target is None
    assert parsed.body == 'Старое задание'


def test_cursor_cli_preferences_persist_and_explicit_parameters_override(tmp_path):
    from cli_dispatcher.multi_agent import ParsedCommand

    root = tmp_path / 'multi'
    registered = '0ad57f85-8718-48df-b78d-f669f41cc8d1'
    session = '96504aa4-82e7-4df1-9385-b10acd01917d'
    hub = MultiAgentHub(root, list_chats=lambda: [], deliver=lambda _: pytest.fail('unexpected launch'))
    hub.register(alias='CursorCLI', executor='cursor_cli', chat_id=registered,
                 bound_at_ms=1, repo=str(tmp_path), project_id='Search')
    base = ParsedCommand(body='Task', target='CursorCLI', from_bridge=True)
    assert hub.route(base, source_id='unset', received_at_ms=2, gpt_binding='bound')['reason'] == (
        'cursor_acp_session_required'
    )
    with pytest.raises(ValueError, match='модел'):
        hub.set_cursor_cli_preferences('CursorCLI', 'ask', '')
    hub.set_cursor_cli_preferences('CursorCLI', 'agent', 'fixture[fast]')
    hub = MultiAgentHub(root, list_chats=lambda: [], deliver=lambda _: pytest.fail('unexpected launch'))
    record = hub.registry.get('CursorCLI')
    assert (record.cursor_mode, record.cursor_model) == ('agent', 'fixture[fast]')
    assert hub.route(base, source_id='missing-acp', received_at_ms=2, gpt_binding='bound')['reason'] == (
        'cursor_acp_session_required'
    )
    hub.results.store(project_id='Search', chat_id=registered, task_id='known', alias='CursorCLI',
                      status='answered', session_id=session, acp_diagnostics={'selected_model': 'fixture'})
    assert hub.route(base, source_id='default', received_at_ms=2, gpt_binding='bound')['ok']
    explicit = ParsedCommand(body='Task', target='CursorCLI', mode='ask', model='another', from_bridge=True)
    assert hub.route(explicit, source_id='explicit', received_at_ms=2, gpt_binding='bound')['ok']
    override = '93fee7cd-88f6-4c5e-ac8a-2bd8e9f59afc'
    explicit_agent = ParsedCommand(body='Task', target='CursorCLI', mode='agent', model='other',
                                   session=override, from_bridge=True)
    assert hub.route(explicit_agent, source_id='explicit-agent', received_at_ms=2, gpt_binding='bound')['ok']
    manual = ParsedCommand(body='Task', target='CursorCLI', from_bridge=True)
    assert hub.route(manual, source_id='manual', received_at_ms=2, manual_permit=object())['ok']
    queued = list(hub._lanes['CursorCLI'].queue)
    assert [(x.cursor_mode, x.model, x.acp_session) for x in queued] == [
        ('agent', 'fixture[fast]', session), ('ask', 'another', None),
        ('agent', 'other', override), ('agent', 'fixture[fast]', session),
    ]
    hub.stop_agent('CursorCLI')
    hub.set_cursor_cli_preferences('CursorCLI', 'ask', 'auto')
    assert hub._lanes['CursorCLI'].stop.is_set()
    restarted = MultiAgentHub(root)
    assert restarted.route(base, source_id='explicit-auto', received_at_ms=2, gpt_binding='bound')['ok']
    assert restarted._lanes['CursorCLI'].queue[0].model == 'auto'


def test_unknown_target_refuses_without_delivery(hub):
    router, sends, _ = hub
    parsed = parse_addressed_command(task('missing', 'Не туда'))
    result = router.route(parsed, source_id='src-1')
    assert result['result'] == 'unknown_target'
    assert sends == []
    assert router.process_ready() == []


def test_three_agents_route_independently(hub):
    router, sends, chats = hub
    chats['chat-c'] = row('chat-c', available=True)
    for alias, source in (('alpha', 's1'), ('beta', 's2'), ('gamma', 's3')):
        parsed = parse_addressed_command(task(alias, 'Работа', source))
        assert router.route(parsed, source_id=source)['ok'] is True
    reports = router.process_ready()
    reports += router.process_ready()
    assert len(reports) == 3
    assert {item['task']['alias'] for item in reports} == {'alpha', 'beta', 'gamma'}
    assert {item.body for item in sends} == {'Работа s1', 'Работа s2', 'Работа s3'}
    assert all(item.chat_id == {'alpha': 'chat-a', 'beta': 'chat-b', 'gamma': 'chat-c'}[item.alias] for item in sends)


def test_busy_agent_does_not_block_other(hub):
    router, sends, _ = hub
    assert router.route(parse_addressed_command(task('alpha', 'Первый', '1')), source_id='a1')['ok']
    assert router.route(parse_addressed_command(task('beta', 'Параллель', '2')), source_id='b1')['ok']
    assert router.route(parse_addressed_command(task('alpha', 'Второй', '3')), source_id='a2')['ok']
    # One pass: each lane runs at most one task, so beta is not stuck behind alpha's queue.
    first_pass = router.process_ready()
    assert {item['task']['alias'] for item in first_pass} == {'alpha', 'beta'}
    assert {item.body for item in sends} == {'Первый 1', 'Параллель 2'}
    second_pass = router.process_ready()
    assert [item['task']['alias'] for item in second_pass] == ['alpha']
    assert sends[-1].body == 'Второй 3'


def test_duplicate_source_not_resent(hub):
    router, sends, _ = hub
    parsed = parse_addressed_command(task('alpha', 'Один раз', 'dup'))
    assert router.route(parsed, source_id='same')['ok']
    again = router.route(parsed, source_id='same')
    assert again['result'] == 'duplicate'
    assert len(router.process_ready()) == 1
    assert len(sends) == 1
    assert router.process_ready() == []


def test_unavailable_chat_not_sent_elsewhere(hub):
    router, sends, chats = hub
    chats['chat-c'] = row('chat-c', available=False, selectable=False)
    parsed = parse_addressed_command(task('gamma', 'Фон', 'gone'))
    assert router.route(parsed, source_id='g1')['ok']
    report = router.process_ready()[0]
    assert report['result'] == 'unavailable'
    assert report['reason'] in ('panel_absent_from_dom', 'chat_not_in_window') or 'panel' in str(report.get('reason'))
    assert sends == []


def test_needs_open_then_deliver(hub):
    router, sends, chats = hub
    chats['chat-c'] = row('chat-c', available=False, selectable=True)
    parsed = parse_addressed_command(task('gamma', 'Открой', 'open'))
    assert router.route(parsed, source_id='g2')['ok']
    report = router.process_ready()[0]
    assert report['ok'] is True
    assert report['result'] == 'sent'
    assert sends[-1].chat_id == 'chat-c'


def test_results_stored_separately_on_concurrent_finish(hub, tmp_path):
    router, sends, chats = hub
    chats['chat-c'] = row('chat-c', available=True)
    ids = []
    for alias, source in (('alpha', 'r1'), ('beta', 'r2'), ('gamma', 'r3')):
        ids.append(router.route(parse_addressed_command(task(alias, 'Итог', source)), source_id=source)['task_id'])
    reports = router.process_ready()
    reports += router.process_ready()
    assert len(reports) == 3
    for alias, task_id, project in zip(('alpha', 'beta', 'gamma'), ids, ('proj-a', 'proj-b', 'proj-c')):
        stored = router.results.get(project, task_id)
        assert stored['alias'] == alias
        assert stored['status'] == 'sent'
        assert stored['chat_id'].startswith('chat-')
        assert (tmp_path / 'multi' / 'results' / project / f'{task_id}.json').is_file()


def test_handoff_context_compact(hub):
    router, _, _ = hub
    routed = router.route(parse_addressed_command(task('alpha', 'Контекст', 'h')), source_id='h1')
    router.process_ready()
    router.contexts.note_decision('proj-a', 'Оставили alpha')
    text = router.contexts.handoff('proj-a')
    assert 'project=proj-a' in text
    assert routed['task_id'] in text
    assert 'Оставили alpha' in text


def test_chat_belongs_to_project_before_send(hub):
    router, sends, _ = hub
    parsed = parse_addressed_command(task('alpha', 'Свой чат', 'own'))
    routed = router.route(parsed, source_id='own1')
    lane = router._lane(router.registry.get('alpha'))
    task_obj = lane.queue[0]
    task_obj.chat_id = 'chat-b'  # tamper
    report = router._run_task(lane, lane.take())
    assert report['result'] == 'chat_mismatch'
    assert sends == []
    assert router.results.get('proj-a', routed['task_id'])['status'] == 'refused'


def test_probe_hidden_not_available_without_proof():
    assert probe_chat_availability([], 'x')[0] == 'unavailable'
    assert probe_chat_availability([row('x', available=False, selectable=True)], 'x')[0] == 'needs_open'
    assert probe_chat_availability([row('x', available=False, selectable=False)], 'x')[0] == 'unavailable'
    assert probe_chat_availability([row('x', available=True)], 'x')[0] == 'available'


def test_registry_persists(tmp_path):
    first = MultiAgentHub(tmp_path / 'multi')
    first.register(alias='alpha', chat_id='chat-a', repo=str(tmp_path / 'a'))
    second = MultiAgentHub(tmp_path / 'multi')
    assert second.registry.get('alpha').chat_id == 'chat-a'
    data = json.loads((tmp_path / 'multi' / 'agents.json').read_text(encoding='utf-8'))
    assert 'alpha' in data['agents']


def test_codex_executor_skips_cursor_dom_and_stores_answer(tmp_path):
    delivered = []
    exit_diagnostics = {'terminal_event': 'turn.completed', 'stdout_eof_ms': 50, 'exit_code': 0}
    router = MultiAgentHub(
        tmp_path / 'multi', list_chats=lambda: (_ for _ in ()).throw(AssertionError('no Cursor probe')),
        probe_executor=lambda agent: {'available': True, 'detail': 'chatgpt_login'},
        deliver=lambda item: delivered.append(item) or {
            'status': 'sent', 'text': 'CODEX_OK', 'codex_exit_diagnostics': exit_diagnostics},
    )
    router.register(alias='Codex', repo=str(tmp_path), executor='codex', project_id='bridge')
    assert router.snapshot()['agents'][0]['status'] == 'available'
    routed = router.route(parse_addressed_command(task('Codex', 'Проверь проект')), source_id='codex-1')
    assert routed['ok'] is True
    report = router.process_ready()[0]
    assert report['result'] == 'sent' and report['answer'] == 'CODEX_OK'
    stored = router.results.get('bridge', routed['task_id'])
    assert stored['text'] == 'CODEX_OK'
    assert stored['codex_exit_diagnostics'] == exit_diagnostics
    assert delivered[0].executor == 'codex' and delivered[0].chat_id == ''


def test_default_agent_persists_and_missing_binding_does_not_fall_back(tmp_path):
    router = MultiAgentHub(tmp_path / 'multi')
    router.register(alias='Codex', repo=str(tmp_path), executor='codex')
    router.registry.set_default('Codex')
    restored = MultiAgentHub(tmp_path / 'multi')
    assert restored.registry.default_alias == 'Codex'
    assert restored.registry.default_selected_at_ms > 0
    restored.unregister('Codex')
    assert MultiAgentHub(tmp_path / 'multi').registry.default_alias == 'Codex'
    with pytest.raises(KeyError):
        restored.registry.resolve(restored.registry.default_alias)


def test_stop_one_agent_leaves_others(hub):
    router, sends, chats = hub
    chats['chat-c'] = row('chat-c', available=True)
    router.route(parse_addressed_command(task('alpha', 'A', '1')), source_id='1')
    router.route(parse_addressed_command(task('beta', 'B', '2')), source_id='2')
    router.stop_agent('alpha')
    reports = router.process_ready()
    assert [item['task']['alias'] for item in reports] == ['beta']
    assert [item.body for item in sends] == ['B 2']


def test_roster_text_and_status_request(hub):
    router, _, _ = hub
    text = router.roster_text()
    assert 'BRIDGE_AGENTS' in text
    assert 'alpha:' in text and 'beta:' in text and 'gamma:' in text
    assert MultiAgentHub.is_agents_status_request('bridge: agents')
    assert MultiAgentHub.is_agents_status_request('BRIDGE: AGENTS')
    assert not MultiAgentHub.is_agents_status_request('сделай agents')


def test_history_lists_results_by_alias(hub, tmp_path):
    router, _, chats = hub
    chats['chat-c'] = row('chat-c', available=True)
    router.route(parse_addressed_command(task('alpha', 'A', 'h')), source_id='h1')
    router.route(parse_addressed_command(task('beta', 'B', 'h')), source_id='h2')
    router.process_ready()
    alpha = router.history('alpha')
    assert alpha['alias'] == 'alpha'
    assert alpha['items'] and alpha['items'][0]['alias'] == 'alpha'
    assert all(item['alias'] == 'alpha' for item in alpha['items'])


def test_results_survive_clipboard_overwrite(hub, tmp_path):
    router, _, chats = hub
    chats['chat-c'] = row('chat-c', available=True)
    ids = []
    for alias, source in (('alpha', 'c1'), ('beta', 'c2')):
        ids.append(router.route(parse_addressed_command(task(alias, 'Отчёт', source)), source_id=source)['task_id'])
    router.process_ready()
    # Simulate clipboard replacement: disk results must remain distinct.
    clipboard = 'foreign clipboard noise'
    a = router.results.get('proj-a', ids[0])
    b = router.results.get('proj-b', ids[1])
    assert a['status'] == 'sent' and b['status'] == 'sent'
    assert a['task_id'] != b['task_id']
    assert clipboard not in json.dumps(a) and clipboard not in json.dumps(b)
    assert (tmp_path / 'multi' / 'results' / 'proj-a' / f'{ids[0]}.json').is_file()
    assert (tmp_path / 'multi' / 'results' / 'proj-b' / f'{ids[1]}.json').is_file()


def test_async_lane_b_finishes_while_a_holds(tmp_path):
    """Stalled agent A must not head-of-line-block agent B."""
    hold = threading.Event()
    finished = []

    def list_chats():
        return [row('chat-a'), row('chat-b')]

    def deliver(item):
        if item.alias == 'alpha':
            hold.wait(timeout=2)
            finished.append('alpha')
            return 'sent'
        finished.append('beta')
        return 'sent'

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=list_chats, deliver=deliver)
    hub.register(alias='alpha', chat_id='chat-a', repo=str(tmp_path / 'a'), project_id='pa')
    hub.register(alias='beta', chat_id='chat-b', repo=str(tmp_path / 'b'), project_id='pb')
    assert hub.route(parse_addressed_command(task('alpha', 'Hold', 'a')), source_id='a')['ok']
    assert hub.route(parse_addressed_command(task('beta', 'Fast', 'b')), source_id='b')['ok']
    started = hub.process_ready(wait=False)
    assert started == []
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and 'beta' not in finished:
        time.sleep(0.02)
    assert 'beta' in finished
    assert 'alpha' not in finished
    hold.set()
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and 'alpha' not in finished:
        time.sleep(0.02)
    assert 'alpha' in finished
    reports = []
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and {item['task']['alias'] for item in reports} != {'alpha', 'beta'}:
        reports.extend(hub.drain_completions())
        time.sleep(0.02)
    assert {item['task']['alias'] for item in reports} == {'alpha', 'beta'}


def test_cursor_probe_failure_does_not_zero_codex(tmp_path):
    def list_chats():
        raise RuntimeError('cdp_down')

    def probe(agent):
        return dict(available=True, detail='chatgpt_login')

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=list_chats, probe_executor=probe)
    hub.register(alias='cursor', chat_id='chat-a', repo=str(tmp_path / 'c'), project_id='pc')
    hub.register(alias='codex', chat_id='', repo=str(tmp_path / 'x'), project_id='px', executor='codex')
    snap = hub.snapshot()
    by_alias = {agent['alias']: agent for agent in snap['agents']}
    assert by_alias['cursor']['availability'] == 'unavailable'
    assert by_alias['cursor']['source'] == 'desktop-cdp'
    assert by_alias['codex']['availability'] == 'available'
    assert by_alias['codex']['source'] == 'codex'
    assert by_alias['codex']['checked_at_ms']


def test_per_agent_stop_and_global_stop_no_redelivery(hub):
    router, sends, _ = hub
    assert router.route(parse_addressed_command(task('alpha', 'A', 's1')), source_id='s1')['ok']
    assert router.route(parse_addressed_command(task('beta', 'B', 's2')), source_id='s2')['ok']
    router.stop_agent('alpha')
    reports = router.process_ready()
    assert {item['task']['alias'] for item in reports} == {'beta'}
    assert [item.alias for item in sends] == ['beta']
    router.stop_all()
    assert router.route(parse_addressed_command(task('beta', 'Again', 's3')), source_id='s3')['result'] == 'stopped'
    assert router.process_ready() == []
    assert [item.alias for item in sends] == ['beta']


def test_accepts_new_work_while_executor_busy(tmp_path):
    hold = threading.Event()
    finished = []
    sends = []

    def deliver(item):
        if item.alias == 'alpha':
            hold.wait(timeout=2)
        finished.append(item.source_id)
        sends.append(item)
        return 'sent'

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=lambda: [row('chat-a'), row('chat-b')],
                        deliver=deliver)
    hub.register(alias='alpha', chat_id='chat-a', repo=str(tmp_path / 'a'), project_id='pa')
    hub.register(alias='beta', chat_id='chat-b', repo=str(tmp_path / 'b'), project_id='pb')
    assert hub.route(parse_addressed_command(task('alpha', 'First', '1')), source_id='a1')['ok']
    hub.process_ready(wait=False)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and not hub._lanes['alpha'].busy:
        time.sleep(0.02)
    assert hub._lanes['alpha'].busy
    assert hub.route(parse_addressed_command(task('alpha', 'Second', '2')), source_id='a2')['ok']
    assert hub.route(parse_addressed_command(task('beta', 'Other', '3')), source_id='b1')['ok']
    assert [task.source_id for task in hub._lanes['alpha'].queue] == ['a2']
    hub.process_ready(wait=False)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and 'b1' not in finished:
        time.sleep(0.02)
    assert 'b1' in finished
    assert 'a2' not in finished
    hold.set()
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and 'a2' not in finished:
        hub.process_ready(wait=False)
        time.sleep(0.02)
    assert 'a1' in finished and 'a2' in finished


def test_max_parallel_defaults_to_two_across_lanes(tmp_path):
    started = []
    release = {alias: threading.Event() for alias in ('alpha', 'beta', 'gamma')}

    def deliver(item):
        started.append(item.alias)
        release[item.alias].wait(timeout=2)
        return 'sent'

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=lambda: [
        row('chat-a'), row('chat-b'), row('chat-c')], deliver=deliver)
    assert hub.max_parallel == 2
    for alias, pin, repo in (
            ('alpha', 'chat-a', 'a'), ('beta', 'chat-b', 'b'), ('gamma', 'chat-c', 'c')):
        hub.register(alias=alias, chat_id=pin, repo=str(tmp_path / repo), project_id='p-' + alias)
        assert hub.route(parse_addressed_command(task(alias, 'Go', alias)), source_id=alias)['ok']
    hub.process_ready(wait=False)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and len(started) < 2:
        time.sleep(0.02)
    assert len(started) == 2
    assert len(hub._lanes['gamma'].queue) + len(hub._lanes['alpha'].queue) + len(hub._lanes['beta'].queue) >= 1
    assert sum(1 for lane in hub._lanes.values() if lane.busy) == 2
    for alias in list(started):
        release[alias].set()
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and len(started) < 3:
        hub.process_ready(wait=False)
        time.sleep(0.02)
    assert set(started) == {'alpha', 'beta', 'gamma'}
    for event in release.values():
        event.set()
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and any(lane.busy for lane in hub._lanes.values()):
        time.sleep(0.02)


def test_same_workdir_serialized_across_aliases(tmp_path):
    shared = tmp_path / 'shared'
    shared.mkdir()
    order = []
    hold_first = threading.Event()

    def deliver(item):
        order.append(item.alias + ':start')
        if item.alias == 'alpha':
            hold_first.wait(timeout=2)
        order.append(item.alias + ':done')
        return 'sent'

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=lambda: [row('chat-a'), row('chat-b')],
                        deliver=deliver)
    hub.register(alias='alpha', chat_id='chat-a', repo=str(shared), project_id='pa')
    hub.register(alias='beta', chat_id='chat-b', repo=str(shared), project_id='pb')
    assert hub.route(parse_addressed_command(task('alpha', 'A', '1')), source_id='a')['ok']
    assert hub.route(parse_addressed_command(task('beta', 'B', '2')), source_id='b')['ok']
    hub.process_ready(wait=False)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and 'alpha:start' not in order:
        time.sleep(0.02)
    assert 'alpha:start' in order
    assert 'beta:start' not in order
    assert hub._lanes['beta'].busy is False
    assert len(hub._lanes['beta'].queue) == 1
    hold_first.set()
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and 'beta:done' not in order:
        hub.process_ready(wait=False)
        time.sleep(0.02)
    assert order.index('alpha:done') < order.index('beta:start')


def test_queued_tasks_survive_hub_restart_without_relaunching_uncertain(tmp_path):
    root = tmp_path / 'multi'
    first = MultiAgentHub(root, list_chats=lambda: [row('chat-a'), row('chat-b')],
                          deliver=lambda item: 'sent')
    first.register(alias='alpha', chat_id='chat-a', repo=str(tmp_path / 'a'), project_id='pa')
    first.register(alias='beta', chat_id='chat-b', repo=str(tmp_path / 'b'), project_id='pb')
    queued = first.route(parse_addressed_command(task('alpha', 'Keep', 'k')), source_id='keep')
    assert queued['ok']
    # Simulate an in-flight crash: leave a disk result as uncertain and do not requeue it.
    first.results.store(project_id='pa', chat_id='chat-a', task_id='crash-1', alias='alpha',
                        status='uncertain', detail='lost mid-flight', request_text='crash')
    restored = MultiAgentHub(root, list_chats=lambda: [row('chat-a'), row('chat-b')],
                             deliver=lambda item: 'sent')
    assert [task.source_id for task in restored._lanes['alpha'].queue] == ['keep']
    assert restored.results.get('pa', 'crash-1')['status'] == 'uncertain'
    reports = restored.process_ready()
    assert [item['task']['task_id'] for item in reports if item.get('task')] == [queued['task_id']]
    assert restored.results.get('pa', 'crash-1')['status'] == 'uncertain'


def test_cancel_queued_task_leaves_other_lanes_running(tmp_path):
    hold = threading.Event()
    finished = []

    def deliver(item):
        if item.alias == 'beta':
            hold.wait(timeout=2)
        finished.append(item.alias)
        return 'sent'

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=lambda: [row('chat-a'), row('chat-b')],
                        deliver=deliver)
    hub.register(alias='alpha', chat_id='chat-a', repo=str(tmp_path / 'a'), project_id='pa')
    hub.register(alias='beta', chat_id='chat-b', repo=str(tmp_path / 'b'), project_id='pb')
    a1 = hub.route(parse_addressed_command(task('alpha', 'Drop', '1')), source_id='a1')
    a2 = hub.route(parse_addressed_command(task('alpha', 'Keep', '2')), source_id='a2')
    assert hub.route(parse_addressed_command(task('beta', 'Run', '3')), source_id='b1')['ok']
    assert hub.cancel_task(a1['task_id']) is True
    assert [task.source_id for task in hub._lanes['alpha'].queue] == ['a2']
    hub.process_ready(wait=False)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and not hub._lanes['beta'].busy:
        time.sleep(0.02)
    assert hub._lanes['beta'].busy
    hold.set()
    reports = []
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and len(reports) < 2:
        reports.extend(hub.drain_completions())
        time.sleep(0.02)
    aliases = {item['task']['alias'] for item in reports}
    assert 'alpha' in aliases and 'beta' in aliases
    assert hub.results.get('pa', a1['task_id'])['status'] == 'stopped'
    assert a2['task_id'] in {item['task']['task_id'] for item in reports}


def test_one_lane_failure_does_not_block_others(hub):
    router, sends, _ = hub

    def deliver(item):
        if item.alias == 'alpha':
            raise RuntimeError('boom')
        sends.append(item)
        return 'sent'

    router.deliver = deliver
    assert router.route(parse_addressed_command(task('alpha', 'Fail', '1')), source_id='a')['ok']
    assert router.route(parse_addressed_command(task('beta', 'Ok', '2')), source_id='b')['ok']
    reports = {item['task']['alias']: item for item in router.process_ready()}
    assert reports['alpha']['result'] == 'error'
    assert reports['beta']['result'] == 'sent'
    assert [item.alias for item in sends] == ['beta']


def test_stopped_cursor_cli_keeps_stopped_detail_not_probe_ready(tmp_path):
    """STOP must not inherit probe readiness (cursor_cli_ready) as the failure reason."""
    from cli_dispatcher.multi_agent import CURSOR_CLI_ALIAS, ParsedCommand

    session = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
    hub = MultiAgentHub(
        tmp_path / 'multi',
        list_chats=lambda: [],
        probe_executor=lambda _agent: dict(available=True, detail='cursor_cli_ready'),
        deliver=lambda _task: dict(status='stopped'),
    )
    (tmp_path / 'repo').mkdir()
    hub.register(alias=CURSOR_CLI_ALIAS, chat_id=session, repo=str(tmp_path / 'repo'),
                 project_id='p', executor='cursor_cli', bound_at_ms=1, cursor_mode='ask')
    routed = hub.route(ParsedCommand(body='Work', target=CURSOR_CLI_ALIAS),
                       source_id='s1', received_at_ms=11)
    assert routed['ok'] or routed.get('result') == 'queued'
    report = hub.process_ready()[0]
    stored = hub.results.get('p', routed['task_id'])
    assert report['result'] == 'stopped'
    assert stored['status'] == 'stopped'
    assert stored['detail'] == 'stopped'
