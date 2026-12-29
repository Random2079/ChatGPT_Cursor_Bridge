"""UI-facing backend for the ACP session transfer card."""
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub

ORIGINAL = 'a0000000-0000-4000-8000-000000000066'
CREATED = 'a0000000-0000-4000-8000-000000000099'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'

HANDOFF = """# Handoff · Bridge

## Цель проекта и основные требования владельца
- Цель проекта: транспорт и диспетчер.

## Текущее состояние и этап разработки
- По документации: M9.11

## Ограничения и запреты владельца
- Без commit и push.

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
    gpt_return_auth.reset_process_state()
    hub = MultiAgentHub(tmp_path / 'state' / 'multi_agent')
    service = DesktopService.__new__(DesktopService)
    service.data_dir = tmp_path / 'state'
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service._multi_agent = lambda: hub
    service._multi_agent_hub = hub
    service.events = SimpleNamespace(append=lambda *args, **kwargs: None)
    service.automatic_cursor_view = lambda **_: {}
    service.cursor_acp_model_catalog = lambda: {'models': [{'id': MODEL}]}
    service.multi_agent_handoff = lambda project_id, notes='': dict(
        handoff=HANDOFF, unfinished_ids=[], sources=[{'ref': 'D6', 'available': True}],
        incomplete=False, notes=notes, project_id=project_id)
    service._extension_config = lambda: tmp_path / 'config.json'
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
    yield SimpleNamespace(service=service, hub=hub, calls=calls, hook=control_box, root=tmp_path)
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()


def binding(hub, alias='SubRipper'):
    return hub.registry.get(alias).acp_session_id


def test_stale_expected_session_is_rejected(setup):
    service, hub = setup.service, setup.hub
    result = service.transfer_cursor_cli_acp_session(
        'SubRipper', expected_session_id='a0000000-0000-4000-8000-0000000000ff')
    assert result['status'] == 'refused'
    assert 'устарел' in result['reason'].lower()
    assert setup.calls == []
    assert binding(hub) == ORIGINAL


def test_matching_expected_session_allows_transfer(setup):
    service, hub = setup.service, setup.hub
    result = service.transfer_cursor_cli_acp_session('SubRipper', expected_session_id=ORIGINAL)
    assert result['status'] == 'activated'
    assert binding(hub) == CREATED


def test_expected_session_changed_mid_flight_aborts(setup):
    service, hub = setup.service, setup.hub

    def hook():
        hub.registry.bind_acp_session('SubRipper', hub.registry.get('SubRipper').chat_id,
                                      'a0000000-0000-4000-8000-0000000000aa', replace_session=ORIGINAL)

    setup.hook['hook'] = hook
    result = service.transfer_cursor_cli_acp_session('SubRipper', expected_session_id=ORIGINAL)
    assert result['status'] == 'failed'
    assert binding(hub) == 'a0000000-0000-4000-8000-0000000000aa'


def test_rollback_rejects_stale_expected_session(setup):
    service, hub = setup.service, setup.hub
    service.transfer_cursor_cli_acp_session('SubRipper')
    assert binding(hub) == CREATED
    result = service.rollback_cursor_acp_session(
        'SubRipper', expected_session_id='a0000000-0000-4000-8000-0000000000ff')
    assert result['status'] == 'refused'
    assert binding(hub) == CREATED
    assert service.rollback_cursor_acp_session('SubRipper', expected_session_id=CREATED)['status'] == 'rolled_back'
    assert binding(hub) == ORIGINAL


def test_context_rows_expose_transfer_metadata(setup, monkeypatch):
    service, hub = setup.service, setup.hub
    agent = hub.registry.get('SubRipper')
    service._context_usage = SimpleNamespace(get=lambda key: None)
    service.sandbox_root = None
    service.catalog = SimpleNamespace(binding_for=lambda path: SimpleNamespace(source_origin=''))
    monkeypatch.setattr(service, '_context_registered_projects', lambda rows: {'SubRipper': agent.repo})
    rows = service._context_session_rows([agent], {}, None, None)
    row = next(item for item in rows if item['session_id'] == ORIGINAL)
    assert row['model'] == MODEL and row['mode'] == 'agent'
    assert row['transfer_available'] is True
    assert row['transfer_state'] == 'idle'
    assert row['previous_session_id'] == ''
    assert row['rollback_available'] is False
    hub.begin_transfer('SubRipper', 'op')
    try:
        rows = service._context_session_rows([agent], {}, None, None)
        assert next(item for item in rows if item['session_id'] == ORIGINAL)['transfer_available'] is False
    finally:
        hub.end_transfer('SubRipper')


def test_ui_transfer_captures_binding_and_queues_notice(setup, monkeypatch):
    service = setup.service
    (setup.root / 'config.json').write_text('{"binding_id":"bind-a","pin":"pin-a"}', encoding='utf-8')
    sent = []
    monkeypatch.setattr(service, '_note_gpt_return_expects', lambda reports, **kw: sent.extend(reports))
    gpt_return_auth.arm_on()
    result = service.transfer_from_ui('SubRipper', expected_session_id=ORIGINAL)
    assert result['status'] == 'activated'
    assert result['return_delivery'] == 'queued'
    assert len(sent) == 1
    assert 'BRIDGE_ACP_TRANSFER' in sent[0]['task']['text']


def test_ui_transfer_without_binding_keeps_local_result(setup, monkeypatch):
    service = setup.service
    (setup.root / 'config.json').write_text('{"pin":"pin-a"}', encoding='utf-8')
    sent = []
    monkeypatch.setattr(service, '_note_gpt_return_expects', lambda reports, **kw: sent.extend(reports))
    gpt_return_auth.arm_on()
    result = service.transfer_from_ui('SubRipper')
    assert result['status'] == 'activated'
    assert result['return_delivery'] == 'no_binding'
    assert sent == []


def test_ui_transfer_skips_notice_when_binding_changed(setup, monkeypatch):
    service = setup.service
    path = setup.root / 'config.json'
    path.write_text('{"binding_id":"bind-a","pin":"pin-a"}', encoding='utf-8')
    sent = []
    monkeypatch.setattr(service, '_note_gpt_return_expects', lambda reports, **kw: sent.extend(reports))
    gpt_return_auth.arm_on()

    def hook():
        path.write_text('{"binding_id":"bind-b","pin":"pin-b"}', encoding='utf-8')

    setup.hook['hook'] = hook
    result = service.transfer_from_ui('SubRipper')
    assert result['status'] == 'activated'
    assert result['return_delivery'] == 'binding_changed'
    assert sent == []


def test_ui_transfer_skips_notice_when_auto_return_disarmed(setup, monkeypatch):
    service = setup.service
    (setup.root / 'config.json').write_text('{"binding_id":"bind-a","pin":"pin-a"}', encoding='utf-8')
    sent = []
    monkeypatch.setattr(service, '_note_gpt_return_expects', lambda reports, **kw: sent.extend(reports))
    gpt_return_auth.stop()
    result = service.transfer_from_ui('SubRipper')
    assert result['status'] == 'activated'
    assert result['return_delivery'] == 'auto_return_off'
    assert sent == []


def test_ui_transfer_returns_refusal_reason_for_unsupported_agent(setup):
    service, hub = setup.service, setup.hub
    hub.register(alias='Plain', repo=hub.registry.get('SubRipper').repo, executor='codex')
    result = service.transfer_from_ui('Plain')
    assert result['status'] == 'refused'
    assert 'CursorCLI' in result['reason']
    assert result.get('new_session_id', '') == ''
