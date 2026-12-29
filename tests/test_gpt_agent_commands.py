import os
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from cli_dispatcher import codex_catalog, codex_executor, model_prefs
from cli_dispatcher.auto_transfer import addressed_command, parse_addressed_command
from cli_dispatcher.gpt_agent_commands import parse_control
from cli_dispatcher.providers.base import TurnResult
from experiments.chrome_handoff.native_store import _command_text_ok


def block(text):
    return f'<<<CURSOR_TASK>>>\n{text}\n<<<END_CURSOR_TASK>>>'


def test_model_header_and_controls_are_extension_only():
    text = block('target: CursorCLI\nmodel: test-model[fast]\nRun')
    parsed = parse_addressed_command(text)
    assert (parsed.target, parsed.model, parsed.body) == ('CursorCLI', 'test-model[fast]', 'Run')
    assert _command_text_ok(text)
    for invalid in ('model: x', 'model: --no-sandbox\nRun', 'model: x\nmodel: y\nRun'):
        assert not _command_text_ok(block(invalid))
        with pytest.raises(ValueError):
            parse_addressed_command(block(invalid))
    for advanced in (text, block('bridge: catalog')):
        with pytest.raises(ValueError):
            addressed_command(advanced)
    assert parse_control(parse_addressed_command(block('bridge: sessions Codex P 2'))).page == 2
    assert parse_control(parse_addressed_command('@Cursor\nbridge: catalog')) is None


def test_cursor_models_refresh_and_persist_without_using_suggestions(tmp_path, monkeypatch):
    cache = tmp_path / 'models.txt'
    calls = []
    monkeypatch.setattr('cli_dispatcher.providers.cursor_cli.find_agent_cmd', lambda: ['cursor-agent'])

    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout='Available models\n\x1b[33mfixture\x1b[0m - Model\nfixture - Repeat',
                               stderr='--flag - warning')

    monkeypatch.setattr(model_prefs.subprocess, 'run', run)
    assert model_prefs.cursor_model_catalog(cache) == ['fixture']
    assert model_prefs.cursor_model_catalog(cache) == ['fixture']
    assert calls == [['cursor-agent', '--list-models']]
    assert cache.read_text(encoding='utf-8') == 'fixture\n'
    stale = time.time() - 600
    os.utime(cache, (stale, stale))
    monkeypatch.setattr(model_prefs.subprocess, 'run',
                        lambda *a, **k: SimpleNamespace(returncode=1, stdout='', stderr='login required'))
    with pytest.raises(ValueError):
        model_prefs.cursor_model_catalog(cache)
    assert cache.read_text(encoding='utf-8') == 'fixture\n'


def test_codex_validates_model_and_records_actual_cli_model(tmp_path, monkeypatch):
    @contextmanager
    def fake_server(*args, **kwargs):
        def request(method, *, cursor, **params):
            assert method == 'model/list' and params['includeHidden'] is False
            if cursor is None:
                return dict(data=[dict(model='requested'), dict(model='hidden', hidden=True)], nextCursor='next')
            return dict(data=[dict(model='second')])
        yield request, {}

    monkeypatch.setattr(codex_catalog, 'app_server', fake_server)
    assert codex_catalog.list_models() == ['requested', 'second']

    executor = codex_executor.CodexAutomaticExecutor(tmp_path / 'sessions.json')
    monkeypatch.setattr(executor, 'probe', lambda _: {'available': True})
    calls = []

    def send(*args, **kwargs):
        calls.append(kwargs['model'])
        return TurnResult(text='answer', model='reported')

    monkeypatch.setattr(codex_executor, 'CodexCliProvider', lambda *args, **kwargs: SimpleNamespace(send=send))
    task = SimpleNamespace(alias='Codex', repo=str(tmp_path), body='test', model='hidden')
    assert executor.run(task, should_stop=lambda: False)['detail'] == 'model_unavailable'
    assert not calls
    task.model = 'requested'
    assert executor.run(task, should_stop=lambda: False)['model'] == 'reported'
    assert calls == ['requested']

    executor._persist_selection(task.alias, task.repo, 'fresh-session')
    task.received_at_ms = 1
    assert executor.run(task, should_stop=lambda: False)['detail'] == 'executor_retargeted'
    assert calls == ['requested']


def test_management_command_names_parse_without_llm_headers():
    from cli_dispatcher.gpt_agent_commands import parse_control, CONTROL_HELP

    catalog = parse_control(parse_addressed_command(block('bridge: list_projects')))
    assert catalog.action == 'list_projects'
    agents = parse_control(parse_addressed_command(block('bridge: list_agents')))
    assert agents.action == 'list_agents'
    models = parse_control(parse_addressed_command(block('bridge: list_models CursorCLI')))
    assert (models.action, models.provider) == ('list_models', 'CursorCLI')
    created = parse_control(parse_addressed_command(
        block('bridge: create_agent CursorCLI SubRipper SubRipper model=auto mode=agent session=new')))
    assert (created.action, created.provider, created.alias, created.project) == (
        'create_agent', 'CursorCLI', 'SubRipper', 'SubRipper')
    assert created.model == 'auto' and created.mode == 'agent' and created.session == 'new'
    updated = parse_control(parse_addressed_command(
        block('bridge: update_agent SubRipper model=auto mode=ask')))
    assert (updated.action, updated.alias, updated.model, updated.mode) == (
        'update_agent', 'SubRipper', 'auto', 'ask')
    selected = parse_control(parse_addressed_command(block('bridge: select_agent SubRipper')))
    assert (selected.action, selected.alias) == ('select_agent', 'SubRipper')
    legacy = parse_control(parse_addressed_command(block('bridge: catalog')))
    assert legacy.action == 'catalog'
    assert any('list_agents' in row for row in CONTROL_HELP)


def test_management_commands_list_create_select_without_executor_llm(tmp_path, monkeypatch):
    from cli_dispatcher import gpt_agent_commands
    from cli_dispatcher.multi_agent import MultiAgentHub

    project = tmp_path / 'SubRipper'
    project.mkdir()
    hub = MultiAgentHub(tmp_path / 'multi')
    calls = []

    class FakeService:
        def __init__(self):
            self.data_dir = tmp_path

        def _multi_agent(self):
            return hub

        def _cursor_cli_projects(self):
            return {'SubRipper': project}

        def _cursor_cli_store(self):
            return SimpleNamespace(session_id='', cwd='', catalog=lambda rows, **k: rows)

        def cursor_acp_model_catalog(self):
            return {'models': [{'id': 'auto'}, {'id': 'fast[]'}]}

        def register_cursor_cli_agent(self, alias, repo, model='auto', mode='agent'):
            calls.append(('register', alias, repo, model, mode))
            return {'registered': hub.register(
                alias=alias, repo=repo, chat_id='a0000000-0000-4000-8000-000000000001',
                executor='cursor_cli', bound_at_ms=1, cursor_acp=True,
                cursor_model=model, cursor_mode=mode)}

        def create_cursor_cli_acp_session(self, alias, *, _guard=None, replace=False):
            calls.append(('acp_new', alias, replace))
            hub.bind_cursor_acp_session(alias, hub.registry.get(alias).chat_id,
                                       'a0000000-0000-4000-8000-000000000099')
            return 'a0000000-0000-4000-8000-000000000099'

        def select_default_agent(self, alias=''):
            calls.append(('default', alias))
            hub.registry.set_default(alias)
            return {}

        def set_cursor_cli_preferences(self, alias, mode, model):
            calls.append(('prefs', alias, mode, model))
            hub.set_cursor_cli_preferences(alias, mode, model)
            return {}

    service = FakeService()
    guard = lambda: None
    listed = gpt_agent_commands.execute(
        service, gpt_agent_commands.parse_control(parse_addressed_command(block('bridge: list_projects'))), guard)
    assert any(row['id'] == 'SubRipper' for row in listed['projects']['CursorCLI'])
    created = gpt_agent_commands.execute(
        service,
        gpt_agent_commands.parse_control(parse_addressed_command(
            block('bridge: create_agent CursorCLI SubRipper SubRipper model=auto mode=agent session=new'))),
        guard)
    assert created['alias'] == 'SubRipper'
    assert created['session_id'] == 'a0000000-0000-4000-8000-000000000099'
    assert created['executor'] == 'cursor_cli'
    assert ('register', 'SubRipper', str(project.resolve()), 'auto', 'agent') in calls
    assert ('acp_new', 'SubRipper', False) in calls
    agents = gpt_agent_commands.execute(
        service, gpt_agent_commands.parse_control(parse_addressed_command(block('bridge: list_agents'))), guard)
    row = next(item for item in agents['agents'] if item['alias'] == 'SubRipper')
    assert row['model'] == 'auto' and row['mode'] == 'agent'
    assert row['session_id'] == 'a0000000-0000-4000-8000-000000000099'
    gpt_agent_commands.execute(
        service, gpt_agent_commands.parse_control(parse_addressed_command(block('bridge: select_agent SubRipper'))), guard)
    assert hub.registry.default_alias == 'SubRipper'
    gpt_agent_commands.execute(
        service,
        gpt_agent_commands.parse_control(parse_addressed_command(
            block('bridge: update_agent SubRipper mode=ask model=fast[]'))),
        guard)
    assert hub.registry.get('SubRipper').cursor_mode == 'ask'
    assert hub.registry.get('SubRipper').cursor_model == 'fast[]'


def test_create_cursor_cli_acp_session_seeds_before_bind(tmp_path, monkeypatch):
    from cli_dispatcher.desktop_service import DesktopService
    from cli_dispatcher.multi_agent import MultiAgentHub
    from cli_dispatcher.acp_cursor import ACP_SESSION_SEED_PROMPT
    import threading

    hub = MultiAgentHub(tmp_path / 'multi')
    hub.register(alias='SubRipper', repo=str(tmp_path), chat_id='a0000000-0000-4000-8000-000000000001',
                 executor='cursor_cli', bound_at_ms=1, cursor_acp=True, cursor_model='auto', cursor_mode='agent')
    service = DesktopService.__new__(DesktopService)
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service._multi_agent = lambda: hub
    service.cursor_acp_model_catalog = lambda: {'models': [{'id': 'auto'}, {'id': 'default[]'}]}
    prompts = []

    class FakeClient:
        session_id = None
        session_setup = {'modes': {'currentModeId': 'ask', 'availableModes': [{'id': 'ask'}, {'id': 'agent'}]},
                         'models': {'currentModelId': 'default[]', 'availableModels': [{'modelId': 'default[]'}]}}

        def __init__(self, *a, **k):
            pass

        def resolve_model(self, model, catalog):
            return 'default[]'

        def start(self, **k):
            return None

        def new_session(self):
            self.session_id = 'a0000000-0000-4000-8000-000000000077'
            return self.session_id

        def enter_mode(self, session, mode):
            assert mode == 'ask'

        def select_model(self, session, model):
            return model

        def assign_model(self, session, model):
            return dict(requested=model, chosen='default[]' if model == 'auto' else model,
                        confirmed='default[]' if model == 'auto' else model,
                        method='session/set_config_option')

        def prompt(self, text, **k):
            prompts.append(text)
            return dict(text='BRIDGE_ACP_SESSION_READY', stopReason='end_turn')

        def close(self):
            return None

    monkeypatch.setattr('cli_dispatcher.acp_cursor.AcpCursorClient', FakeClient)
    monkeypatch.setattr('cli_dispatcher.acp_cursor.hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr('cli_dispatcher.acp_cursor.isolated_acp_model',
                        lambda seed: __import__('contextlib').nullcontext(tmp_path / 'cfg'))
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli',
                        lambda *a, **k: __import__('contextlib').nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: {})
    session = service.create_cursor_cli_acp_session('SubRipper')
    assert session == 'a0000000-0000-4000-8000-000000000077'
    assert hub.registry.get('SubRipper').acp_session_id == session
    assert prompts == [ACP_SESSION_SEED_PROMPT]


def test_bridge_protocol_accepts_control_without_target():
    from experiments.chrome_handoff.command_format import parse_command
    parsed = parse_command('@bridge\nbridge: list_agents\n@endbridge')
    assert parsed.protocol == 'bridge' and parsed.body == 'bridge: list_agents' and parsed.target is None
    from cli_dispatcher.auto_transfer import parse_addressed_command
    from cli_dispatcher.gpt_agent_commands import parse_control
    control = parse_control(parse_addressed_command('@bridge\nbridge: list_agents\n@endbridge'))
    assert control.action == 'list_agents'


def test_update_agent_refuses_busy_lane(tmp_path):
    from cli_dispatcher import gpt_agent_commands
    from cli_dispatcher.multi_agent import MultiAgentHub

    hub = MultiAgentHub(tmp_path / 'multi')
    hub.register(alias='Busy', repo=str(tmp_path), chat_id='a0000000-0000-4000-8000-000000000001',
                 executor='cursor_cli', bound_at_ms=1, cursor_acp=True)
    lane = hub._lanes['Busy']
    lane.busy = True

    class FakeService:
        data_dir = tmp_path

        def _multi_agent(self):
            return hub

        def set_cursor_cli_preferences(self, *a, **k):
            raise AssertionError('must not update busy agent')

    with pytest.raises(ValueError, match='занят'):
        gpt_agent_commands.execute(
            FakeService(),
            gpt_agent_commands.parse_control(parse_addressed_command(
                block('bridge: update_agent Busy mode=ask'))),
            lambda: None)
