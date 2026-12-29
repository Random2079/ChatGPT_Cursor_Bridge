"""Production Bridge wiring with an isolated native host, queue and fake CLI results."""
import hashlib
import io
import json
import socket
import struct
import threading
import time
from types import SimpleNamespace

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher import automatic_send_auth, gpt_return_auth, transfer_mode_prefs
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.transfer_window import TransferWindowHost
from experiments.chrome_handoff import native_host, return_wire

PIN = '0000c001-0000-4000-8000-00000000c001'
ORIGIN = 'chrome-extension://' + 'a' * 32 + '/'
SESSION = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'


def settle_dispatch(svc, want, *, timeout=5.0):
    """Poll async MultiAgentHub completions without blocking production acceptance."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = svc._dispatch_extension_inbox()
        hub = getattr(svc, '_multi_agent_hub', None)
        busy = bool(hub and any(lane.busy for lane in hub._lanes.values()))
        if last == want and not busy:
            return last
        if last == want and want in ('refused', 'stopped', 'unavailable', 'error', 'duplicate'):
            return last
        time.sleep(0.02)
    assert last == want, f'expected {want!r}, got {last!r}'
    return last


def request(path, message, *, target=None):
    output = target if target is not None else io.BytesIO()
    encoded = json.dumps(message).encode('utf-8')
    native_host.serve(json.loads(path.read_text(encoding='utf-8')), ORIGIN,
                      io.BytesIO(struct.pack('<I', len(encoded)) + encoded), output, path)
    if target is None:
        output.seek(0)
        return native_host.read_message(output)


def attach(config, doc='doc-one'):
    hello = request(config, dict(kind='hello', chat_id=PIN, document_id=doc))
    return dict(chat_id=PIN, document_id=doc, lease=hello['lease'])


def capture(config, source, alias, response_id='response-one', *, body='Offline fixture'):
    route = f'target: {alias}\n' if alias else ''
    text = f'<<<CURSOR_TASK>>>\n{route}{body}\n<<<END_CURSOR_TASK>>>'
    now = time.time_ns() // 1_000_000
    return request(config, dict(source, kind='candidate', response_id=response_id,
                                anchor_id='anchor', text=text, complete=True,
                                transition='streaming_to_complete', completed_at_ms=now-500, detected_at_ms=now,
                                sha256=hashlib.sha256(text.encode()).hexdigest()))


def commit_request(source, offer):
    return dict(source, kind='return_commit', **{
        key: offer[key] for key in ('item_id', 'binding_id', 'grant', 'payload_sha256')})


@pytest.fixture
def rig(tmp_path, monkeypatch):
    all_services = []
    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()

    set_journal_path(tmp_path / 'journal.sqlite3')
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a'*32, binding_id='original',
                                      inbox=str(tmp_path / 'inbox.sqlite3'))), encoding='utf-8')

    def cdp_forbidden(*args, **kwargs):
        pytest.fail('Automatic GPT return must not touch CDP')

    connect = socket.socket.connect

    def connect_without_cdp(sock, address):
        if isinstance(address, tuple) and address[1] in (9222, 9226):
            cdp_forbidden()
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, 'connect', connect_without_cdp)
    monkeypatch.setattr('cli_dispatcher.gpt_return_deliver.open_chatgpt_page_for_pin', cdp_forbidden)
    monkeypatch.setattr('cli_dispatcher.gpt_return_deliver.deliver_via_cdp', cdp_forbidden)
    monkeypatch.setattr('bridge.cdp.discover.list_chatgpt_chats', cdp_forbidden)

    def start():
        svc = DesktopService(tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
                             is_fixture=False, chrome_session_id=PIN)
        all_services.append(svc)
        monkeypatch.setattr(svc, '_extension_config', lambda: config)
        monkeypatch.setattr(svc, '_read_cursor_answer_for_return', cdp_forbidden)
        monkeypatch.setattr(svc, 'automatic_cursor_view', lambda **_: svc._gpt_return().view())
        return svc

    yield SimpleNamespace(start=start, config=config, tmp=tmp_path)
    for svc in reversed(all_services):
        if not svc.closed:
            svc.close()
    set_journal_path(None)
    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()


def test_manual_cli_history_has_no_gpt_receipt(rig, monkeypatch):
    service = rig.start()
    hub = service._multi_agent()
    hub.register(alias='CursorCLI', repo=str(rig.tmp), executor='cursor_cli',
                 chat_id=SESSION, bound_at_ms=1)
    hub.probe_executor = lambda task: {'available': True}
    monkeypatch.setattr(service, '_deliver_cursor_cli_task',
                        lambda task: {'status': 'sent', 'text': 'Offline local answer'})
    item = service.send_manual_agent_task('CursorCLI', 'Manual task', 'ask')
    deadline = time.monotonic() + 3
    history = []
    while time.monotonic() < deadline and not history:
        history = service.list_multi_agent_history()['items']
        if not history:
            time.sleep(0.02)
    row, = history
    assert row['task_id'] == item['task_id']
    assert row['execution_status'] == 'completed'
    assert row['gpt_return_status'] == 'local'
    assert row['gpt_return_detail'] == 'manual_task_no_gpt_origin'
    assert service._gpt_return().queue.snapshot()['items'] == []


def test_sandbox_never_runs_legacy_pending_task_on_restart(rig, monkeypatch):
    from cli_dispatcher.auto_transfer import parse_addressed_command
    from cli_dispatcher.multi_agent import MultiAgentHub
    from experiments.chrome_handoff.native_store import NativeStore

    svc = rig.start()
    original = MultiAgentHub(svc.data_dir / 'multi_agent')
    original.register(alias='Codex', repo=str(rig.tmp), executor='codex')
    parsed = parse_addressed_command('<<<CURSOR_TASK>>>\ntarget: Codex\nLegacy task\n<<<END_CURSOR_TASK>>>')
    accepted = original.route(parsed, source_id='legacy', gpt_binding='original')
    task_id = accepted['task_id']
    store = NativeStore(rig.tmp / 'inbox.sqlite3', PIN)
    meta = json.dumps(dict(route_task_id=task_id, target='Codex', owner_pid=15))
    with store.connect() as db:
        db.execute("INSERT INTO events VALUES(469,?,'legacy','digest','{}','pending',?)", (PIN, meta))

    monkeypatch.setattr(svc, '_deliver_codex_task', lambda _: pytest.fail('Legacy task replayed'))
    hub = svc._multi_agent()
    assert hub.process_ready()[0]['reason'] == 'inbox_owner_unverified'
    assert hub.quarantined()[0]['task_id'] == task_id
    assert hub.route(parsed, source_id='legacy', gpt_binding='original')['result'] == 'duplicate'
    with store.connect() as db:
        assert tuple(db.execute('SELECT state,result FROM events WHERE id=469').fetchone()) == ('pending', meta)


@pytest.mark.parametrize('alias', ['CursorCLI', 'Codex'])
def test_completed_cli_task_survives_missing_extension_and_both_restarts(rig, alias, monkeypatch):
    svc = rig.start()
    hub = svc._multi_agent()
    executor = 'cursor_cli' if alias == 'CursorCLI' else 'codex'
    hub.register(alias=alias, repo=str(rig.tmp), executor=executor,
                 chat_id=SESSION if executor == 'cursor_cli' else '',
                 bound_at_ms=1 if executor == 'cursor_cli' else 0, cursor_mode='ask')
    hub.probe_executor = lambda task: {'available': True}

    attempts = []

    def complete(task):
        attempts.append(task)
        return dict(status='sent', text=f'Offline answer from {alias}')

    monkeypatch.setattr(svc, '_deliver_cursor_cli_task', complete)
    monkeypatch.setattr(svc, '_deliver_codex_task', complete)
    transfer_mode_prefs.save(svc._transfer_mode_prefs_path(), auto_send=True, auto_return=True)
    svc._restore_transfer_mode_prefs()
    source = attach(rig.config)
    assert capture(rig.config, source, alias)['ok']
    # Agent result arrives before Chrome can reach any return endpoint.
    assert settle_dispatch(svc, 'sent') == 'sent'
    assert len(attempts) == 1 and attempts[0].gpt_binding == 'original'
    history = svc.list_multi_agent_history(alias)['items'][0]
    assert history['gpt_return_status'] == 'pending'
    assert history['text'] == f'Offline answer from {alias}'
    assert request(rig.config, dict(source, kind='return_poll', insert_guard=True))['error'] == 'return_connection_lost'
    svc.close()
    gpt_return_auth.reset_process_state()
    svc = rig.start()
    svc._restore_transfer_mode_prefs()
    assert svc._poll_gpt_return()['gpt_return']['pending'] == 1
    # Reloading the extension rotates the lease. Its old document cannot poll or Send.
    replacement = attach(rig.config, 'doc-after-restart')
    assert not request(rig.config, dict(source, kind='return_poll', insert_guard=True))['ok']
    offer = request(rig.config, dict(replacement, kind='return_poll', insert_guard=True))['offer']
    assert 'Offline answer from ' + alias in offer['payload']
    commit = commit_request(replacement, offer)
    assert request(rig.config, dict(commit, kind='return_prepare'))['prepared']
    assert request(rig.config, commit)['committed']
    assert request(rig.config, dict(commit, kind='return_ack', outcome='sent', turn_id='posted-user-turn'))['recorded']
    assert not request(rig.config, commit)['ok']
    assert svc.list_multi_agent_history(alias)['items'][0]['gpt_return_status'] == 'sent'
    svc.close()
    assert not return_wire.endpoint_path(rig.config).exists()


def queue_reply(svc, task_id='task-1', binding='original'):
    svc._note_gpt_return_expects([{
        'result': 'sent', 'answer': 'Offline answer',
        'task': dict(project_id='test', chat_id=SESSION, task_id=task_id, alias='CursorCLI',
                     gpt_binding=binding, status='sent'),
    }], gpt_binding='wrong-fallback')


def test_final_scroll_refusal_shows_answer_without_pending_or_uncertain_return(rig):
    svc = rig.start()
    source = attach(rig.config)
    gpt_return_auth.arm_on()
    queue_reply(svc)
    svc._poll_gpt_return()
    poll = request(rig.config, dict(source, kind='return_poll', insert_guard=True))
    assert poll['diagnostics_v1']
    offer = poll['offer']
    commit = commit_request(source, offer)
    build = 'a' * 64
    now = time.time_ns() // 1_000_000
    assert request(rig.config, dict(commit, kind='return_prepare', diagnostics={'build': build}))['prepared']
    trace = dict(commit, kind='return_trace', diagnostics={'events': {
        'after_insert': dict(at_ms=now, metrics=dict(scrollTop=12, secret=42)),
        'unknown_stage': dict(at_ms=now, reason='private'),
    }})
    assert not request(rig.config, dict(trace, grant='b' * 64))['ok']
    assert request(rig.config, trace)['recorded']
    assert request(rig.config, commit)['committed']
    assert svc._poll_gpt_return()['gpt_return']['sending'] == 1
    ack = dict(commit, kind='return_ack', outcome='not_attempted', turn_id='', reason='send_not_at_latest')
    assert request(rig.config, ack)['recorded']
    view = svc._poll_gpt_return()['gpt_return']
    assert (view['pending'], view['uncertain'], view['sent']) == (0, 0, 0)
    assert svc._extension_poll()['extension']['uncertain'] == 0
    history = next(row for row in svc.list_multi_agent_history()['items'] if row['task_id'] == 'task-1')
    assert (history['status'], history['gpt_return_status']) == ('answered', 'not_attempted')
    assert history['gpt_return_detail'] == 'send_not_at_latest'
    assert request(rig.config, dict(trace, diagnostics={'events': {
        'after_cleanup': dict(at_ms=now, hidden=True),
    }}))['recorded']
    reopened = GptReturnQueue(rig.tmp / 'state/gpt_return', extension=True).snapshot()['items'][0]
    assert set(reopened['extension_timing_ms']) >= {'first_poll', 'return_prepare', 'return_commit', 'return_ack'}
    assert reopened['extension_diagnostics'] == {'build': build, 'events': {
        'after_insert': dict(at_ms=now, metrics=dict(scrollTop=12)),
        'after_cleanup': dict(at_ms=now, hidden=True),
    }}
    log = svc.copy_auto_transfer_diagnostics('test-mini')['text']
    entry = next(json.loads(line) for line in log.splitlines() if line.startswith('{"task_id"'))
    assert (entry['status'], entry['reason'], entry['extension_build']) == ('not_attempted', 'send_not_at_latest', build)
    assert 0 <= entry['wait_ms'] <= entry['elapsed_ms']
    queue_reply(svc)
    assert request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer'] is None
    assert not request(rig.config, commit)['ok']


def test_uncertain_attempt_is_terminal_after_bridge_restart(rig):
    svc = rig.start()
    source = attach(rig.config)
    gpt_return_auth.arm_on()
    svc._poll_gpt_return()
    queue_reply(svc)
    offer = request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer']
    commit = commit_request(source, offer)
    assert request(rig.config, dict(commit, kind='return_prepare'))['prepared']

    class ClosedChromePipe:
        def write(self, _):
            raise BrokenPipeError('lost reply')

    with pytest.raises(BrokenPipeError):
        request(rig.config, commit, target=ClosedChromePipe())
    svc.close()
    svc = rig.start()
    source = attach(rig.config, 'fresh-doc')
    view = svc._poll_gpt_return()['gpt_return']
    assert view['uncertain'] == 1 and view['pending'] == 0
    queue_reply(svc)  # A duplicate completion cannot revive uncertain work.
    assert request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer'] is None
    assert not request(rig.config, commit)['ok']
    assert len(svc._gpt_return().queue.snapshot()['items']) == 1


@pytest.mark.parametrize('stage', ['composer', 'receipt'])
def test_return_diagnostics_persist_without_draft_text_or_delivery_promotion(rig, stage):
    svc = rig.start()
    source = attach(rig.config)
    gpt_return_auth.arm_on()
    queue_reply(svc)
    svc._poll_gpt_return()
    offer = request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer']
    commit = commit_request(source, offer)
    assert request(rig.config, dict(commit, kind='return_prepare'))['prepared']
    now = time.time_ns() // 1_000_000
    if stage == 'composer':
        clean = dict(at_ms=now, reason='preflight', expected_length=3, actual_length=4,
                     first_diff_index=3, expected_code_point=None, actual_code_point=10,
                     expected_sha256='a' * 64, actual_sha256='b' * 64)
        events = {'composer_mismatch': dict(clean, actual_text='private text', turn_id='wrong_stage')}
        expected = {'composer_mismatch': clean}
        result = request(rig.config, dict(commit, kind='return_fail',
            reason='preflight_composer_text_mismatch', insert_at_ms=now,
            diagnostics={'events': events}))
        assert result.get('deferred') is True
        status = 'held_draft'
    else:
        assert request(rig.config, commit)['committed']
        earlier = dict(at_ms=now, reason='no_new_user_turn', editor_state='expected_text')
        observation = dict(at_ms=now + 100, reason='user_turn_text_mismatch',
                           editor_state='empty', turn_id='new-user')
        discovered = dict(at_ms=now + 100, editor_state='empty', turn_id='new-user')
        expected = {'receipt_observation': observation, 'receipt_rejection': observation,
                    'receipt_user_turn': discovered}
        events = {name: dict(event, actual_text='private text', expected_sha256='a' * 64)
                  for name, event in expected.items()}
        result = request(rig.config, dict(commit, kind='return_ack', outcome='uncertain',
            turn_id='', reason='send_receipt_timeout', diagnostics={'events': events}))
        assert request(rig.config, dict(commit, kind='return_trace',
            diagnostics={'events': {'receipt_observation': earlier}}))['recorded']
        status = 'uncertain'
    assert result['recorded']
    reopened = GptReturnQueue(rig.tmp / 'state/gpt_return', extension=True).snapshot()['items'][0]
    assert reopened['status'] == status
    assert reopened['extension_diagnostics']['events'] == expected
    logs = svc.copy_auto_transfer_diagnostics()['text']
    entry = next(json.loads(line) for line in logs.splitlines() if line.startswith('{"task_id"'))
    assert entry['document_events'] == expected
    reoffer = request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer']
    if stage == 'composer':
        assert reoffer and reoffer['item_id'] == commit['item_id']
    else:
        assert reoffer is None


@pytest.mark.parametrize('action', ['stop', 'rebind', 'project_busy'])
def test_existing_desktop_owner_revokes_offer_before_send(rig, action):
    svc = rig.start()
    source = attach(rig.config)
    gpt_return_auth.arm_on()
    queue_reply(svc)
    svc._poll_gpt_return()
    offer = request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer']
    commit = commit_request(source, offer)
    assert request(rig.config, dict(commit, kind='return_prepare'))['prepared']
    if action == 'stop':
        svc.stop_multi_agent()
    elif action == 'rebind':
        assert request(rig.config, dict(kind='rebind', chat_id=PIN))['ok']
    else:
        svc.busy = True
    try:
        assert not request(rig.config, commit)['ok']
    finally:
        svc.busy = False
    queue_reply(svc)
    queue = svc._gpt_return().queue
    assert len(queue.snapshot()['items']) == 1
    assert queue.snapshot()['items'][0]['gpt_binding'] == 'original'
    assert not queue.snapshot()['items'][0].get('extension_attempt')
    if action == 'rebind':
        new_source = attach(rig.config, 'new-doc')
        assert request(rig.config, dict(new_source, kind='return_poll', insert_guard=True))['offer'] is None
    if action == 'stop':
        assert queue.snapshot()['items'][0]['status'] == 'not_attempted'


def test_legacy_history_retained_without_replaying_ambiguous_cdp_results(rig):
    legacy = GptReturnQueue(rig.tmp / 'state/gpt_return')
    statuses = ('pending', 'held_pin', 'sending', 'sent', 'held_draft')
    for old_status in statuses:
        legacy.expect(project_id='p', chat_id=SESSION, task_id=old_status, gpt_binding='original')
        row = legacy.match_answer(SESSION, f'archived {old_status}')
        if old_status != 'pending':
            legacy.mark(row['item_id'], old_status, 'legacy detail')
    source = attach(rig.config)
    svc = rig.start()
    gpt_return_auth.arm_on()
    view = svc._poll_gpt_return()['gpt_return']
    assert (view['sent'], view['uncertain'], view['pending']) == (1, 3, 1)
    assert [row['text'] for row in svc._gpt_return().queue.snapshot()['items']] == [
        f'archived {status}' for status in statuses]
    offer = request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer']
    assert 'archived held_draft' in offer['payload']


def test_hidden_transfer_monitor_starts_return_endpoint_without_creating_window(rig):
    svc = rig.start()
    polled = threading.Event()
    host = TransferWindowHost(svc, lambda: pytest.fail('Hidden panel must not create a window'))

    def poll():
        svc._poll_gpt_return()
        polled.set()

    host.poll_once = poll
    try:
        host.start_polling()
        assert polled.wait(5)
        host.restore_view()
        assert host.window is None
        assert return_wire.endpoint_path(rig.config).exists()
    finally:
        host.shutdown()


def test_control_catalog_and_models_return_to_pinned_source_without_running_an_agent(rig, monkeypatch):
    svc = rig.start()
    svc.projects['fixture'] = rig.tmp
    hub = svc._multi_agent()
    hub.register(alias='Codex', repo=str(rig.tmp), executor='codex')
    hub.registry.set_default('Codex')
    hub.deliver = lambda task: pytest.fail('Control must not execute a task')
    monkeypatch.setattr('cli_dispatcher.model_prefs.cursor_model_catalog',
                        lambda path, *, refresh: ['fixture-model'] if refresh else [])
    source = attach(rig.config)
    automatic_send_auth.arm_once()
    assert capture(rig.config, source, '', 'catalog', body='bridge: catalog')['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    assert automatic_send_auth.status()['mode'] == 'disarmed'
    automatic_send_auth.arm_on()
    assert capture(rig.config, source, '', 'models', body='bridge: models CursorCLI')['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    assert svc._dispatch_extension_inbox() == 'idle'
    items = svc._gpt_return().queue.snapshot()['items']
    assert len(items) == 2 and {item['gpt_binding'] for item in items} == {'original'}
    replies = [json.loads(item['text'].split('\n', 1)[1]) for item in items]
    assert replies[0]['projects']['Codex'][0]['target'] == 'Codex'
    assert replies[0]['projects']['CursorCLI'][0]['id'] == 'fixture'
    assert replies[1]['models'] == ['fixture-model']
    gpt_return_auth.arm_on()
    svc._poll_gpt_return()
    offer = request(rig.config, dict(source, kind='return_poll', insert_guard=True))['offer']
    assert 'BRIDGE_AGENT_CONTROL' in offer['payload'] and 'bridge: models' in offer['payload']
    commit = commit_request(source, offer)
    assert request(rig.config, dict(commit, kind='return_prepare'))['prepared']
    assert request(rig.config, commit)['committed']
    assert request(rig.config, dict(commit, kind='return_ack', outcome='sent', turn_id='catalog-posted'))['recorded']
    assert not request(rig.config, commit)['ok']


def test_control_cursor_create_list_and_reject_cross_project_selection(rig, monkeypatch):
    svc = rig.start()
    other = rig.tmp / 'other'
    other.mkdir()
    svc.projects.update(fixture=rig.tmp, other=other)
    created = []
    monkeypatch.setattr('cli_dispatcher.cursor_cli_sessions.create_cli_session',
                        lambda workspace: created.append(workspace) or SESSION)
    monkeypatch.setattr('cli_dispatcher.cursor_cli_sessions.list_cli_sessions', lambda **_: [])
    source = attach(rig.config)
    automatic_send_auth.arm_on()
    assert capture(rig.config, source, '', 'create', body='bridge: create CursorCLI fixture')['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    assert svc._cursor_cli_store().session_id == SESSION and created == [rig.tmp]
    assert capture(rig.config, source, '', 'sessions', body='bridge: sessions CursorCLI fixture')['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    assert capture(rig.config, source, '', 'mismatch', body=f'bridge: select CursorCLI other {SESSION}')['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    items = svc._gpt_return().queue.snapshot()['items']
    replies = [json.loads(item['text'].split('\n', 1)[1]) for item in items]
    assert replies[1]['sessions'][0]['id'] == SESSION
    assert not replies[2]['ok'] and svc._cursor_cli_store().cwd == str(rig.tmp)
    assert svc._dispatch_extension_inbox() == 'idle' and created == [rig.tmp]


def test_control_stop_and_rearm_between_codex_create_and_select(rig, monkeypatch):
    svc = rig.start()
    hub = svc._multi_agent()
    hub.register(alias='Codex', repo=str(rig.tmp), executor='codex')
    def interrupted_create(*_):
        automatic_send_auth.stop()
        automatic_send_auth.arm_on()
        return SESSION
    monkeypatch.setattr('cli_dispatcher.codex_catalog.create_session', interrupted_create)
    monkeypatch.setattr(svc._codex_auto_executor, 'check_session', lambda *args: SESSION)
    source = attach(rig.config)
    automatic_send_auth.arm_on()
    assert capture(rig.config, source, '', 'create', body='bridge: create Codex Codex')['ok']
    assert svc._dispatch_extension_inbox() == 'stopped'
    assert svc._codex_auto_executor.session_view('Codex', str(rig.tmp))['active'] == ''
    assert not svc._gpt_return().queue.snapshot()['items']


def test_control_codex_create_enforces_busy_lane_and_keeps_project_after_restart(rig, monkeypatch):
    svc = rig.start()
    hub = svc._multi_agent()
    hub.register(alias='Codex', repo=str(rig.tmp), executor='codex')
    lane = hub._lanes['Codex']
    launches = []
    monkeypatch.setattr('cli_dispatcher.codex_catalog.create_session',
                        lambda repo, title: launches.append(repo) or SESSION)
    monkeypatch.setattr(svc._codex_auto_executor, 'check_session', lambda repo, session: session)
    source = attach(rig.config)
    automatic_send_auth.arm_on()
    lane.busy = True
    assert capture(rig.config, source, '', 'busy', body='bridge: create Codex Codex')['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    assert not launches
    lane.busy = False
    assert capture(rig.config, source, '', 'create', body='bridge: create Codex Codex')['ok']
    assert svc._dispatch_extension_inbox() == 'sent'
    assert launches == [str(rig.tmp)]
    items = svc._gpt_return().queue.snapshot()['items']
    assert not json.loads(items[0]['text'].split('\n', 1)[1])['ok']
    assert json.loads(items[1]['text'].split('\n', 1)[1])['selected'] == SESSION
    svc.close()
    restarted = rig.start()
    restarted._multi_agent()
    assert restarted._codex_auto_executor.session_view('Codex', str(rig.tmp))['active'] == SESSION


def test_gpt_capture_without_mode_uses_bound_acp_and_auto(rig, monkeypatch):
    svc = rig.start()
    hub = svc._multi_agent()
    project = 'example'
    session = '9cb1e05d-2273-4946-8e02-ca1d3420db6b'
    hub.register(alias='CursorCLI', repo=str(rig.tmp), executor='cursor_cli',
                 chat_id=SESSION, project_id=project, bound_at_ms=1)
    hub.results.store(project_id=project, chat_id=SESSION, task_id='previous-acp',
                      alias='CursorCLI', status='sent', session_id=session,
                      acp_diagnostics={'selected_model': 'default[]'})
    hub.probe_executor = lambda task: {'available': True}
    received = []
    import threading
    done = threading.Event()

    def deliver(task):
        received.append(task)
        done.set()
        return dict(status='sent', text='Offline ACP result')

    monkeypatch.setattr(svc, '_deliver_cursor_cli_task', deliver)
    source = attach(rig.config)
    automatic_send_auth.arm_on()
    assert capture(rig.config, source, 'CursorCLI')['ok']
    svc._dispatch_extension_inbox()
    assert done.wait(5)
    task, = received
    assert (task.repo, task.cursor_mode, task.acp_session, task.model) == (
        str(rig.tmp), 'agent', session, 'auto',
    )


def test_cursor_cli_model_override_reaches_provider_and_history(rig, monkeypatch):
    from cli_dispatcher.providers.base import TurnResult

    svc = rig.start()
    row = dict(session_id=SESSION, cwd=str(rig.tmp), title='Fixture', selectable=True, available=True)
    monkeypatch.setattr('cli_dispatcher.cursor_cli_sessions.list_cli_sessions', lambda **_: [row])
    monkeypatch.setattr('cli_dispatcher.providers.cursor_cli.find_agent_cmd', lambda: ['fixture'])
    monkeypatch.setattr('cli_dispatcher.model_prefs.cursor_model_catalog', lambda _: ['requested'])
    svc.select_cursor_cli_session(SESSION)
    svc.set_cursor_acp_budget(7201)
    calls = []

    def provider(workspace, *, model, timeout):
        calls.append((workspace, model, timeout))
        return SimpleNamespace(send=lambda *args, **kwargs: TurnResult(
            text='answer', session_id=SESSION, model='reported'))

    monkeypatch.setattr('cli_dispatcher.providers.cursor_cli.CursorCliProvider', provider)
    source = attach(rig.config)
    automatic_send_auth.arm_on()
    assert capture(rig.config, source, 'CursorCLI', 'bad-model', body='mode: ask\nmodel: unknown\nRun')['ok']
    assert settle_dispatch(svc, 'refused') == 'refused'
    assert not calls
    assert capture(rig.config, source, 'CursorCLI', 'good-model', body='mode: ask\nmodel: requested\nRun')['ok']
    assert settle_dispatch(svc, 'sent') == 'sent'
    assert calls == [(rig.tmp, 'requested', 7201)]
    assert svc.list_multi_agent_history('CursorCLI')['items'][0]['model'] == 'reported'


def test_owner_closes_only_the_exact_uncertain_inbox_event_without_retry(rig, monkeypatch):
    svc = rig.start()
    hub = svc._multi_agent()
    hub.register(alias='Codex', repo=str(rig.tmp), executor='codex')
    hub.probe_executor = lambda _: {'available': True}
    process = {'alive': True}
    monkeypatch.setattr('bridge.send_journal.store._pid_alive', lambda pid: process['alive'] and pid == 43210)
    monkeypatch.setattr('cli_dispatcher.codex_catalog.writer_status', lambda home, session: 'free')
    calls = []

    def timeout(task):
        calls.append(task)
        return dict(status='uncertain', text='partial', detail='execution timeout',
                    session_id=SESSION, unconfirmed_pid=43210)

    monkeypatch.setattr(svc, '_deliver_codex_task', timeout)
    source = attach(rig.config)
    automatic_send_auth.arm_on()
    event = capture(rig.config, source, 'Codex', 'interrupted')['event_id']
    assert settle_dispatch(svc, 'uncertain') == 'uncertain'
    assert capture(rig.config, source, 'Codex', 'blocked')['error'] == 'pending_or_uncertain'
    history = svc.list_multi_agent_history()
    assert history['inbox_uncertain'][0]['id'] == event
    assert history['items'][0]['text'] == 'partial'
    with pytest.raises(ValueError, match='изменилась'):
        svc.close_uncertain_inbox_event(event, 'different-event')
    with pytest.raises(ValueError, match='Выход процесса'):
        svc.close_uncertain_inbox_event(event, 'interrupted')
    process['alive'] = False
    svc.close_uncertain_inbox_event(event, 'interrupted')
    with pytest.raises(ValueError, match='уже закрыта'):
        svc.close_uncertain_inbox_event(event, 'interrupted')
    assert svc._dispatch_extension_inbox() == 'idle' and len(calls) == 1
    assert capture(rig.config, source, 'Codex', 'interrupted')['error'] == 'duplicate_response_id'
    history = svc.list_multi_agent_history()
    assert not history['inbox_uncertain']
    assert history['items'][0]['text'] == 'partial'
    assert history['items'][0]['inbox_resolution'] == 'abandoned'
    assert capture(rig.config, source, 'Codex', 'new-command')['ok']
