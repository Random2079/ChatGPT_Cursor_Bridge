"""MULTICHAT.06.2-B — isolated channel list and display selection for the mini pult."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_channels import GptChannelRegistry
from tests.test_gpt_channel_hello import PIN_A, PIN_B, IsolatedRig, _hello, _host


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
    return {row['pin']: row for row in view.get('channels') or []}


def test_single_channel_view_has_no_isolated_list(single_svc):
    view = single_svc['svc'].gpt_channels_view()
    assert view.get('isolated') is False
    assert view.get('channels') == []
    assert 'selected_binding_id' not in view or not view.get('selected_binding_id')
    with pytest.raises(ValueError, match='gpt_channels_require_isolated_registry'):
        single_svc['svc'].select_gpt_channel_view(single_svc['env'].channel_a['binding_id'])


def test_isolated_view_lists_real_registry_channels(isolated_svc):
    env, svc = isolated_svc['env'], isolated_svc['svc']
    hello_a = _host(env.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(env.config, _hello(PIN_B, 'docB', 22))
    assert hello_a['ok'] is True and hello_b['ok'] is True
    registry = GptChannelRegistry(env.root / 'gpt-channels.json')
    registry.set_automation(env.channel_a['binding_id'], auto_send=True, auto_return=False)
    registry.set_automation(env.channel_b['binding_id'], auto_send=False, auto_return=True)
    view = svc.gpt_channels_view()
    assert view['isolated'] is True
    rows = _rows(view)
    assert set(rows) == {PIN_A, PIN_B}
    assert rows[PIN_A]['binding_id'] == env.channel_a['binding_id']
    assert rows[PIN_B]['binding_id'] == env.channel_b['binding_id']
    assert rows[PIN_A]['state'] == 'connected'
    assert rows[PIN_B]['state'] == 'connected'
    assert rows[PIN_A]['auto_send'] == 'on'
    assert rows[PIN_A]['auto_return'] == 'disarmed'
    assert rows[PIN_B]['auto_send'] == 'disarmed'
    assert rows[PIN_B]['auto_return'] == 'on'
    assert rows[PIN_A]['channel_stopped'] is False
    assert rows[PIN_A]['execution'] in ('idle', 'running', 'stopped')
    dumped = json.dumps(view)
    assert 'lease' not in dumped
    assert 'Helpdesk' not in dumped
    assert view['selected_binding_id'] in {env.channel_a['binding_id'], env.channel_b['binding_id']}
    attached = svc.automatic_cursor_view(refresh=False)
    assert attached['gpt_channels']['isolated'] is True
    assert {row['pin'] for row in attached['gpt_channels']['channels']} == {PIN_A, PIN_B}


def test_select_changes_display_without_resetting_prefs_or_peers(isolated_svc):
    env, svc = isolated_svc['env'], isolated_svc['svc']
    hello_a = _host(env.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(env.config, _hello(PIN_B, 'docB', 22))
    assert hello_a['ok'] is True and hello_b['ok'] is True
    registry = GptChannelRegistry(env.root / 'gpt-channels.json')
    registry.set_automation(env.channel_a['binding_id'], auto_send=True, auto_return=True)
    registry.set_automation(env.channel_b['binding_id'], auto_send=False, auto_return=True)
    selected = svc.select_gpt_channel_view(env.channel_b['binding_id'])
    assert selected['selected_binding_id'] == env.channel_b['binding_id']
    kept_a = registry.get(env.channel_a['binding_id'])
    kept_b = registry.get(env.channel_b['binding_id'])
    assert kept_a['state'] == 'connected'
    assert kept_b['state'] == 'connected'
    assert kept_a['auto_send'] == 'on'
    assert kept_a['auto_return'] == 'on'
    assert kept_b['auto_send'] == 'disarmed'
    assert kept_b['auto_return'] == 'on'
    env.verify(env.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
    env.verify(env.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])
    again = svc.gpt_channels_view()
    assert again['selected_binding_id'] == env.channel_b['binding_id']


def test_disconnected_channel_is_omitted_from_connected_list(isolated_svc):
    env, svc = isolated_svc['env'], isolated_svc['svc']
    hello_a = _host(env.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(env.config, _hello(PIN_B, 'docB', 22))
    assert hello_a['ok'] is True and hello_b['ok'] is True
    GptChannelRegistry(env.root / 'gpt-channels.json').disconnect(env.channel_b['binding_id'])
    view = svc.gpt_channels_view()
    assert {row['pin'] for row in view['channels']} == {PIN_A}
    assert view['selected_binding_id'] == env.channel_a['binding_id']
