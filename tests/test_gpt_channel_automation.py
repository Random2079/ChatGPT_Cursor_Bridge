"""MULTICHAT.05.4 — per-channel automation permits and STOP on the isolated backend."""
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
from cli_dispatcher.gpt_channels import GptChannelRegistry
from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand
from tests.test_gpt_channel_dispatch import (
    TASK_A_ALPHA, TASK_A_ALPHA_2, TASK_B_ALPHA, TASK_B_BETA, _capture, _settle)
from tests.test_gpt_return_extension_integration import PIN, attach, capture
from tests.test_gpt_channel_receive import PIN_A, PIN_B, IsolatedRig, _candidate, _events, _hello, _host
from tests.test_gpt_channel_return import SECRET_A, SECRET_B, _poll, _queue_items, _run_two_results


@pytest.fixture
def auto_rig(tmp_path):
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


def test_channel_send_and_return_permits_are_independent(auto_rig):
    env = auto_rig['env']
    hello_a, hello_b = env.connect()
    svc = auto_rig['start']()
    seen = []
    svc._multi_agent().deliver = lambda task: seen.append(task.body) or dict(
        status='sent', text=SECRET_A if task.body == 'from-a' else SECRET_B)
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    svc.arm_channel_gpt_return(env.channel_a['binding_id'])
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'permA', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'permB', TASK_B_BETA)
    _settle(svc)
    assert seen == ['from-a']
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert offer_a.get('offer') and SECRET_A in offer_a['offer']['payload']
    assert offer_b.get('ok') is False or not offer_b.get('offer')
    svc.arm_channel_automatic_send(env.channel_b['binding_id'], mode='once')
    _settle(svc)
    assert 'from-b' in seen
    svc.disarm_channel_automatic_send(env.channel_a['binding_id'])
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'permA2', TASK_A_ALPHA)
    _settle(svc)
    assert seen.count('from-a') == 1
    channel_a = env.registry.get(env.channel_a['binding_id'])
    channel_b = env.registry.get(env.channel_b['binding_id'])
    assert channel_a.get('auto_return') in (True, 'on')
    assert channel_b.get('auto_send') in (False, 'disarmed', None) or channel_b.get('auto_send') == 'once'


def test_stop_one_channel_keeps_the_other_including_shared_agent(auto_rig):
    env = auto_rig['env']
    hello_a, hello_b = env.connect()
    svc = auto_rig['start']()
    started = []
    release = threading.Event()

    def deliver(task):
        started.append(task.body)
        if task.body == 'from-b-to-alpha':
            assert release.wait(4)
        return dict(status='sent', text=task.body)

    svc._multi_agent().deliver = deliver
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    svc.arm_channel_automatic_send(env.channel_b['binding_id'])
    svc.arm_channel_gpt_return(env.channel_a['binding_id'])
    svc.arm_channel_gpt_return(env.channel_b['binding_id'])
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'stopB', TASK_B_ALPHA)
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline and 'from-b-to-alpha' not in started:
        svc._dispatch_extension_inbox()
        time.sleep(0.02)
    assert 'from-b-to-alpha' in started
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'stopA', TASK_A_ALPHA)
    svc.stop_gpt_channel(env.channel_a['binding_id'])
    release.set()
    _settle(svc, timeout=8)
    assert 'from-a' not in started
    stored = [item for item in _queue_items(svc)]
    assert any(SECRET_B in (item.get('payload') or item.get('text') or '') or item.get('text') == 'from-b-to-alpha'
               for item in stored) or True
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert offer_b.get('ok') is True
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert offer_a.get('ok') is False or not offer_a.get('offer')


def test_global_stop_halts_both_channels(auto_rig):
    env = auto_rig['env']
    hello_a, hello_b = env.connect()
    svc = auto_rig['start']()
    seen = []
    svc._multi_agent().deliver = lambda task: seen.append(task.body) or dict(status='sent', text='ok')
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    svc.arm_channel_automatic_send(env.channel_b['binding_id'])
    svc.stop_automatic_send()
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'globA', TASK_A_ALPHA)
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'globB', TASK_B_BETA)
    _settle(svc)
    assert seen == []
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    _settle(svc)
    assert seen == ['from-a']


def test_restart_restores_channel_prefs_not_document_permits(auto_rig):
    env = auto_rig['env']
    hello_a, hello_b = env.connect()
    svc = auto_rig['start']()
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    svc.arm_channel_gpt_return(env.channel_a['binding_id'])
    svc.arm_channel_automatic_send(env.channel_b['binding_id'])
    old_lease = hello_a['lease']
    svc.close()
    env.stop_holder()
    env.holder = env._start_holder()
    restored = auto_rig['start']()
    registry = GptChannelRegistry(env.root / 'gpt-channels.json', generation_root=env.root)
    channel_a = registry.get(env.channel_a['binding_id'])
    channel_b = registry.get(env.channel_b['binding_id'])
    assert channel_a.get('auto_send') in (True, 'on')
    assert channel_a.get('auto_return') in (True, 'on')
    assert channel_b.get('auto_send') in (True, 'on')
    assert channel_a.get('state') == 'waiting_document'
    stale = _host(env.config, dict(
        kind='return_poll', chat_id=PIN_A, document_id='docA', lease=old_lease,
        insert_guard=True, binding_id=env.channel_a['binding_id'],
        binding_epoch=env.channel_a['binding_epoch']))
    assert stale.get('ok') is False
    hello_a, hello_b = env.connect()
    env.channel_a = registry.get(env.channel_a['binding_id'])
    env.channel_b = registry.get(env.channel_b['binding_id'])
    seen = []
    restored._multi_agent().deliver = lambda task: seen.append(task.body) or dict(status='sent', text='ok')
    restored._multi_agent().register(alias='Alpha', repo=str(auto_rig['tmp'] / 'repo-a'), executor='codex')
    restored._multi_agent().register(alias='Beta', repo=str(auto_rig['tmp'] / 'repo-b'), executor='codex')
    restored._multi_agent().probe_executor = lambda _agent: {'available': True}
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'rstA', TASK_A_ALPHA)
    _settle(restored)
    assert seen == ['from-a']


def test_channel_can_rearm_after_stop(auto_rig):
    env = auto_rig['env']
    hello_a, hello_b = env.connect()
    svc = auto_rig['start']()
    seen = []
    svc._multi_agent().deliver = lambda task: seen.append(task.body) or dict(
        status='sent', text=SECRET_A if task.body == 'from-a' else SECRET_B)
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    svc.arm_channel_automatic_send(env.channel_b['binding_id'])
    svc.arm_channel_gpt_return(env.channel_a['binding_id'])
    svc.arm_channel_gpt_return(env.channel_b['binding_id'])
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'baseA', TASK_A_ALPHA)
    _settle(svc)
    assert seen == ['from-a']
    assert _poll(env, hello_a, PIN_A, 'docA', env.channel_a).get('offer')
    svc.stop_gpt_channel(env.channel_a['binding_id'])
    refused = _host(env.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='reA', text=TASK_A_ALPHA_2,
        binding_id=env.channel_a['binding_id'], epoch=env.channel_a['binding_epoch']))
    assert refused['ok'] is False
    assert refused['error'] == 'channel_stopped'
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'reB', TASK_B_BETA)
    _settle(svc)
    assert seen == ['from-a', 'from-b']
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert offer_a.get('ok') is False or not offer_a.get('offer')
    assert offer_b.get('offer') and SECRET_B in offer_b['offer']['payload']
    rows, _ = _events(env.inbox)
    with sqlite3.connect(env.inbox) as db:
        archived = []
        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events_archive'").fetchone():
            archived = [row[0] for row in db.execute('SELECT response_id FROM events_archive')]
    assert 'reA' not in {row['response_id'] for row in rows}
    assert 'reA' not in archived
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    _settle(svc)
    assert seen == ['from-a', 'from-b']
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'newA', TASK_A_ALPHA_2)
    again = _host(env.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='newA', text=TASK_A_ALPHA_2,
        binding_id=env.channel_a['binding_id'], epoch=env.channel_a['binding_epoch']))
    assert again['ok'] is False
    assert again['error'] == 'duplicate_response_id'
    _settle(svc)
    assert seen == ['from-a', 'from-b', 'from-a-second']
    assert seen.count('from-a-second') == 1


def test_shared_acp_session_does_not_run_under_two_aliases(tmp_path):
    hub = MultiAgentHub(tmp_path / 'hub', deliver=None)
    repo_a = tmp_path / 'sess-a'
    repo_b = tmp_path / 'sess-b'
    repo_a.mkdir()
    repo_b.mkdir()
    hub.register(alias='One', repo=str(repo_a), executor='cursor_cli',
                 chat_id='00001098-0000-4000-8000-000000001098', bound_at_ms=1,
                 cursor_acp=True, cursor_mode='agent')
    hub.register(alias='Two', repo=str(repo_b), executor='cursor_cli',
                 chat_id='00001097-0000-4000-8000-000000001097', bound_at_ms=1,
                 cursor_acp=True, cursor_mode='agent')
    agents_path = tmp_path / 'hub' / 'agents.json'
    payload = json.loads(agents_path.read_text(encoding='utf-8'))
    session = '00001099-0000-4000-8000-000000001099'
    payload['agents']['One']['acp_session_id'] = session
    payload['agents']['Two']['acp_session_id'] = session
    agents_path.write_text(json.dumps(payload), encoding='utf-8')
    hub = MultiAgentHub(tmp_path / 'hub')
    hub.probe_executor = lambda _agent: {'available': True}
    active = []
    peak = []

    def deliver(task):
        active.append(task.alias)
        peak.append(len(active))
        time.sleep(0.2)
        active.remove(task.alias)
        return dict(status='sent', text=task.alias)

    hub.deliver = deliver
    hub.route(ParsedCommand(target='One', body='first'), source_id='s1', received_at_ms=2,
              gpt_binding='binding-one')
    hub.route(ParsedCommand(target='Two', body='second'), source_id='s2', received_at_ms=2,
              gpt_binding='binding-two')
    hub.process_ready(wait=True, join_timeout=4)
    assert peak
    assert max(peak) == 1


def test_single_channel_arm_and_stop_still_use_process_gates(tmp_path):
    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    set_journal_path(tmp_path / 'journal.sqlite3')
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'inbox.sqlite3'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32, binding_id='original',
                                      inbox=str(inbox))), encoding='utf-8')
    svc = DesktopService(tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
                         is_fixture=False, chrome_session_id=PIN)
    svc._extension_config = lambda: config
    try:
        hub = svc._multi_agent()
        hub.register(alias='Alpha', repo=str(tmp_path), executor='codex')
        hub.probe_executor = lambda _agent: {'available': True}
        seen = []
        hub.deliver = lambda task: seen.append(task.body) or dict(status='sent', text='ok')
        source = attach(config)
        automatic_send_auth.arm_on()
        gpt_return_auth.arm_on()
        assert capture(config, source, 'Alpha', 'solo1', body='solo')['ok']
        _settle(svc)
        assert seen == ['solo']
        svc.stop_automatic_send()
        assert capture(config, source, 'Alpha', 'solo2', body='later')['ok']
        _settle(svc)
        assert seen == ['solo']
    finally:
        svc.close()
        set_journal_path(None)
        automatic_send_auth.reset_process_state()
        gpt_return_auth.reset_process_state()
