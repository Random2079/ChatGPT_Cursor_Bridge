"""Transfer the active CursorCLI ACP session to a freshly prepared one."""
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub

ORIGINAL = 'a0000000-0000-4000-8000-000000000066'
CREATED = 'a0000000-0000-4000-8000-000000000099'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'

HANDOFF = """# Handoff · Bridge

## Цель проекта и основные требования владельца
- Цель проекта: транспорт и диспетчер.

## Текущее состояние и этап разработки
- По документации: M9.09

## Ограничения и запреты владельца
- Без commit и push.
- Не перезапускать Production.

## Реализованные возможности
- ACP-сессии.

## Незавершённые задачи и текущие блокеры
- Нет подтверждённых блокеров.

## Следующий безопасный шаг для агента
- Сверить Git и MAP.md.
"""


@pytest.fixture
def setup(tmp_path, monkeypatch):
    auth.reset_process_state()
    hub = MultiAgentHub(tmp_path / 'state' / 'multi_agent')
    service = DesktopService.__new__(DesktopService)
    service.data_dir = tmp_path / 'state'
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service._multi_agent = lambda: hub
    service.events = SimpleNamespace(append=lambda *args, **kwargs: None)
    service.automatic_cursor_view = lambda **_: {}
    service.cursor_acp_model_catalog = lambda: {'models': [{'id': MODEL}]}
    state = dict(incomplete=False, sources=[{'ref': 'D6', 'available': True}], notes='')

    def handoff(project_id, notes=''):
        state['notes'] = notes
        return dict(handoff=HANDOFF, unfinished_ids=[], sources=list(state['sources']),
                    incomplete=state['incomplete'], notes=notes, project_id=project_id)

    service.multi_agent_handoff = handoff
    folder = tmp_path / 'SubRipper'
    folder.mkdir()
    service.register_cursor_cli_agent('SubRipper', str(folder), MODEL, 'agent')
    hub.bind_cursor_acp_session('SubRipper', hub.registry.get('SubRipper').chat_id, ORIGINAL)
    calls = []
    control = dict(assign_error='', confirm_text='echo', prompt_error='', new_session_error='',
                   assign_result=None)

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
            if control['new_session_error']:
                raise acp_cursor.AcpError(control['new_session_error'])
            self.session_id = CREATED
            calls.append('new')
            return CREATED

        def enter_mode(self, session, mode):
            calls.append(('mode', mode))

        def assign_model(self, session, model):
            calls.append(('assign', model))
            if control['assign_error']:
                raise acp_cursor.AcpError(control['assign_error'])
            return control['assign_result'] or dict(requested=model, chosen=model, confirmed=model,
                                                     method='session/set_config_option')

        def prompt(self, text, **kwargs):
            calls.append(('prompt', text))
            if control['prompt_error']:
                raise acp_cursor.AcpError(control['prompt_error'])
            if control['confirm_text'] == 'echo':
                token = text.rsplit('без пояснений: ', 1)[-1].strip()
                return dict(text=token, stopReason='end_turn')
            return dict(text=control['confirm_text'], stopReason='end_turn')

        def close(self):
            calls.append('close')

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model',
                        lambda seed: nullcontext(tmp_path / 'cfg'))
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli',
                        lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    yield SimpleNamespace(service=service, hub=hub, calls=calls, control=control, state=state)
    auth.reset_process_state()


def binding(hub, alias='SubRipper'):
    return hub.registry.get(alias).acp_session_id


def test_transfer_activates_new_session_and_keeps_settings(setup):
    service, hub, calls = setup.service, setup.hub, setup.calls
    result = service.transfer_cursor_cli_acp_session('SubRipper', notes='Решения: держать M4.')
    assert result['status'] == 'activated'
    assert result['confirmed'] is True
    assert result['previous_session_id'] == ORIGINAL
    assert result['new_session_id'] == CREATED
    assert result['alias'] == 'SubRipper'
    assert result['model'] == MODEL and result['mode'] == 'agent'
    assert result['reason'] == ''
    agent = hub.registry.get('SubRipper')
    assert agent.acp_session_id == CREATED
    assert (agent.cursor_model, agent.cursor_mode, agent.repo, agent.project_id, agent.chat_id) == (
        MODEL, 'agent', str(agent.repo), agent.project_id, agent.chat_id)
    prompt_text = next(item[1] for item in calls if isinstance(item, tuple) and item[0] == 'prompt')
    assert 'Решения, ограничения и запреты владельца' in prompt_text
    assert 'Без commit и push.' in prompt_text
    assert 'BRIDGE_ACP_TRANSFER_OK ' in prompt_text
    assert next(item for item in calls if isinstance(item, tuple) and item[0] == 'mode') == ('mode', 'ask')


def test_confirmation_is_the_unique_operation_token(setup):
    service, hub, calls, control = setup.service, setup.hub, setup.calls, setup.control
    control['confirm_text'] = 'ок'
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert result['confirmed'] is False
    assert 'не подтвердил' in result['reason']
    assert binding(hub) == ORIGINAL

    control['confirm_text'] = 'BRIDGE_ACP_TRANSFER_OK deadbeefdeadbeef'
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert binding(hub) == ORIGINAL


def test_model_assignment_refusal_keeps_the_previous_binding(setup):
    service, hub, control = setup.service, setup.hub, setup.control
    control['assign_error'] = 'ACP не назначил модель: Invalid model value'
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert 'Invalid model value' in result['reason']
    assert binding(hub) == ORIGINAL
    assert not any(isinstance(item, tuple) and item[0] == 'prompt' for item in setup.calls)


def test_incomplete_context_creates_nothing(setup):
    service, hub, calls, state = setup.service, setup.hub, setup.calls, setup.state
    state['incomplete'] = True
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'refused'
    assert 'неполн' in result['reason']
    assert calls == []
    assert binding(hub) == ORIGINAL

    state['incomplete'] = False
    state['sources'] = [{'ref': 'D6', 'available': False}]
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'refused'
    assert calls == []
    assert binding(hub) == ORIGINAL


def test_timeout_and_stop_do_not_switch(setup):
    service, hub, control = setup.service, setup.hub, setup.control
    control['prompt_error'] = 'ACP не ответил: session/prompt'
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert 'не ответил' in result['reason']
    assert binding(hub) == ORIGINAL

    control['prompt_error'] = ''
    control['confirm_text'] = 'BRIDGE_ACP_TRANSFER_OK x'
    auth.stop()
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] in ('refused', 'failed')
    assert binding(hub) == ORIGINAL


def test_double_start_is_rejected_and_second_run_allowed_after(setup):
    service, hub = setup.service, setup.hub
    hub.begin_transfer('SubRipper', 'running-op')
    try:
        result = service.transfer_cursor_cli_acp_session('SubRipper')
    finally:
        hub.end_transfer('SubRipper')
    assert result['status'] == 'busy'
    assert binding(hub) == ORIGINAL
    assert service.transfer_cursor_cli_acp_session('SubRipper')['status'] == 'activated'


def test_source_binding_change_during_operation_aborts(setup):
    service, hub, control = setup.service, setup.hub, setup.control

    def prompt(text, **kwargs):
        # A write that bypasses the hub guard still fails the pre-activation recheck.
        hub.registry.bind_acp_session('SubRipper', hub.registry.get('SubRipper').chat_id,
                                      'a0000000-0000-4000-8000-0000000000aa', replace_session=ORIGINAL)
        return dict(text=control['confirm_text'], stopReason='end_turn')

    import cli_dispatcher.acp_cursor as module
    module.AcpCursorClient.prompt = lambda self, text, **kw: prompt(text, **kw)
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert binding(hub) == 'a0000000-0000-4000-8000-0000000000aa'


def test_busy_lane_and_queue_refuse_without_creating(setup):
    service, hub, calls = setup.service, setup.hub, setup.calls
    lane = hub._lanes['SubRipper']
    lane.busy = True
    try:
        assert service.transfer_cursor_cli_acp_session('SubRipper')['status'] == 'refused'
    finally:
        lane.busy = False
    lane.queue.append(SimpleNamespace(task_id='t1', digest='d1', repo=str(hub.registry.get('SubRipper').repo)))
    assert service.transfer_cursor_cli_acp_session('SubRipper')['status'] == 'refused'
    assert calls == []
    assert binding(hub) == ORIGINAL


def test_write_failure_keeps_the_previous_binding(setup, monkeypatch):
    service, hub = setup.service, setup.hub
    original_save = hub.registry._save
    monkeypatch.setattr(hub.registry, '_save', lambda: (_ for _ in ()).throw(OSError('disk')))
    result = service.transfer_cursor_cli_acp_session('SubRipper')
    assert result['status'] == 'failed'
    assert binding(hub) == ORIGINAL
    monkeypatch.setattr(hub.registry, '_save', original_save)


def test_rollback_returns_to_previous_session_without_replaying(setup):
    service, hub = setup.service, setup.hub
    service.transfer_cursor_cli_acp_session('SubRipper')
    assert binding(hub) == CREATED
    queue_before = list(hub._lanes['SubRipper'].queue)
    prompts_before = sum(1 for item in setup.calls if isinstance(item, tuple) and item[0] == 'prompt')
    result = service.rollback_cursor_acp_session('SubRipper')
    assert result['status'] == 'rolled_back'
    assert result['session_id'] == ORIGINAL
    assert binding(hub) == ORIGINAL
    assert hub._lanes['SubRipper'].queue == queue_before
    assert sum(1 for item in setup.calls if isinstance(item, tuple) and item[0] == 'prompt') == prompts_before
    assert service.rollback_cursor_acp_session('SubRipper')['status'] == 'already'


def test_previous_session_survives_restart(setup):
    service, hub = setup.service, setup.hub
    service.transfer_cursor_cli_acp_session('SubRipper')
    restored = MultiAgentHub(service.data_dir / 'multi_agent')
    assert restored.registry.get('SubRipper').acp_session_id == CREATED
    recovered = service.previous_cursor_acp_session('SubRipper')
    assert recovered == ORIGINAL


def test_unknown_or_non_acp_agent_is_refused(setup):
    service, hub = setup.service, setup.hub
    assert service.transfer_cursor_cli_acp_session('missing')['status'] == 'refused'
    hub.register(alias='Plain', repo=str(hub.registry.get('SubRipper').repo), executor='codex')
    assert service.transfer_cursor_cli_acp_session('Plain')['status'] == 'refused'
