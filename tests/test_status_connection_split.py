"""GPT connection status must not mirror send-journal blockers."""
from __future__ import annotations

from pathlib import Path

import cli_dispatcher.desktop_r2 as r2
from cli_dispatcher.desktop_r2 import probe_cursor_agent_status
from cli_dispatcher.desktop_service import DesktopService


class _Conn:
    def __init__(self, state='connected'):
        self._state = state

    def snapshot(self):
        return {'state': self._state, 'message': 'GPT подключён в фоне. Отправок не было.'}

    def close(self):
        return None


def test_gpt_connected_while_journal_blocked(tmp_path: Path):
    service = DesktopService(
        tmp_path / 'state',
        [],
        lambda *a, **k: None,
        'python -c pass',
        chrome_session_id='pin-x',
        is_fixture=False,
        readiness_probe=lambda: {
            'status': 'disarmed',
            'ready': False,
            'live_send_armed': False,
            'blockers': ['live_send_disarmed'],
            'cursor_available': True,
            'cursor_agent_status': 'available',
            'chat': {'authorized': True},
            'cdp': {'cdp_ok': True},
            'pin_open': True,
        },
    )
    service.sessions._data.setdefault('chrome_operations', {})['pin-x'] = {
        'state': 'uncertain',
        'digest': 'deadbeef',
    }
    service.connection = _Conn('connected')
    snap = service.get_snapshot()
    assert snap['gpt_status'] == 'connected'
    assert 'r2_sessions_blocked' in snap['readiness_blockers']
    assert snap['readiness'] == 'blocked'
    assert snap['cursor_status'] == 'available'
    service.close()


def test_cursor_probe_returns_known_labels(monkeypatch):
    r2._cursor_status_cache = None
    monkeypatch.setattr(
        'cli_dispatcher.desktop_r2.find_agent_cmd',
        lambda: ['python', '-c', 'print("1.0")'],
    )
    assert probe_cursor_agent_status() == 'available'
    r2._cursor_status_cache = None
    monkeypatch.setattr('cli_dispatcher.desktop_r2.find_agent_cmd', lambda: None)
    assert probe_cursor_agent_status() == 'missing'
    assert probe_cursor_agent_status(busy=True, phase='executor') == 'working'


def test_hidden_chrome_policy_keeps_minimized_not_headless(monkeypatch, tmp_path: Path):
    """Fully invisible Chrome is unsupported; verified path stays minimized windowless."""
    from bridge.cdp import launch as launch_mod

    states = iter([None, {'webSocketDebuggerUrl': 'ws://local'}])
    monkeypatch.setattr(launch_mod, 'cdp_json_version', lambda *a: next(states))
    monkeypatch.setattr(launch_mod, 'port_open', lambda *a: False)
    monkeypatch.setattr(launch_mod, 'find_chrome_exe', lambda: Path('fake-chrome.exe'))
    calls = []

    class _Proc:
        pid = 4242

    def fake_popen(args, **kw):
        calls.append(args)
        return _Proc()

    monkeypatch.setattr(launch_mod.subprocess, 'Popen', fake_popen)
    launch_mod._clear_chrome_ownership()
    from bridge.cdp import client

    class Cdp:
        def __init__(self, *a, **kw):
            pass

        def call(self, method, params, **kw):
            calls.append((method, params))
            return {'targetId': 't1'}

        def close(self):
            pass

    monkeypatch.setattr(client, 'SyncCdp', Cdp)
    monkeypatch.setattr(client, 'browser_ws_url', lambda p: 'ws://local')
    out = launch_mod.start_bridge_chrome(
        profile=tmp_path / 'p', background=True, windowless=True, url='https://chatgpt.com/c/x'
    )
    assert out.get('background_target') == 't1'
    argv = calls[0]
    assert '--no-startup-window' in argv
    assert '--headless' not in argv and '--headless=new' not in argv
    assert calls[1][0] == 'Target.createTarget'
    assert calls[1][1]['windowState'] == 'minimized'
    assert calls[1][1]['focus'] is False
