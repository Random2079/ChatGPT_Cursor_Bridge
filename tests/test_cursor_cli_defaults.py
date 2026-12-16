import json
import threading

import pytest

from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand

CHAT = 'a0000000-0000-4000-8000-000000000001'
SESSION = 'a0000000-0000-4000-8000-000000000002'


def route(hub, alias='CursorCLI', *, source='message', manual=False, **command):
    options = dict(manual_permit=object()) if manual else dict(gpt_binding='pin')
    agent = hub.registry.get(alias)
    return hub.route(ParsedCommand(target=alias, body='test', **command), source_id=source,
                     received_at_ms=agent.bound_at_ms + 1, **options)


def register_legacy(hub, folder):
    return hub.register(alias='CursorCLI', repo=str(folder), chat_id=CHAT, executor='cursor_cli',
                        project_id='Example', bound_at_ms=1)


def test_defaults_and_legacy_registry_upgrade(tmp_path):
    root = tmp_path / 'multi'
    hub = MultiAgentHub(root)
    record = register_legacy(hub, tmp_path)
    assert (record['cursor_mode'], record['cursor_model']) == ('agent', 'auto')
    config = root / 'agents.json'
    data = json.loads(config.read_text(encoding='utf-8'))
    row = data['agents']['CursorCLI']
    row.pop('cursor_mode')
    row.pop('cursor_model')
    config.write_text(json.dumps(data), encoding='utf-8')
    hub = MultiAgentHub(root)
    assert route(hub)['reason'] == 'cursor_acp_session_required'
    assert route(hub, mode='ask', source='explicit')['ok']
    queued, = hub._lanes['CursorCLI'].queue
    assert (queued.cursor_mode, queued.model, queued.acp_session) == ('ask', 'auto', None)


def test_manual_and_automatic_share_persisted_preferences_and_resume(tmp_path):
    root = tmp_path / 'multi'
    hub = MultiAgentHub(root)
    register_legacy(hub, tmp_path)
    hub.results.store(project_id='Example', chat_id=CHAT, task_id='done', alias='CursorCLI',
                      status='sent', session_id=SESSION, acp_diagnostics={'selected_model': 'auto'})
    hub = MultiAgentHub(root)
    assert route(hub, source='auto')['ok']
    service = DesktopService.__new__(DesktopService)
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service._multi_agent = lambda: hub
    hub.process_ready = lambda **_: None
    assert service.send_manual_agent_task('CursorCLI', 'manual task')['ok']
    for task in hub._lanes['CursorCLI'].queue:
        assert (task.cursor_mode, task.model, task.acp_session) == ('agent', 'auto', SESSION)

    hub.set_cursor_cli_preferences('CursorCLI', 'ask', 'saved')
    hub = MultiAgentHub(root)
    hub.process_ready = lambda **_: None
    assert route(hub, source='restored')['ok']
    assert service.send_manual_agent_task('CursorCLI', 'manual after restart')['ok']
    # RELEASE.2: per-agent queues became durable in 0cf5c3d, so the task queued
    # before the restart is restored from lanes_queue.json with the frozen
    # ('agent','auto') it was accepted with. Only NEW tasks pick up the new
    # preferences; queue order is preserved (restored first, then new).
    rows = [(row.cursor_mode, row.model) for row in hub._lanes['CursorCLI'].queue]
    assert rows[0] == ('agent', 'auto'), 'restored task keeps the mode it was queued with'
    assert rows[-1] == ('ask', 'saved'), 'new task uses the saved preferences'


def test_manual_agent_missing_session_explains_refusal(tmp_path):
    hub = MultiAgentHub(tmp_path / 'multi')
    register_legacy(hub, tmp_path)
    service = DesktopService.__new__(DesktopService)
    service.lock = threading.RLock()
    service.closed = service.is_fixture = service.busy = False
    service._multi_agent = lambda: hub
    with pytest.raises(ValueError, match='ACP'):
        service.send_manual_agent_task('CursorCLI', 'manual task')
    assert not hub._lanes['CursorCLI'].queue
