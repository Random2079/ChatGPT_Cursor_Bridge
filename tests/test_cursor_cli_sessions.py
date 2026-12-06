"""Official Cursor CLI/ACP session catalog and fail-closed resume helpers."""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from cli_dispatcher.cursor_cli_sessions import (
    CursorCliSessionStore,
    list_cli_sessions,
    require_resume_session_id,
)
from cli_dispatcher import cursor_cli_sessions
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import CURSOR_CLI_ALIAS, MultiAgentHub, ParsedCommand
from cli_dispatcher.providers import cursor_cli


SID = '019e9d8b-9b1d-4234-b0c6-7a3204ee376c'
SID2 = '30c95040-4238-4d46-8081-353b82e3db3a'


def _write_meta(root: Path, session_id: str, *, cwd: str, has_conversation=True, updated=100):
    folder = root / 'hash' / session_id
    folder.mkdir(parents=True)
    (folder / 'meta.json').write_text(json.dumps(dict(
        schemaVersion=1,
        createdAtMs=updated - 1,
        updatedAtMs=updated,
        hasConversation=has_conversation,
        cwd=cwd,
    )), encoding='utf-8')


def test_list_cli_sessions_reads_meta(tmp_path):
    _write_meta(tmp_path, SID, cwd=str(tmp_path / 'proj-a'), updated=200)
    _write_meta(tmp_path, SID2, cwd=str(tmp_path / 'proj-b'), has_conversation=False, updated=50)
    rows = list_cli_sessions(root=tmp_path)
    assert [row['session_id'] for row in rows] == [SID, SID2]
    assert rows[0]['source'] == 'cli-acp'
    assert rows[0]['available'] is True and rows[0]['selectable'] is True
    assert rows[1]['available'] is False
    assert rows[1]['unavailable_reason'] == 'no_conversation'


def test_store_persists_and_refuses_missing(tmp_path):
    _write_meta(tmp_path, SID, cwd=str(tmp_path / 'proj'), updated=10)
    store = CursorCliSessionStore(tmp_path / 'selected.json')
    view = store.select(SID, rows=list_cli_sessions(root=tmp_path))
    assert view['selected_session_id'] == SID
    assert view['available'] is True
    again = CursorCliSessionStore(tmp_path / 'selected.json')
    assert again.session_id == SID
    with pytest.raises(ValueError, match='недоступна'):
        store.select(SID2, rows=list_cli_sessions(root=tmp_path))


def test_unexpected_timestamp_does_not_hide_other_sessions(tmp_path):
    _write_meta(tmp_path, SID, cwd=str(tmp_path), updated=100)
    _write_meta(tmp_path, SID2, cwd=str(tmp_path), updated=200)
    meta = tmp_path / 'hash' / SID / 'meta.json'
    data = json.loads(meta.read_text(encoding='utf-8'))
    data.update(createdAtMs='unknown', updatedAtMs={})
    meta.write_text(json.dumps(data), encoding='utf-8')
    rows = list_cli_sessions(root=tmp_path)
    assert [row['session_id'] for row in rows] == [SID2, SID]
    assert rows[1]['updated_at_ms'] == 0


def test_require_resume_fail_closed():
    assert require_resume_session_id(SID) == SID
    assert require_resume_session_id('sess-1') == 'sess-1'
    with pytest.raises(ValueError, match='--resume'):
        require_resume_session_id('')
    with pytest.raises(ValueError, match='--resume'):
        require_resume_session_id('bad id with spaces')


def test_saved_missing_row_is_unavailable(tmp_path):
    store = CursorCliSessionStore(tmp_path / 'selected.json')
    store.session_id = SID
    store.title = 'gone'
    store._save()
    view = store.view(rows=[])
    assert view['available'] is False
    assert view['unavailable_reason'] == 'saved_missing'
    assert view['sessions'][0]['session_id'] == SID


def test_new_cursor_cli_session_persists_switches_and_uses_exact_resume_project(tmp_path, monkeypatch):
    old_project = tmp_path / 'old'
    new_project = tmp_path / 'new'
    old_project.mkdir()
    new_project.mkdir()
    root = tmp_path / 'chats'
    _write_meta(root, SID, cwd=str(old_project))
    monkeypatch.setattr(cursor_cli_sessions, 'default_chats_root', lambda: root)
    monkeypatch.setattr(cursor_cli_sessions, 'create_cli_session',
                        lambda project: SID2 if project == new_project else pytest.fail('wrong project'))
    monkeypatch.setattr(cursor_cli, 'find_agent_cmd', lambda: ['agent.exe'])

    def open_service():
        service = DesktopService.__new__(DesktopService)
        service.data_dir = tmp_path / 'bridge'
        service.projects = {'old': old_project, 'new': new_project}
        service.lock = threading.RLock()
        service.busy = False
        hub = MultiAgentHub(service.data_dir / 'multi_agent')
        service._multi_agent = lambda: hub
        service.automatic_cursor_view = lambda **kwargs: service._attach_cursor_catalog({})
        return service, hub

    service, hub = open_service()
    service.select_cursor_cli_session(SID)
    with pytest.raises(ValueError, match='Выберите доступный проект'):
        service.create_cursor_cli_session('unknown')
    view = service.create_cursor_cli_session('new')['cursor_cli_sessions']
    assert view['selected_session_id'] == SID2
    assert view['selected']['cwd'] == str(new_project)
    assert not list_cli_sessions(session_id_filter=SID2)
    service, hub = open_service()
    assert service._cursor_cli_store().session_id == SID2
    assert service._probe_cursor_cli_task(hub.registry.get(CURSOR_CLI_ALIAS))['available']
    service.select_cursor_cli_session(SID)
    service.select_cursor_cli_session(SID2)
    agent = hub.registry.get(CURSOR_CLI_ALIAS)
    assert (agent.chat_id, agent.repo) == (SID2, str(new_project))
    assert hub.route(ParsedCommand(body='task', target=CURSOR_CLI_ALIAS, model='auto', mode='ask'), source_id='test',
                     received_at_ms=agent.bound_at_ms + 1)['result'] == 'queued'
    with pytest.raises(ValueError, match='занят'):
        service.select_cursor_cli_session(SID)

    _write_meta(root, SID2, cwd=str(new_project))
    assert service._probe_cursor_cli_task(agent)['available']
    assert SID2 not in json.loads(service._cursor_cli_store().path.read_text(encoding='utf-8'))['created']
