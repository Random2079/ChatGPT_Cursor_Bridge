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

PIN = '6ad9065a-8d94-83ed-82dd-f713b472d8df'
ORIGIN = 'chrome-extension://' + 'a' * 32 + '/'
SESSION = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'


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


def capture(config, source, alias, response_id='response-one'):
    text = f'<<<CURSOR_TASK>>>\ntarget: {alias}\nOffline fixture\n<<<END_CURSOR_TASK>>>'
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


@pytest.mark.parametrize('alias', ['CursorCLI', 'Codex'])
def test_completed_cli_task_survives_missing_extension_and_both_restarts(rig, alias, monkeypatch):
    svc = rig.start()
    hub = svc._multi_agent()
    executor = 'cursor_cli' if alias == 'CursorCLI' else 'codex'
    hub.register(alias=alias, repo=str(rig.tmp), executor=executor,
                 chat_id=SESSION if executor == 'cursor_cli' else '',
                 bound_at_ms=1 if executor == 'cursor_cli' else 0)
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
    assert svc._dispatch_extension_inbox() == 'sent'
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
