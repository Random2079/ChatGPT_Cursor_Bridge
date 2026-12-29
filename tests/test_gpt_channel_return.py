"""MULTICHAT.05.1 — addressed auto-return queue for two isolated channels."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher import automatic_send_auth, gpt_channel_auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_return import GptReturnQueue
from tests.test_gpt_channel_dispatch import READ_B, TASK_A_ALPHA, TASK_B_BETA, _capture, _settle
from tests.test_gpt_channel_receive import PIN_A, PIN_B, IsolatedRig, _hello, _host

SECRET_A = 'secret-result-alpha-only'
SECRET_B = 'secret-result-beta-only'


@pytest.fixture
def return_rig(tmp_path):
    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    gpt_channel_auth.reset_process_state()
    set_journal_path(tmp_path / 'journal.sqlite3')
    channel_root = tmp_path / 'channel'
    channel_root.mkdir()
    env = IsolatedRig(channel_root)
    repo_a = tmp_path / 'repo-a'
    repo_b = tmp_path / 'repo-b'
    repo_a.mkdir()
    repo_b.mkdir()
    services = []

    def start():
        svc = DesktopService(
            tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
            is_fixture=False, chrome_session_id=PIN_A, extension_config_dir=env.root)
        services.append(svc)
        hub = svc._multi_agent()
        hub.register(alias='Alpha', repo=str(repo_a), executor='codex')
        hub.register(alias='Beta', repo=str(repo_b), executor='codex')
        hub.probe_executor = lambda _agent: {'available': True}
        automatic_send_auth.arm_on()
        gpt_return_auth.arm_on()
        env.arm_channels(svc)
        svc._gpt_return().poll()
        return svc

    try:
        yield dict(env=env, start=start, tmp=tmp_path)
    finally:
        for svc in reversed(services):
            if not svc.closed:
                svc.close()
        env.close()
        set_journal_path(None)
        automatic_send_auth.reset_process_state()
        gpt_return_auth.reset_process_state()
        gpt_channel_auth.reset_process_state()


def _poll(env, hello, pin, document, channel, *, epoch=None, binding_id=None, lease=None):
    return _host(env.config, dict(
        kind='return_poll', chat_id=pin, document_id=document,
        lease=lease or hello['lease'], insert_guard=True,
        binding_id=binding_id or channel['binding_id'],
        binding_epoch=epoch if epoch is not None else channel['binding_epoch'],
    ))


def _queue_items(svc):
    return list(svc._gpt_return().queue.snapshot()['items'])


def _pending(svc, binding):
    return [item for item in _queue_items(svc)
            if item.get('gpt_binding') == binding and item.get('status') in (
                'pending', 'held_draft', 'held_streaming', 'held_pin', 'held_busy')]


def _offer_blob(reply):
    return json.dumps(reply, ensure_ascii=False)


def _run_two_results(env, svc, hello_a, hello_b, *, delay_a=0.0, delay_b=0.0):
    def deliver(task):
        if task.body == 'from-a' and delay_a:
            time.sleep(delay_a)
        if task.body == 'from-b' and delay_b:
            time.sleep(delay_b)
        text = SECRET_A if task.body == 'from-a' else SECRET_B
        return dict(status='sent', text=text)

    svc._multi_agent().deliver = deliver
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'retA', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'retB', TASK_B_BETA)
    _settle(svc, timeout=8)
    deadline = time.monotonic() + 4
    items = _queue_items(svc)
    while time.monotonic() < deadline and {SECRET_A, SECRET_B} - {item.get('text') for item in items}:
        _settle(svc, timeout=1)
        items = _queue_items(svc)
        time.sleep(0.02)
    assert {item['gpt_binding'] for item in items} == {
        env.channel_a['binding_id'], env.channel_b['binding_id']}
    origins = {item['text']: (item['gpt_binding'], item.get('binding_epoch')) for item in items}
    assert origins[SECRET_A] == (env.channel_a['binding_id'], env.channel_a['binding_epoch'])
    assert origins[SECRET_B] == (env.channel_b['binding_id'], env.channel_b['binding_epoch'])
    return items


def test_results_keep_immutable_origin_from_the_task(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)


def test_reverse_completion_and_independent_poll_hide_foreign_result(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    items = _run_two_results(env, svc, hello_a, hello_b, delay_a=0.25)
    assert items[0]['text'] == SECRET_B and items[1]['text'] == SECRET_A
    before_b = dict(_pending(svc, env.channel_b['binding_id'])[0])
    poll_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert poll_a.get('ok') is True, poll_a
    offer_a = poll_a.get('offer') or {}
    assert SECRET_A in (offer_a.get('payload') or '')
    blob_a = _offer_blob(poll_a)
    assert SECRET_B not in blob_a
    assert before_b['item_id'] not in blob_a
    assert before_b['payload'] not in blob_a
    assert env.channel_b['binding_id'] not in blob_a
    after_b = _pending(svc, env.channel_b['binding_id'])
    assert len(after_b) == 1
    assert after_b[0]['item_id'] == before_b['item_id']
    assert after_b[0]['status'] == before_b['status']
    assert after_b[0]['text'] == SECRET_B
    poll_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert poll_b.get('ok') is True, poll_b
    offer_b = poll_b.get('offer') or {}
    assert SECRET_B in (offer_b.get('payload') or '')
    blob_b = _offer_blob(poll_b)
    assert SECRET_A not in blob_b
    assert env.channel_a['binding_id'] not in blob_b


def test_foreign_poll_cannot_claim_the_other_channel(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    stolen = _poll(env, hello_a, PIN_A, 'docA', env.channel_b)
    assert stolen.get('ok') is False
    blob = _offer_blob(stolen)
    assert SECRET_A not in blob and SECRET_B not in blob
    assert env.channel_b['binding_id'] not in blob
    mixed = _poll(env, hello_a, PIN_B, 'docA', env.channel_a)
    assert mixed.get('ok') is False
    assert SECRET_B not in _offer_blob(mixed)
    assert _pending(svc, env.channel_a['binding_id'])
    assert _pending(svc, env.channel_b['binding_id'])


def test_control_result_returns_only_to_the_source_channel(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    svc._multi_agent().deliver = lambda task: pytest.fail('control must not execute')
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'ctrlRetB', READ_B)
    assert svc._dispatch_extension_inbox() == 'sent'
    items = _queue_items(svc)
    assert items and {item['gpt_binding'] for item in items} == {env.channel_b['binding_id']}
    control_text = items[0]['text']
    poll_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert poll_a.get('ok') is True, poll_a
    assert not poll_a.get('offer')
    assert control_text not in _offer_blob(poll_a)
    assert items[0]['item_id'] not in _offer_blob(poll_a)
    poll_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert poll_b.get('ok') is True, poll_b
    assert control_text in ((poll_b.get('offer') or {}).get('payload') or '')


def test_archive_stale_returns_does_not_touch_the_other_channel(tmp_path):
    queue = GptReturnQueue(tmp_path / 'return')
    first = queue.record_completed_answer(
        project_id='p', chat_id='exec-a', task_id='t-a', alias='Alpha',
        gpt_binding='a' * 32, text=SECRET_A, binding_epoch=1)
    second = queue.record_completed_answer(
        project_id='p', chat_id='exec-b', task_id='t-b', alias='Beta',
        gpt_binding='b' * 32, text=SECRET_B, binding_epoch=1)
    queue.archive_stale_returns(dict(
        epoch=1, binding_id='a' * 32, strict=True, isolated=True))
    items = {item['item_id']: item for item in queue.snapshot()['items']}
    assert items[first['item_id']]['status'] == 'pending'
    assert items[second['item_id']]['status'] == 'pending'
    assert items[second['item_id']]['text'] == SECRET_B


def test_closed_tab_expired_lease_and_missing_document_keep_pending(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    env.registry.detach_document(env.channel_a['binding_id'])
    closed = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert closed.get('ok') is False
    assert SECRET_A not in _offer_blob(closed)
    pending_a = _pending(svc, env.channel_a['binding_id'])
    assert pending_a and pending_a[0]['text'] == SECRET_A
    poll_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert poll_b.get('ok') is True and SECRET_B in ((poll_b.get('offer') or {}).get('payload') or '')
    hello_a = _host(env.config, _hello(PIN_A, 'docA2', 11))
    assert hello_a['ok'] is True
    env.channel_a = env.registry.get(env.channel_a['binding_id'])
    store = env.root / 'gpt-channels.json'
    payload = json.loads(store.read_text(encoding='utf-8'))
    for row in payload['channels']:
        if row['binding_id'] == env.channel_a['binding_id']:
            row['document']['expires_at'] = time.time() - 5
    store.write_text(json.dumps(payload), encoding='utf-8')
    expired = _poll(env, hello_a, PIN_A, 'docA2', env.channel_a)
    assert expired.get('ok') is False
    pending_a = _pending(svc, env.channel_a['binding_id'])
    assert pending_a and pending_a[0]['status'] == 'pending'
    hello_a = _host(env.config, _hello(PIN_A, 'docA3', 11))
    assert hello_a['ok'] is True
    env.channel_a = env.registry.get(env.channel_a['binding_id'])
    restored = _poll(env, hello_a, PIN_A, 'docA3', env.channel_a)
    assert restored.get('ok') is True, restored
    assert SECRET_A in ((restored.get('offer') or {}).get('payload') or '')


def test_epoch_change_archives_only_that_channel(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    old_epoch = env.channel_a['binding_epoch']
    env.registry.bump_epoch(env.channel_a['binding_id'])
    env.channel_a = env.registry.get(env.channel_a['binding_id'])
    stale = _poll(env, hello_a, PIN_A, 'docA', env.channel_a, epoch=old_epoch)
    assert stale.get('ok') is False
    assert SECRET_A not in _offer_blob(stale)
    poll_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert poll_b.get('ok') is True
    assert SECRET_B in ((poll_b.get('offer') or {}).get('payload') or '')
    fresh = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert fresh.get('ok') is True, fresh
    assert not fresh.get('offer')
    assert SECRET_A not in _offer_blob(fresh)
    archived = [item for item in _queue_items(svc) if item.get('gpt_binding') == env.channel_a['binding_id']]
    assert archived and archived[0]['status'] == 'archived'
    b_items = [item for item in _queue_items(svc) if item.get('gpt_binding') == env.channel_b['binding_id']]
    assert b_items and b_items[0]['status'] in ('pending', 'held_draft', 'held_streaming', 'held_pin', 'held_busy')
    assert b_items[0]['text'] == SECRET_B


def test_restart_restores_by_original_binding(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    svc.close()
    restored = return_rig['start']()
    restored._recover_saved_returns()
    items = _queue_items(restored)
    assert {item['text']: item['gpt_binding'] for item in items}[SECRET_A] == env.channel_a['binding_id']
    assert {item['text']: item['gpt_binding'] for item in items}[SECRET_B] == env.channel_b['binding_id']
    poll_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert poll_b.get('ok') is True, poll_b
    assert SECRET_B in ((poll_b.get('offer') or {}).get('payload') or '')
    assert SECRET_A not in _offer_blob(poll_b)
    poll_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert poll_a.get('ok') is True, poll_a
    assert SECRET_A in ((poll_a.get('offer') or {}).get('payload') or '')


def test_unknown_origin_and_revoked_binding_are_not_auto_delivered(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    unknown = svc._gpt_return().queue.record_completed_answer(
        project_id='p', chat_id='exec-x', task_id='unknown-origin', alias='Alpha',
        gpt_binding='', text='secret-unknown-origin')
    assert unknown
    env.registry.disconnect(env.channel_a['binding_id'])
    poll_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert poll_a.get('ok') is False
    assert SECRET_A not in _offer_blob(poll_a)
    pending_a = [item for item in _queue_items(svc) if item.get('task_id') != 'unknown-origin'
                 and item.get('gpt_binding') == env.channel_a['binding_id']]
    assert pending_a and pending_a[0]['status'] == 'pending'
    poll_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert poll_b.get('ok') is True
    assert SECRET_B in ((poll_b.get('offer') or {}).get('payload') or '')
    assert 'secret-unknown-origin' not in _offer_blob(poll_b)
    assert unknown['item_id'] not in _offer_blob(poll_b)


def test_single_channel_return_still_uses_config_binding(tmp_path):
    from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint
    from experiments.chrome_handoff.native_store import NativeStore
    from tests.test_gpt_return_protocol import PIN, native

    gpt_return_auth.reset_process_state()
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'inbox.sqlite3'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32, binding_id='original',
                                      inbox=str(inbox))), encoding='utf-8')
    NativeStore(inbox, PIN)
    hello = dict(kind='hello', chat_id=PIN, document_id='doc-one')
    source = dict(chat_id=PIN, document_id=hello['document_id'], lease=native(config, hello)['lease'])
    queue = GptReturnQueue(tmp_path / 'return')
    queue.expect(project_id='test', chat_id='executor', task_id='task-1', gpt_binding='original')
    item = queue.match_answer('executor', 'offline answer')
    protocol = GptReturnProtocol(queue, config)
    gpt_return_auth.arm_on()
    try:
        with extension_return_endpoint(protocol):
            offer = native(config, dict(source, kind='return_poll', insert_guard=True))
        assert offer.get('ok') is True
        assert 'offline answer' in ((offer.get('offer') or {}).get('payload') or '')
        assert offer['offer']['item_id'] == item['item_id']
    finally:
        gpt_return_auth.reset_process_state()
