"""MULTICHAT.06.2-C — mini-pult automation and STOP for the selected isolated chat."""
from __future__ import annotations

import sqlite3

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher import automatic_send_auth, gpt_channel_auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopApi, DesktopService
from cli_dispatcher.gpt_channels import GptChannelRegistry
from tests.test_gpt_channel_dispatch import TASK_A_ALPHA, TASK_A_ALPHA_2, TASK_B_BETA, _capture, _settle
from tests.test_gpt_channel_hello import _hello
from tests.test_gpt_channel_receive import PIN_A, PIN_B, IsolatedRig, _candidate, _events, _host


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


@pytest.fixture
def isolated_svc(tmp_path):
    (tmp_path / 'channel').mkdir()
    env = IsolatedRig(tmp_path / 'channel')
    svc = DesktopService(
        tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
        is_fixture=False, chrome_session_id=PIN_A, extension_config_dir=env.root)
    try:
        yield dict(env=env, svc=svc)
    finally:
        if not svc.closed:
            svc.close()
        env.close()


@pytest.fixture
def single_svc(tmp_path):
    (tmp_path / 'channel').mkdir()
    env = IsolatedRig(tmp_path / 'channel', isolated=False)
    svc = DesktopService(
        tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
        is_fixture=False, chrome_session_id=PIN_A, extension_config_dir=env.root)
    try:
        yield dict(env=env, svc=svc)
    finally:
        if not svc.closed:
            svc.close()
        env.close()


def _rows(view):
    return {row['pin']: row for row in (view.get('channels') or view.get('gpt_channels', {}).get('channels') or [])}


def _connect(isolated_svc):
    env, svc = isolated_svc['env'], isolated_svc['svc']
    hello_a = _host(env.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(env.config, _hello(PIN_B, 'docB', 22))
    assert hello_a['ok'] is True and hello_b['ok'] is True
    return env, svc, hello_a, hello_b


def test_selected_channel_send_and_return_do_not_change_peer(isolated_svc):
    env, svc, _, _ = _connect(isolated_svc)
    bind_a = env.channel_a['binding_id']
    bind_b = env.channel_b['binding_id']
    svc.select_gpt_channel_view(bind_a)
    svc.arm_channel_automatic_send(bind_a)
    svc.arm_channel_gpt_return(bind_a)
    svc.disarm_channel_gpt_return(bind_a)
    view = svc.gpt_channels_view()
    rows = _rows(view)
    assert view['selected_binding_id'] == bind_a
    assert rows[PIN_A]['auto_send'] == 'on'
    assert rows[PIN_A]['auto_return'] == 'disarmed'
    assert rows[PIN_B]['auto_send'] == 'disarmed'
    assert rows[PIN_B]['auto_return'] == 'disarmed'
    svc.select_gpt_channel_view(bind_b)
    svc.disarm_channel_automatic_send(bind_a)
    after = _rows(svc.gpt_channels_view())
    assert after[PIN_A]['auto_send'] == 'disarmed'
    assert after[PIN_B]['auto_send'] == 'disarmed'
    assert after[PIN_B]['auto_return'] == 'disarmed'


def test_channel_stop_and_resume_leave_peer_and_skip_old_command(auto_rig):
    env = auto_rig['env']
    hello_a, hello_b = env.connect()
    svc = auto_rig['start']()
    seen = []
    svc._multi_agent().deliver = lambda task: seen.append(task.body) or dict(
        status='sent', text='ok')
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    svc.arm_channel_automatic_send(env.channel_b['binding_id'])
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'baseA', TASK_A_ALPHA)
    _settle(svc)
    assert seen == ['from-a']
    svc.stop_gpt_channel(env.channel_a['binding_id'])
    stopped = _rows(svc.gpt_channels_view())
    assert stopped[PIN_A]['channel_stopped'] is True
    assert stopped[PIN_B]['channel_stopped'] is False
    assert stopped[PIN_B]['auto_send'] == 'on'
    refused = _host(env.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='stopA', text=TASK_A_ALPHA_2,
        binding_id=env.channel_a['binding_id'], epoch=env.channel_a['binding_epoch']))
    assert refused['ok'] is False
    assert refused['error'] == 'channel_stopped'
    _capture(env, hello_b, PIN_B, 'docB', 22, env.channel_b, 'runB', TASK_B_BETA)
    _settle(svc)
    assert seen == ['from-a', 'from-b']
    svc.resume_gpt_channel(env.channel_a['binding_id'])
    resumed = _rows(svc.gpt_channels_view())
    assert resumed[PIN_A]['channel_stopped'] is False
    assert resumed[PIN_A]['auto_send'] == 'disarmed'
    assert resumed[PIN_A]['auto_return'] == 'disarmed'
    _settle(svc)
    assert seen == ['from-a', 'from-b']
    rows, _ = _events(env.inbox)
    with sqlite3.connect(env.inbox) as db:
        archived = []
        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events_archive'").fetchone():
            archived = [row[0] for row in db.execute('SELECT response_id FROM events_archive')]
    assert 'stopA' not in {row['response_id'] for row in rows}
    assert 'stopA' not in archived
    svc.arm_channel_automatic_send(env.channel_a['binding_id'])
    _capture(env, hello_a, PIN_A, 'docA', 11, env.channel_a, 'newA', TASK_A_ALPHA_2)
    _settle(svc)
    assert seen == ['from-a', 'from-b', 'from-a-second']


def test_desktop_api_exposes_selected_channel_automation(isolated_svc):
    env, svc, _, _ = _connect(isolated_svc)
    api = DesktopApi(svc)
    bind_a = env.channel_a['binding_id']
    armed = api.arm_channel_automatic_send(bind_a)
    assert armed['ok'] is True
    disarmed = api.disarm_channel_gpt_return(bind_a)
    assert disarmed['ok'] is True
    stopped = api.stop_gpt_channel(bind_a)
    assert stopped['ok'] is True
    resumed = api.resume_gpt_channel(bind_a)
    assert resumed['ok'] is True
    view = api.gpt_channels_view()
    assert view['ok'] is True
    rows = _rows(view['data'])
    assert rows[PIN_A]['channel_stopped'] is False
    assert rows[PIN_B]['auto_send'] == 'disarmed'


def test_single_channel_rejects_channel_automation_methods(single_svc):
    env, svc = single_svc['env'], single_svc['svc']
    binding = env.channel_a['binding_id']
    for method, args in (
        ('disarm_channel_gpt_return', (binding,)),
        ('resume_gpt_channel', (binding,)),
        ('stop_gpt_channel', (binding,)),
        ('arm_channel_automatic_send', (binding,)),
    ):
        with pytest.raises(ValueError, match='channel_automation_requires_isolated_registry'):
            getattr(svc, method)(*args)
    assert svc.gpt_channels_view()['isolated'] is False
    registry = GptChannelRegistry(env.root / 'gpt-channels.json', generation_root=env.root)
    assert registry.get(binding).get('channel_stopped') in (False, None)
