"""MULTICHAT.06.2-D — rename and disconnect isolated chats from the mini pult."""
from __future__ import annotations

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher import automatic_send_auth, gpt_channel_auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopApi, DesktopService
from cli_dispatcher.gpt_channels import GptChannelRegistry
from tests.test_gpt_channel_hello import _hello
from tests.test_gpt_channel_receive import PIN_A, PIN_B, IsolatedRig, _host
from tests.test_gpt_channel_return import SECRET_A, SECRET_B, _poll, _queue_items, _run_two_results


@pytest.fixture
def isolated_svc(tmp_path):
    (tmp_path / 'channel').mkdir()
    env = IsolatedRig(tmp_path / 'channel')
    svc = DesktopService(
        tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
        is_fixture=False, chrome_session_id=PIN_A, extension_config_dir=env.root)
    try:
        yield dict(env=env, svc=svc, tmp=tmp_path)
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


@pytest.fixture
def return_svc(tmp_path):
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
    svc = DesktopService(
        tmp_path / 'state', [], lambda *_: pytest.fail('Real provider'), '',
        is_fixture=False, chrome_session_id=PIN_A, extension_config_dir=env.root)
    hub = svc._multi_agent()
    hub.register(alias='Alpha', repo=str(repo_a), executor='codex')
    hub.register(alias='Beta', repo=str(repo_b), executor='codex')
    hub.probe_executor = lambda _agent: {'available': True}
    automatic_send_auth.arm_on()
    gpt_return_auth.arm_on()
    env.arm_channels(svc)
    svc._gpt_return().poll()
    try:
        yield dict(env=env, svc=svc)
    finally:
        if not svc.closed:
            svc.close()
        env.close()
        set_journal_path(None)
        automatic_send_auth.reset_process_state()
        gpt_return_auth.reset_process_state()
        gpt_channel_auth.reset_process_state()


def _connect(isolated_svc):
    env, svc = isolated_svc['env'], isolated_svc['svc']
    hello_a = _host(env.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(env.config, _hello(PIN_B, 'docB', 22))
    assert hello_a['ok'] is True and hello_b['ok'] is True
    return env, svc, hello_a, hello_b


def _row(view, pin):
    return next(row for row in view['channels'] if row['pin'] == pin)


def test_rename_persists_without_changing_binding_history_or_peer(isolated_svc):
    env, svc, hello_a, hello_b = _connect(isolated_svc)
    bind_a = env.channel_a['binding_id']
    bind_b = env.channel_b['binding_id']
    registry = GptChannelRegistry(env.root / 'gpt-channels.json', generation_root=env.root)
    before = registry.get(bind_a)
    history_len = len(before.get('history') or [])
    svc.rename_gpt_channel(bind_a, 'Bridge')
    view = svc.gpt_channels_view()
    row_a = _row(view, PIN_A)
    row_b = _row(view, PIN_B)
    assert row_a['label'] == 'Bridge'
    assert row_a['binding_id'] == bind_a
    assert row_a['pin'] == PIN_A
    assert row_b.get('label') in ('', None)
    kept = registry.get(bind_a)
    assert kept['binding_id'] == bind_a
    assert kept['pin'] == PIN_A
    assert kept['binding_epoch'] == before['binding_epoch']
    assert len(kept.get('history') or []) >= history_len
    kept_b = registry.get(bind_b)
    assert kept_b['pin'] == PIN_B
    assert kept_b.get('label') in ('', None)
    assert hello_a.get('lease') and hello_b.get('lease')
    svc.close()
    restored = DesktopService(
        isolated_svc['tmp'] / 'state', [], lambda *_: pytest.fail('Real provider'), '',
        is_fixture=False, chrome_session_id=PIN_A, extension_config_dir=env.root)
    try:
        again = _row(restored.gpt_channels_view(), PIN_A)
        assert again['label'] == 'Bridge'
        assert again['binding_id'] == bind_a
        assert again['pin'] == PIN_A
    finally:
        restored.close()


def test_disconnect_keeps_history_and_pending_return_on_same_binding(return_svc):
    env, svc = return_svc['env'], return_svc['svc']
    hello_a, hello_b = env.connect()
    _run_two_results(env, svc, hello_a, hello_b)
    bind_a = env.channel_a['binding_id']
    bind_b = env.channel_b['binding_id']
    before_a = [item for item in _queue_items(svc) if item.get('gpt_binding') == bind_a]
    assert before_a and before_a[0]['status'] == 'pending'
    history_a = GptChannelRegistry(env.root / 'gpt-channels.json').get(bind_a).get('history')
    svc.disconnect_gpt_channel(bind_a)
    view = svc.gpt_channels_view()
    assert {row['pin'] for row in view['channels']} == {PIN_B}
    kept_a = GptChannelRegistry(env.root / 'gpt-channels.json').get(bind_a)
    assert kept_a['state'] == 'disconnected'
    assert kept_a['binding_id'] == bind_a
    assert kept_a.get('history')
    assert len(kept_a.get('history') or []) >= len(history_a or [])
    pending_a = [item for item in _queue_items(svc) if item.get('gpt_binding') == bind_a]
    assert pending_a and pending_a[0]['status'] == 'pending'
    assert pending_a[0]['text'] == SECRET_A
    poll_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert poll_a.get('ok') is False
    poll_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)
    assert poll_b.get('ok') is True
    assert SECRET_B in ((poll_b.get('offer') or {}).get('payload') or '')
    assert SECRET_A not in str(poll_b)
    live_b = GptChannelRegistry(env.root / 'gpt-channels.json').get(bind_b)
    assert live_b['state'] != 'disconnected'


def test_reconnect_after_disconnect_keeps_binding_and_label(isolated_svc):
    env, svc, _, _ = _connect(isolated_svc)
    bind_a = env.channel_a['binding_id']
    svc.rename_gpt_channel(bind_a, 'Bridge')
    svc.disconnect_gpt_channel(bind_a)
    connected = _host(env.config, dict(kind='connect_channel', chat_id=PIN_A))
    assert connected['ok'] is True
    assert connected['binding_id'] == bind_a
    revived = _host(env.config, _hello(PIN_A, 'docA', 11))
    assert revived['ok'] is True
    row = _row(svc.gpt_channels_view(), PIN_A)
    assert row['binding_id'] == bind_a
    assert row['label'] == 'Bridge'
    listed = [item for item in GptChannelRegistry(env.root / 'gpt-channels.json').list_channels()
              if item['pin'] == PIN_A]
    assert len(listed) == 1


def test_desktop_api_exposes_rename_and_disconnect(isolated_svc):
    env, svc, _, _ = _connect(isolated_svc)
    api = DesktopApi(svc)
    renamed = api.rename_gpt_channel(env.channel_a['binding_id'], 'Bridge')
    assert renamed['ok'] is True
    stopped = api.disconnect_gpt_channel(env.channel_a['binding_id'])
    assert stopped['ok'] is True
    view = api.gpt_channels_view()
    assert view['ok'] is True
    assert {row['pin'] for row in view['data']['channels']} == {PIN_B}


def test_single_channel_rejects_rename_and_disconnect(single_svc):
    env, svc = single_svc['env'], single_svc['svc']
    binding = env.channel_a['binding_id']
    with pytest.raises(ValueError, match='gpt_channels_require_isolated_registry'):
        svc.rename_gpt_channel(binding, 'Bridge')
    with pytest.raises(ValueError, match='gpt_channels_require_isolated_registry'):
        svc.disconnect_gpt_channel(binding)
    assert svc.gpt_channels_view()['isolated'] is False
