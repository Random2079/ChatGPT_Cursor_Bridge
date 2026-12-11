"""Stage 4: Tasks dispatcher API — queue snapshot, cancel, max_parallel."""
from __future__ import annotations

import threading
import time

from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.mini_geometry import BASE_HEIGHT, EXPANDED_SIZE
from cli_dispatcher.multi_agent import MultiAgentHub


def task(alias, body, marker):
    return f'<<<CURSOR_TASK>>>\ntarget: {alias}\n{body} {marker}\n<<<END_CURSOR_TASK>>>'


def test_expanded_panel_grows_in_width_not_height():
    from cli_dispatcher.mini_geometry import BASE_WIDTH
    assert BASE_WIDTH == 450
    assert EXPANDED_SIZE[0] >= BASE_WIDTH + 100
    assert EXPANDED_SIZE[1] == BASE_HEIGHT == 680


def test_activity_snapshot_exposes_queue_current_and_parallel(tmp_path):
    hold = threading.Event()

    def deliver(item):
        hold.wait(timeout=2)
        return 'sent'

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=lambda: [], deliver=deliver,
                        probe_executor=lambda _: {'available': True})
    hub.register(alias='Codex', repo=str(tmp_path / 'a'), project_id='pa', executor='codex')
    first = hub.route(parse_addressed_command(task('Codex', 'Run', '1')), source_id='1')
    second = hub.route(parse_addressed_command(task('Codex', 'Wait', '2')), source_id='2')
    assert first['ok'] and second['ok']
    hub.process_ready(wait=False)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and not hub._lanes['Codex'].busy:
        time.sleep(0.02)
    snap = hub.activity_snapshot()
    assert snap['max_parallel'] == 2
    agent = next(row for row in snap['agents'] if row['alias'] == 'Codex')
    assert agent['busy'] is True
    assert agent['current_task_id'] == first['task_id']
    assert agent['current_started_at_ms'] > 0
    assert agent['queue_length'] == 1
    assert [row['task_id'] for row in agent['queue']] == [second['task_id']]
    assert agent['queue'][0]['title']
    hold.set()


def test_desktop_cancel_and_set_max_parallel(tmp_path):
    svc = DesktopService(tmp_path / 'state', [], lambda *_: None, '', is_fixture=True)
    hub = svc._multi_agent()
    hub.register(alias='Codex', repo=str(tmp_path / 'a'), project_id='pa', executor='codex')
    queued = hub.route(parse_addressed_command(task('Codex', 'Later', 'q')), source_id='q')
    assert queued['ok']
    assert svc.cancel_multi_agent_task(queued['task_id'])['cancelled'] is True
    assert hub._lanes['Codex'].queue == []
    assert svc.set_max_parallel(3)['max_parallel'] == 3
    assert hub.max_parallel == 3
    view = svc.automatic_cursor_view(refresh=False)
    assert view['multi_agents']['max_parallel'] == 3
