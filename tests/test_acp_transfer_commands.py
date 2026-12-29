"""Control commands for ACP session transfer and its concurrency guards."""
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth, gpt_agent_commands, gpt_return_auth
from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_agent_commands import parse_control
from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand

ORIGINAL = 'a0000000-0000-4000-8000-000000000066'
CREATED = 'a0000000-0000-4000-8000-000000000099'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'

HANDOFF = """# Handoff · Bridge

## Цель проекта и основные требования владельца
- Цель проекта: транспорт и диспетчер.

## Текущее состояние и этап разработки
- По документации: M9.10

## Ограничения и запреты владельца
- Без commit и push.

## Реализованные возможности
- ACP-сессии.

## Незавершённые задачи и текущие блокеры
- Нет подтверждённых блокеров.

## Следующий безопасный шаг для агента
- Сверить Git и MAP.md.
"""


def block(text):
    return f'<<<CURSOR_TASK>>>\n{text}\n<<<END_CURSOR_TASK>>>'


def control(text):
    return parse_control(parse_addressed_command(block(text)))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    hub = MultiAgentHub(tmp_path / 'state' / 'multi_agent')
    service = DesktopService.__new__(DesktopService)
    service.data_dir = tmp_path / 'state'
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service._multi_agent = lambda: hub
    service.events = SimpleNamespace(append=lambda *args, **kwargs: None)
    service.automatic_cursor_view = lambda **_: {}
    service.cursor_acp_model_catalog = lambda: {'models': [{'id': MODEL}]}
    service.multi_agent_handoff = lambda project_id, notes='': dict(
        handoff=HANDOFF, unfinished_ids=[], sources=[{'ref': 'D6', 'available': True}],
        incomplete=False, notes=notes, project_id=project_id)
    folder = tmp_path / 'SubRipper'
    folder.mkdir()
    service.register_cursor_cli_agent('SubRipper', str(folder), MODEL, 'agent')
    hub.bind_cursor_acp_session('SubRipper', hub.registry.get('SubRipper').chat_id, ORIGINAL)
    calls = []
    control_box = dict(hook=None)

    class Client:
        session_id = None
        session_setup = {'modes': {'currentModeId': 'plan', 'availableModes': [{'id': 'ask'}]},
                         'models': {'currentModelId': 'default[]'}}

        def __init__(self, *args, **kwargs):
            calls.append('init')

        def resolve_model(self, model, catalog):
            return MODEL

        def start(self, **kwargs):
            calls.append('start')

        def new_session(self):
            self.session_id = CREATED
            calls.append('new')
            return CREATED

        def enter_mode(self, session, mode):
            calls.append(('mode', mode))

        def assign_model(self, session, model):
            calls.append(('assign', model))
            return dict(requested=model, chosen=model, confirmed=model,
                        method='session/set_config_option')

        def prompt(self, text, **kwargs):
            calls.append(('prompt', text))
            if control_box['hook'] is not None:
                control_box['hook']()
            token = text.rsplit('без пояснений: ', 1)[-1].strip()
            return dict(text=token, stopReason='end_turn')

        def close(self):
            calls.append('close')

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(tmp_path / 'cfg'))
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli', lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    yield SimpleNamespace(service=service, hub=hub, calls=calls, hook=control_box)
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()


def binding(hub, alias='SubRipper'):
    return hub.registry.get(alias).acp_session_id


def test_transfer_agent_command_returns_structured_result(setup):
    service, hub = setup.service, setup.hub
    command = control('bridge: transfer_agent SubRipper')
    assert command.action == 'transfer_agent' and command.alias == 'SubRipper'
    result = gpt_agent_commands.execute(service, command, lambda: None)
    assert result['ok'] is True and result['action'] == 'transfer_agent'
    assert result['alias'] == 'SubRipper'
    assert result['project_id'] == hub.registry.get('SubRipper').project_id
    assert result['previous_session_id'] == ORIGINAL
    assert result['active_session_id'] == CREATED
    assert result['model'] == MODEL and result['mode'] == 'agent'
    assert result['confirmed'] is True
    assert result['operation_id']
    assert result['reason'] == ''
    assert binding(hub) == CREATED


def test_unknown_agent_is_a_structured_refusal(setup):
    service = setup.service
    result = gpt_agent_commands.execute(service, control('bridge: transfer_agent missing'), lambda: None)
    assert result['ok'] is False
    assert result['alias'] == 'missing'
    assert 'не найден' in result['reason'].lower()
    result = gpt_agent_commands.execute(service, control('bridge: rollback_agent missing'), lambda: None)
    assert result['ok'] is False and 'не найден' in result['reason'].lower()


def test_non_acp_agent_is_refused(setup):
    service, hub = setup.service, setup.hub
    hub.register(alias='Plain', repo=hub.registry.get('SubRipper').repo, executor='codex')
    result = gpt_agent_commands.execute(service, control('bridge: transfer_agent Plain'), lambda: None)
    assert result['ok'] is False
    assert 'CursorCLI' in result['reason']


def test_busy_lane_is_refused_without_switching(setup):
    service, hub = setup.service, setup.hub
    hub._lanes['SubRipper'].busy = True
    try:
        result = gpt_agent_commands.execute(service, control('bridge: transfer_agent SubRipper'), lambda: None)
    finally:
        hub._lanes['SubRipper'].busy = False
    assert result['ok'] is False
    assert 'завершения' in result['reason']
    assert binding(hub) == ORIGINAL


def test_rollback_agent_command_returns_previous_session(setup):
    service, hub = setup.service, setup.hub
    gpt_agent_commands.execute(service, control('bridge: transfer_agent SubRipper'), lambda: None)
    assert binding(hub) == CREATED
    result = gpt_agent_commands.execute(service, control('bridge: rollback_agent SubRipper'), lambda: None)
    assert result['ok'] is True and result['action'] == 'rollback_agent'
    assert result['active_session_id'] == ORIGINAL
    assert result['previous_session_id'] == ''
    assert binding(hub) == ORIGINAL
    again = gpt_agent_commands.execute(service, control('bridge: rollback_agent SubRipper'), lambda: None)
    assert again['ok'] is True and again['active_session_id'] == ORIGINAL


def test_list_agents_exposes_transfer_state_without_context(setup):
    service, hub = setup.service, setup.hub
    listed = gpt_agent_commands.execute(service, control('bridge: list_agents'), lambda: None)
    row = next(item for item in listed['agents'] if item['alias'] == 'SubRipper')
    assert row['transfer_available'] is True
    assert row['previous_session_id'] == ''
    assert row['transfer_state'] == 'idle'
    assert row['rollback_available'] is False
    assert not any('Handoff' in str(value) or 'Ограничения' in str(value) for value in row.values())
    gpt_agent_commands.execute(service, control('bridge: transfer_agent SubRipper'), lambda: None)
    row = next(item for item in gpt_agent_commands.execute(
        service, control('bridge: list_agents'), lambda: None)['agents'] if item['alias'] == 'SubRipper')
    assert row['previous_session_id'] == ORIGINAL
    assert row['rollback_available'] is True
    hub.begin_transfer('SubRipper')
    try:
        row = next(item for item in gpt_agent_commands.execute(
            service, control('bridge: list_agents'), lambda: None)['agents'] if item['alias'] == 'SubRipper')
        assert row['transfer_state'] == 'running' and row['transfer_available'] is False
    finally:
        hub.end_transfer('SubRipper')


def test_help_lists_transfer_commands():
    assert any('transfer_agent' in line for line in gpt_agent_commands.CONTROL_HELP)
    assert any('rollback_agent' in line for line in gpt_agent_commands.CONTROL_HELP)
    with pytest.raises(ValueError):
        control('bridge: transfer_agent')
    with pytest.raises(ValueError):
        control('bridge: transfer_agent a b')


def test_existing_commands_still_parse():
    assert control('bridge: list_agents').action == 'list_agents'
    assert control('bridge: catalog').action == 'catalog'
    assert control('bridge: update_agent X model=auto').action == 'update_agent'
    assert control('bridge: select_agent X').action == 'select_agent'


def test_new_task_during_transfer_is_refused_not_queued(setup):
    service, hub = setup.service, setup.hub
    routed = {}

    def hook():
        routed['reply'] = hub.route(ParsedCommand(target='SubRipper', body='new work'), source_id='s-1')

    setup.hook['hook'] = hook
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'activated'
    assert routed['reply']['ok'] is False
    assert routed['reply']['reason'] == 'acp_transfer_in_progress'
    lane = hub._lanes['SubRipper']
    assert lane.queue == [] and lane.current is None
    assert binding(hub) == CREATED


def test_model_change_during_transfer_is_blocked_and_settings_kept(setup):
    service, hub = setup.service, setup.hub
    blocked = {}

    def hook():
        try:
            hub.set_cursor_cli_preferences('SubRipper', 'agent', 'auto')
        except ValueError as exc:
            blocked['reason'] = str(exc)

    setup.hook['hook'] = hook
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert 'перенос' in blocked['reason']
    assert result['status'] == 'activated'
    assert hub.registry.get('SubRipper').cursor_model == MODEL
    assert binding(hub) == CREATED


def test_mode_change_during_transfer_is_blocked(setup):
    service, hub = setup.service, setup.hub

    def hook():
        try:
            hub.set_cursor_cli_preferences('SubRipper', 'ask', MODEL)
        except ValueError:
            pass

    setup.hook['hook'] = hook
    service.transfer_cursor_cli_acp_session('SubRipper')
    assert hub.registry.get('SubRipper').cursor_mode == 'agent'
    assert binding(hub) == CREATED


def test_direct_settings_change_during_transfer_aborts_activation(setup):
    """A write that bypasses the hub guard is caught by the pre-activation recheck."""
    service, hub = setup.service, setup.hub

    def hook():
        hub.registry.set_cursor_cli_preferences('SubRipper', 'agent', 'auto')

    setup.hook['hook'] = hook
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert 'Настройки' in result['reason']
    assert binding(hub) == ORIGINAL
    assert hub.registry.get('SubRipper').cursor_model == 'auto'


def test_preferences_cannot_change_while_transfer_runs(setup):
    service, hub = setup.service, setup.hub
    hub.begin_transfer('SubRipper')
    try:
        with pytest.raises(ValueError, match='перенос'):
            hub.set_cursor_cli_preferences('SubRipper', 'ask', MODEL)
    finally:
        hub.end_transfer('SubRipper')
    assert hub.registry.get('SubRipper').cursor_mode == 'agent'


def test_agent_removed_during_transfer_returns_failure(setup):
    service, hub = setup.service, setup.hub
    setup.hook['hook'] = lambda: hub.unregister('SubRipper')
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert result['reason']


def test_rebind_during_transfer_is_blocked(setup):
    service, hub = setup.service, setup.hub
    blocked = {}

    def hook():
        try:
            hub.bind_cursor_acp_session('SubRipper', hub.registry.get('SubRipper').chat_id,
                                        'a0000000-0000-4000-8000-0000000000aa', replace_session=ORIGINAL)
        except ValueError as exc:
            blocked['reason'] = str(exc)

    setup.hook['hook'] = hook
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert 'перенос' in blocked['reason']
    assert result['status'] == 'activated'
    assert binding(hub) == CREATED


def test_rollback_is_refused_while_transfer_runs(setup):
    service, hub = setup.service, setup.hub
    hub.begin_transfer('SubRipper')
    try:
        assert service.rollback_cursor_acp_session('SubRipper')['status'] in ('refused', 'already')
    finally:
        hub.end_transfer('SubRipper')
    assert binding(hub) == ORIGINAL


def test_notify_transfer_uses_existing_return_queue(setup, monkeypatch):
    service = setup.service
    sent = []
    monkeypatch.setattr(service, '_note_gpt_return_expects', lambda reports, **kw: sent.extend(reports))
    gpt_return_auth.arm_on()
    outcome = dict(status='activated', alias='SubRipper', operation_id='op123',
                   project_id='proj', previous_session_id=ORIGINAL, new_session_id=CREATED,
                   model=MODEL, mode='agent', confirmed=True, reason='')
    first = service.notify_acp_transfer(outcome, gpt_binding='binding-1')
    assert first['return_delivery'] == 'queued'
    assert len(sent) == 1
    second = service.notify_acp_transfer(outcome, gpt_binding='binding-1')
    assert second['return_delivery'] == 'duplicate'
    assert len(sent) == 1


def test_notify_transfer_respects_disarmed_auto_return(setup, monkeypatch):
    service = setup.service
    sent = []
    monkeypatch.setattr(service, '_note_gpt_return_expects', lambda reports, **kw: sent.extend(reports))
    gpt_return_auth.stop()
    outcome = dict(status='activated', alias='SubRipper', operation_id='op1', new_session_id=CREATED,
                   confirmed=True)
    result = service.notify_acp_transfer(outcome, gpt_binding='binding-1')
    assert result['return_delivery'] == 'auto_return_off'
    assert sent == []


def test_notify_transfer_requires_binding_and_success(setup, monkeypatch):
    service = setup.service
    sent = []
    monkeypatch.setattr(service, '_note_gpt_return_expects', lambda reports, **kw: sent.extend(reports))
    gpt_return_auth.arm_on()
    assert service.notify_acp_transfer(
        dict(status='activated', alias='SubRipper', operation_id='op1', confirmed=True),
        gpt_binding='')['return_delivery'] == 'no_binding'
    assert service.notify_acp_transfer(
        dict(status='failed', alias='SubRipper', operation_id='op2', reason='x', confirmed=False),
        gpt_binding='b')['return_delivery'] == 'not_successful'
    assert sent == []
    assert binding(setup.hub) == ORIGINAL


def test_notify_failure_does_not_revert_the_switch(setup, monkeypatch):
    service, hub = setup.service, setup.hub
    gpt_return_auth.arm_on()
    monkeypatch.setattr(service, '_note_gpt_return_expects',
                        lambda reports, **kw: (_ for _ in ()).throw(OSError('queue down')))
    service.transfer_cursor_cli_acp_session('SubRipper')
    assert binding(hub) == CREATED
    result = service.notify_acp_transfer(
        dict(status='activated', alias='SubRipper', operation_id='op9', new_session_id=CREATED,
             confirmed=True), gpt_binding='binding-1')
    assert result['return_delivery'] == 'failed'
    assert binding(hub) == CREATED
