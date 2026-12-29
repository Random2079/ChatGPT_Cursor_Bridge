import threading
from contextlib import nullcontext

import pytest

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand
from cli_dispatcher import acp_cursor, automatic_send_auth as auth


def test_independent_cursor_cli_agents_keep_legacy_binding_and_own_queues(tmp_path):
    root = tmp_path / 'state'
    hub = MultiAgentHub(root / 'multi_agent')
    service = DesktopService.__new__(DesktopService)
    service.data_dir = root
    service.lock = threading.RLock()
    service._multi_agent = lambda: hub
    service.automatic_cursor_view = lambda **_: {}
    old = tmp_path / 'Search_JF'
    portfolio = tmp_path / 'Portfolio'
    other = tmp_path / 'Other'
    for folder in (old, portfolio, other):
        folder.mkdir()
    legacy = hub.register(alias='CursorCLI', repo=str(old), project_id='Search_JF',
                          executor='cursor_cli', bound_at_ms=1,
                          chat_id='a0000000-0000-4000-8000-000000000001')
    service.register_cursor_cli_agent('Portfolio', str(portfolio), 'fast[]', 'agent')
    service.register_cursor_cli_agent('Research', str(other), 'auto', 'ask')
    with pytest.raises(ValueError, match='уже занято'):
        service.register_cursor_cli_agent('portfolio', str(other), 'auto', 'ask')
    hub = MultiAgentHub(root / 'multi_agent')
    assert hub.registry.get('CursorCLI').public() == legacy
    a = hub.registry.get('Portfolio')
    b = hub.registry.get('Research')
    assert a.chat_id != b.chat_id
    assert hub.route(ParsedCommand(target=a.alias, body='before setup'), source_id='no-acp',
                     gpt_binding='pin', received_at_ms=a.bound_at_ms + 1)['reason'] == 'cursor_acp_session_required'
    hub.bind_cursor_acp_session(a.alias, a.chat_id, 'a0000000-0000-4000-8000-000000000002')
    assert hub.route(ParsedCommand(target=a.alias, body='one'), source_id='msg-a',
                     gpt_binding='pin', received_at_ms=a.bound_at_ms + 1)['ok']
    assert hub.route(ParsedCommand(target=b.alias, body='two'), source_id='msg-b',
                     gpt_binding='pin', received_at_ms=b.bound_at_ms + 1)['ok']
    first, = hub._lanes[a.alias].queue
    second, = hub._lanes[b.alias].queue
    assert (first.repo, first.model, first.cursor_mode) == (str(portfolio), 'fast[]', 'agent')
    assert (second.repo, second.model, second.cursor_mode) == (str(other), 'auto', 'ask')
    session_a = 'a0000000-0000-4000-8000-000000000002'
    session_b = 'a0000000-0000-4000-8000-000000000003'
    hub.bind_cursor_acp_session(a.alias, a.chat_id, session_a)
    with pytest.raises(ValueError, match='Неверная привязка'):
        hub.bind_cursor_acp_session(b.alias, b.chat_id, session_a)
    hub.bind_cursor_acp_session(b.alias, b.chat_id, session_b)
    persisted = MultiAgentHub(root / 'multi_agent').registry
    assert (persisted.get(a.alias).acp_session_id, persisted.get(b.alias).acp_session_id) == (session_a, session_b)
    assert hub.route(ParsedCommand(target=a.alias, mode='agent', session=session_b, body='wrong'),
                     source_id='msg-c', gpt_binding='pin',
                     received_at_ms=a.bound_at_ms + 1)['reason'] == 'cursor_acp_session_not_known_for_binding'
    hub.stop_agent(a.alias)
    assert hub._lanes[a.alias].stop.is_set()
    assert not hub._lanes[b.alias].stop.is_set()
    assert list(hub._lanes[b.alias].queue) == [second]


def test_first_turn_creates_then_resumes_each_acp_session(tmp_path, monkeypatch):
    root = tmp_path / 'state'
    hub = MultiAgentHub(root / 'multi_agent')
    service = DesktopService.__new__(DesktopService)
    service.data_dir, service.lock, service.closed, service.is_fixture = root, threading.RLock(), False, False
    service._multi_agent = lambda: hub
    service.automatic_cursor_view = lambda **_: {}
    service.cursor_acp_model_catalog = lambda: {'models': []}
    service._record_cursor_acp_model_catalog = lambda *_: None
    workspace_a = tmp_path / 'Portfolio'
    workspace_b = tmp_path / 'Research'
    sessions = {workspace_a: 'a0000000-0000-4000-8000-000000000004',
                workspace_b: 'a0000000-0000-4000-8000-000000000005'}
    events = []
    unavailable = set()

    class Client:
        def __init__(self, _command, cwd, **options):
            self.cwd, self.permission = cwd, options['permission_handler']
            self.session_id, self.session_setup, self.prompt_trace, self.process_exit = '', {}, {}, {}

        def start(self, *, launch, config_dir, **_):
            with launch:
                events.append((self.cwd, 'profile', config_dir))

        def new_session(self):
            self.session_id = sessions[self.cwd]
            events.append((self.cwd, 'new', self.session_id))

        def load_session(self, session_id, *, development):
            assert development and session_id == sessions[self.cwd]
            events.append((self.cwd, 'load', session_id))
            if self.cwd in unavailable:
                raise acp_cursor.AcpError('Session not found')
            self.session_id = session_id
            return {}

        def model_catalog(self, _):
            return '', {}, []

        def resolve_model(self, requested, _):
            return requested

        def enter_agent_mode(self, _):
            events.append((self.cwd, 'mode', 'agent'))

        def enter_mode(self, _, mode):
            assert self.permission({'kind': 'edit'}) is False
            events.append((self.cwd, 'mode', mode))

        def select_model(self, _, model):
            events.append((self.cwd, 'model', model))
            return model

        def assign_model(self, _, model):
            events.append((self.cwd, 'assign', model))
            return dict(requested=model, chosen=model, confirmed=model,
                        method='session/set_config_option')

        def prompt(self, *_args, **_kwargs):
            return dict(bound=True, session_id=self.session_id, expected_session_id=self.session_id,
                        prompt_request_id=5, completed_request_id=5, stopReason='end_turn', text='fixture')

        def close(self):
            pass

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['fixture'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', nullcontext)
    from cli_dispatcher.providers import cursor_cli
    monkeypatch.setattr(cursor_cli, 'find_agent_cmd', lambda: ['fixture'])

    auth.reset_process_state()
    try:
        for folder, model, mode in ((workspace_a, 'fast[]', 'agent'), (workspace_b, 'quick[]', 'ask')):
            folder.mkdir()
            service.register_cursor_cli_agent(folder.name, str(folder), model, mode)

        def task(alias, mode=None):
            lane = hub._lanes[alias]
            reply = hub.route(ParsedCommand(target=alias, body='fixture'),
                              source_id=f'msg-{len(events)}', manual_permit=auth.authorize_manual(), cursor_mode=mode)
            assert reply['ok']
            return service._deliver_cursor_cli_task(lane.queue.pop(0))

        for turn in range(2):
            for folder in sessions:
                result = task(folder.name, 'agent_new' if turn == 0 and folder == workspace_a else None)
                assert result['status'] == 'sent'
                assert result['session_id'] == sessions[folder]
        unavailable.add(workspace_a)
        assert task('Portfolio')['status'] == 'unavailable'
        assert task('Research')['status'] == 'sent'
        assert [(cwd.name, phase, value) for cwd, phase, value in events if phase in ('new', 'load')] == [
            ('Portfolio', 'new', sessions[workspace_a]), ('Research', 'new', sessions[workspace_b]),
            ('Portfolio', 'load', sessions[workspace_a]), ('Research', 'load', sessions[workspace_b]),
            ('Portfolio', 'load', sessions[workspace_a]), ('Research', 'load', sessions[workspace_b]),
        ]
        assert {event for event in events if event[1] == 'mode'} == {
            (workspace_a, 'mode', 'agent'), (workspace_b, 'mode', 'ask')}
        assert {event for event in events if event[1] == 'assign'} == {
            (workspace_a, 'assign', 'fast[]'), (workspace_b, 'assign', 'quick[]')}
    finally:
        auth.reset_process_state()
