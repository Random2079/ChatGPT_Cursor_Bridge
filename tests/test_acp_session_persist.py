"""ACP session create must leave a loadable session after process exit."""
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_agent_commands import parse_control
from cli_dispatcher.multi_agent import MultiAgentHub
from cli_dispatcher.auto_transfer import parse_addressed_command


def block(text):
    return f'<<<CURSOR_TASK>>>\n{text}\n<<<END_CURSOR_TASK>>>'


@pytest.mark.parametrize("scenario", ["fresh", "replace", "failed_replace"])
def test_create_cursor_cli_acp_session_prompts_before_close(tmp_path, monkeypatch, scenario):
    root = tmp_path / 'state'
    hub = MultiAgentHub(root / 'multi_agent')
    service = DesktopService.__new__(DesktopService)
    service.data_dir = root
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service._multi_agent = lambda: hub
    service.events = SimpleNamespace(append=lambda *args, **kwargs: events.append((args, kwargs)))
    service.automatic_cursor_view = lambda **_: {}
    service.cursor_acp_model_catalog = lambda: {'models': [{'id': 'auto'}, {'id': 'default[]'}]}
    folder = tmp_path / 'SubRipper'
    folder.mkdir()
    service.register_cursor_cli_agent('SubRipper', str(folder), 'auto', 'agent')
    original = 'a0000000-0000-4000-8000-000000000066'
    if scenario != 'fresh':
        hub.bind_cursor_acp_session('SubRipper', hub.registry.get('SubRipper').chat_id, original)
    events = []

    class Client:
        session_id = None
        session_setup = {'modes': {'currentModeId': 'ask', 'availableModes': [{'id': 'ask'}, {'id': 'agent'}]},
                         'models': {'currentModelId': 'default[]', 'availableModels': [{'modelId': 'default[]'}]}}

        def __init__(self, *a, **k):
            events.append('init')

        def resolve_model(self, model, catalog):
            return 'default[]'

        def start(self, **k):
            events.append('start')

        def new_session(self):
            if scenario == 'failed_replace':
                raise acp_cursor.AcpError('fixture setup failure')
            self.session_id = 'a0000000-0000-4000-8000-000000000099'
            events.append('new')
            return self.session_id

        def enter_mode(self, session, mode):
            events.append(('mode', mode))

        def select_model(self, session, model):
            events.append(('model', model))
            return model

        def assign_model(self, session, model):
            events.append(('assign', model))
            return dict(requested=model, chosen=model, confirmed=model,
                        method='session/set_config_option')

        def prompt(self, text, **k):
            events.append(('prompt', text))
            assert 'BRIDGE_ACP_SESSION_READY' in text
            return dict(text='BRIDGE_ACP_SESSION_READY', stopReason='end_turn')

        def close(self):
            self.process_exit = {'last_setup_rpc': {'method': 'session/new', 'outcome': 'timeout'}}
            events.append('close')

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', nullcontext)
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli',
                        lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    auth.reset_process_state()
    try:
        if scenario == 'failed_replace':
            with pytest.raises(ValueError, match='fixture setup failure'):
                service.create_cursor_cli_acp_session('SubRipper', replace=True)
            assert hub.registry.get('SubRipper').acp_session_id == original
            assert MultiAgentHub(root / 'multi_agent').registry.get('SubRipper').acp_session_id == original
            assert events[-1] == (('', 'acp_session', 'setup_failed'), {
                'alias': 'SubRipper',
                'process': {'last_setup_rpc': {'method': 'session/new', 'outcome': 'timeout'}},
            })
            return
        session = service.create_cursor_cli_acp_session('SubRipper', replace=scenario == 'replace')
    finally:
        auth.reset_process_state()
    assert session == 'a0000000-0000-4000-8000-000000000099'
    assert hub.registry.get('SubRipper').acp_session_id == session
    assert 'new' in events
    assert any(item[0] == 'prompt' for item in events if isinstance(item, tuple))
    assert events.index('new') < next(i for i, item in enumerate(events)
                                      if isinstance(item, tuple) and item[0] == 'assign')
    assert next(i for i, item in enumerate(events)
                if isinstance(item, tuple) and item[0] == 'assign') < next(
                    i for i, item in enumerate(events) if isinstance(item, tuple) and item[0] == 'prompt')
    assert events.index(next(item for item in events if isinstance(item, tuple) and item[0] == 'prompt')) < events.index('close')


def test_update_agent_session_new_replaces_stale_acp_binding(tmp_path, monkeypatch):
    from cli_dispatcher import gpt_agent_commands

    root = tmp_path / 'state'
    hub = MultiAgentHub(root / 'multi_agent')
    folder = tmp_path / 'SubRipper'
    folder.mkdir()
    hub.register(alias='SubRipper', repo=str(folder), chat_id='a0000000-0000-4000-8000-000000000001',
                 executor='cursor_cli', bound_at_ms=1, cursor_acp=True, cursor_model='auto', cursor_mode='agent')
    hub.bind_cursor_acp_session('SubRipper', 'a0000000-0000-4000-8000-000000000001',
                                'a0000000-0000-4000-8000-000000000066')
    created = []

    class FakeService:
        data_dir = tmp_path
        busy = False

        def _multi_agent(self):
            return hub

        def set_cursor_cli_preferences(self, alias, mode, model):
            hub.set_cursor_cli_preferences(alias, mode, model)

        def create_cursor_cli_acp_session(self, alias, *, _guard=None, replace=False):
            created.append(replace)
            if not replace and hub.registry.get(alias).acp_session_id:
                raise ValueError('У исполнителя уже есть ACP-сессия')
            if replace:
                hub.clear_cursor_acp_session(alias)
            hub.bind_cursor_acp_session(alias, hub.registry.get(alias).chat_id,
                                       'a0000000-0000-4000-8000-000000000077')
            return 'a0000000-0000-4000-8000-000000000077'

    command = parse_control(parse_addressed_command(block('bridge: update_agent SubRipper session=new')))
    result = gpt_agent_commands.execute(FakeService(), command, lambda: None)
    assert created == [True]
    assert result['session_id'] == 'a0000000-0000-4000-8000-000000000077'
    assert hub.registry.get('SubRipper').acp_session_id == 'a0000000-0000-4000-8000-000000000077'
