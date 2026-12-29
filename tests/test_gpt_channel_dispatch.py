"""MULTICHAT.04.3 — isolated inbox commands reach the shared dispatcher."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher import automatic_send_auth, gpt_channel_auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub
from tests.test_gpt_channel_receive import (
    PIN_A,
    PIN_B,
    IsolatedRig,
    _candidate,
    _envelope,
    _events,
    _host,
)

TASK_A_ALPHA = '@bridge\ntarget: Alpha\nfrom-a\n@endbridge'
TASK_B_BETA = '@bridge\ntarget: Beta\nfrom-b\n@endbridge'
TASK_B_ALPHA = '@bridge\ntarget: Alpha\nfrom-b-to-alpha\n@endbridge'
TASK_A_ALPHA_2 = '@bridge\ntarget: Alpha\nfrom-a-second\n@endbridge'
TASK_B_GAMMA = '@bridge\ntarget: Gamma\nfrom-b-gamma\n@endbridge'
READ_B = '@bridge\nbridge: list_agents\n@endbridge'


def _settle(svc, *, timeout=6.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = svc._dispatch_extension_inbox()
        hub = svc._multi_agent()
        busy = any(lane.busy or lane.queue for lane in hub._lanes.values())
        if not busy and last in ('idle', 'sent', 'pending', 'refused', 'duplicate', 'uncertain'):
            if last != 'pending':
                return last
        time.sleep(0.02)
    return last


@pytest.fixture
def dispatch_rig(tmp_path, monkeypatch):
    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    gpt_channel_auth.reset_process_state()
    set_journal_path(tmp_path / 'journal.sqlite3')
    channel_root = tmp_path / 'channel'
    channel_root.mkdir()
    env = IsolatedRig(channel_root)
    repo_a = tmp_path / 'repo-a'
    repo_b = tmp_path / 'repo-b'
    repo_shared = tmp_path / 'repo-shared'
    for path in (repo_a, repo_b, repo_shared):
        path.mkdir()
    services = []

    def start():
        svc = DesktopService(
            tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
            is_fixture=False, chrome_session_id=PIN_A, extension_config_dir=env.root)
        services.append(svc)
        hub = svc._multi_agent()
        hub.register(alias='Alpha', repo=str(repo_a), executor='codex')
        hub.register(alias='Beta', repo=str(repo_b), executor='codex')
        hub.register(alias='Gamma', repo=str(repo_shared), executor='codex')
        hub.probe_executor = lambda _agent: {'available': True}
        automatic_send_auth.arm_on()
        env.arm_channels(svc)
        return svc

    try:
        yield dict(env=env, start=start, repo_a=repo_a, repo_b=repo_b, shared=repo_shared)
    finally:
        for svc in reversed(services):
            if not svc.closed:
                svc.close()
        env.close()
        set_journal_path(None)
        automatic_send_auth.reset_process_state()
        gpt_return_auth.reset_process_state()
        gpt_channel_auth.reset_process_state()


def _capture(env, hello, pin, document, tab, channel, response_id, text):
    reply = _host(env.config, _candidate(
        pin, document, tab, hello['lease'], response_id=response_id, text=text,
        binding_id=channel['binding_id'], epoch=channel['binding_epoch']))
    assert reply['ok'] is True, reply
    return reply


def test_two_channels_dispatch_to_shared_scheduler(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    seen = []
    hub = svc._multi_agent()
    hub.deliver = lambda task: seen.append(task) or dict(status='sent', text='ok:' + task.body)
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'dispA', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'dispB', TASK_B_BETA)
    _settle(svc)
    bodies = {task.body for task in seen}
    assert bodies == {'from-a', 'from-b'}
    assert {task.alias for task in seen} == {'Alpha', 'Beta'}
    origins = {task.body: (task.gpt_binding, task.binding_epoch) for task in seen}
    assert origins['from-a'] == (env.channel_a['binding_id'], env.channel_a['binding_epoch'])
    assert origins['from-b'] == (env.channel_b['binding_id'], env.channel_b['binding_epoch'])
    stored = []
    for task in seen:
        item = hub.results.get(task.project_id, task.task_id)
        stored.append(item)
        assert item['gpt_binding'] == task.gpt_binding
        assert item.get('binding_epoch') == task.binding_epoch
    assert {item['text'] for item in stored} == {'ok:from-a', 'ok:from-b'}


def test_any_chat_can_target_any_available_agent(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    seen = []
    svc._multi_agent().deliver = lambda task: seen.append(task) or dict(status='sent', text='ok')
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'crossB', TASK_B_ALPHA)
    _settle(svc)
    assert len(seen) == 1
    assert seen[0].alias == 'Alpha'
    assert seen[0].gpt_binding == env.channel_b['binding_id']
    assert seen[0].body == 'from-b-to-alpha'


def test_different_projects_run_in_parallel(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    started = []
    release = threading.Event()

    def deliver(task):
        started.append(task.alias)
        assert release.wait(4)
        return dict(status='sent', text='parallel')

    svc._multi_agent().deliver = deliver
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'parA', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'parB', TASK_B_BETA)
    worker = threading.Thread(target=lambda: svc._dispatch_extension_inbox())
    worker.start()
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline and set(started) != {'Alpha', 'Beta'}:
        time.sleep(0.02)
    assert set(started) == {'Alpha', 'Beta'}
    release.set()
    worker.join(6)
    _settle(svc)


def test_same_agent_does_not_run_conflicting_tasks(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    order = []
    current = []
    lock = threading.Lock()

    def deliver(task):
        with lock:
            current.append(task.body)
            assert len(current) == 1
        order.append(task.body)
        time.sleep(0.15)
        with lock:
            current.remove(task.body)
        return dict(status='sent', text=task.body)

    svc._multi_agent().deliver = deliver
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'same1', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'same2', TASK_B_ALPHA)
    _settle(svc, timeout=8)
    assert order == ['from-a', 'from-b-to-alpha'] or order == ['from-b-to-alpha', 'from-a']
    assert len(order) == 2


def test_shared_repo_serializes_conflicting_agents(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    hub = svc._multi_agent()
    hub.register(alias='Alpha', repo=str(dispatch_rig['shared']), executor='codex')
    hub.register(alias='Gamma', repo=str(dispatch_rig['shared']), executor='codex')
    active = []
    peak = []

    def deliver(task):
        active.append(task.alias)
        peak.append(len(active))
        time.sleep(0.2)
        active.remove(task.alias)
        return dict(status='sent', text=task.alias)

    hub.deliver = deliver
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'repoA', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'repoB', TASK_B_GAMMA)
    _settle(svc, timeout=8)
    assert peak
    assert max(peak) == 1


def test_uncertain_one_channel_does_not_block_the_other(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    seen = []
    svc._multi_agent().deliver = lambda task: seen.append(task.body) or dict(status='sent', text='ok')
    captured = _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'uncA', TASK_A_ALPHA)
    rows, _ = _events(env.inbox)
    row = next(item for item in rows if item['response_id'] == 'uncA')
    with sqlite3.connect(env.inbox) as db:
        db.execute("UPDATE events SET state='uncertain', result=? WHERE id=?",
                   (json.dumps({'gpt_binding': env.channel_a['binding_id'],
                                'binding_epoch': env.channel_a['binding_epoch']}), row['id']))
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'uncB', TASK_B_BETA)
    _settle(svc)
    assert seen == ['from-b']
    blocked = _host(env.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='uncA2', text=TASK_A_ALPHA_2,
        binding_id=env.channel_a['binding_id'], epoch=env.channel_a['binding_epoch']))
    assert blocked['ok'] is False
    assert captured['event_id'] == row['id']


def test_duplicate_response_is_not_executed_twice(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, _hello_b = env.connect()
    svc = dispatch_rig['start']()
    seen = []
    svc._multi_agent().deliver = lambda task: seen.append(task.source_id) or dict(status='sent', text='ok')
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'dupA', TASK_A_ALPHA)
    _settle(svc)
    again = _host(env.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='dupA', text=TASK_A_ALPHA,
        binding_id=env.channel_a['binding_id'], epoch=env.channel_a['binding_epoch']))
    assert again['ok'] is False and again.get('error') == 'duplicate_response_id'
    _settle(svc)
    assert seen == ['dupA']


def test_control_command_keeps_source_channel(dispatch_rig):
    env = dispatch_rig['env']
    _hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    svc._multi_agent().deliver = lambda task: pytest.fail('control must not execute')
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'ctrlB', READ_B)
    assert svc._dispatch_extension_inbox() == 'sent'
    items = svc._gpt_return().queue.snapshot()['items']
    assert items
    assert {item['gpt_binding'] for item in items} == {env.channel_b['binding_id']}
    rows, _ = _events(env.inbox)
    env_b = _envelope(next(row for row in rows if row['response_id'] == 'ctrlB'))
    assert env_b['binding_id'] == env.channel_b['binding_id']
    assert env_b['chat_id'] == PIN_B


def test_queue_restore_keeps_origin(dispatch_rig):
    env = dispatch_rig['env']
    hello_a, hello_b = env.connect()
    svc = dispatch_rig['start']()
    hold = threading.Event()
    started = threading.Event()

    def deliver(task):
        started.set()
        assert hold.wait(4)
        return dict(status='sent', text=task.body)

    hub = svc._multi_agent()
    hub.deliver = deliver
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'holdA', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'queueB', TASK_B_ALPHA)
    worker = threading.Thread(target=lambda: svc._dispatch_extension_inbox())
    worker.start()
    assert started.wait(4)
    queue_path = Path(svc.data_dir) / 'multi_agent' / 'lanes_queue.json'
    deadline = time.monotonic() + 4
    queued = []
    while time.monotonic() < deadline:
        if queue_path.is_file():
            payload = json.loads(queue_path.read_text(encoding='utf-8'))
            queued = [task for lane in payload.get('lanes', {}).values() for task in lane.get('queue', [])]
            if queued:
                break
        time.sleep(0.02)
    assert queued, 'second task must wait on the shared agent'
    assert queued[0]['gpt_binding'] == env.channel_b['binding_id']
    assert queued[0]['binding_epoch'] == env.channel_b['binding_epoch']
    restored = MultiAgentHub(svc.data_dir / 'multi_agent')
    waiting = [task for lane in restored._lanes.values() for task in lane.queue]
    assert waiting and waiting[0].gpt_binding == env.channel_b['binding_id']
    hold.set()
    worker.join(6)


def test_single_channel_mode_still_dispatches_only_config_pin(tmp_path, monkeypatch):
    from tests.test_gpt_return_extension_integration import PIN, attach, capture

    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    set_journal_path(tmp_path / 'journal.sqlite3')
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'inbox.sqlite3'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32, binding_id='original',
                                      inbox=str(inbox))), encoding='utf-8')
    svc = DesktopService(tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
                         is_fixture=False, chrome_session_id=PIN)
    monkeypatch.setattr(svc, '_extension_config', lambda: config)
    try:
        hub = svc._multi_agent()
        hub.register(alias='Alpha', repo=str(tmp_path), executor='codex')
        hub.probe_executor = lambda _agent: {'available': True}
        seen = []
        hub.deliver = lambda task: seen.append(task.body) or dict(status='sent', text='ok')
        source = attach(config)
        automatic_send_auth.arm_on()
        assert capture(config, source, 'Alpha', 'singleA', body='solo')['ok']
        _settle(svc)
        assert seen == ['solo']
        rows, source = None, None
        with sqlite3.connect(inbox) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('SELECT pin, state, result FROM events').fetchall()
            source = db.execute('SELECT pin FROM source WHERE id=1').fetchone()
        assert source['pin'] == PIN
        assert rows and rows[0]['pin'] == PIN
        meta = json.loads(rows[0]['result'] or '{}')
        assert meta.get('gpt_binding') == 'original'
    finally:
        svc.close()
        set_journal_path(None)
        automatic_send_auth.reset_process_state()
        gpt_return_auth.reset_process_state()
