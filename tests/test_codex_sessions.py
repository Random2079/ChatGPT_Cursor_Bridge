import json
import os
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from cli_dispatcher import codex_catalog, codex_executor
from cli_dispatcher.codex_executor import CodexAutomaticExecutor
from cli_dispatcher.providers.base import TurnResult


SESSION_ID = '01a20000-0000-7000-8000-000000000001'
OTHER_ID = '01a20000-0000-7000-8000-000000000002'


def test_codex_budget_is_persistent_and_each_task_keeps_its_selected_value(tmp_path, monkeypatch):
    from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand

    hub = MultiAgentHub(tmp_path/'hub')
    hub.register(alias='Codex', repo=str(tmp_path), executor='codex')
    hub.register(alias='Codex2', repo=str(tmp_path), executor='codex')
    first = ParsedCommand(target='Codex', body='first')
    second = ParsedCommand(target='Codex2', body='second')
    hub.set_codex_budget('Codex', 1800)
    hub.route(second, source_id='two')
    hub.route(first, source_id='one')
    assert hub._lanes['Codex2'].take().budget_s == 0
    task = hub._lanes['Codex'].take()
    assert task.budget_s == 1800
    hub.set_codex_budget('Codex', 1200)
    assert hub.route(first, source_id='one')['result'] == 'duplicate'
    assert task.budget_s == 1800
    assert hub.activity_snapshot()['agents'][0]['budget_s'] == 1200
    executor = CodexAutomaticExecutor(tmp_path/'sessions.json')
    monkeypatch.setattr(executor, 'probe', lambda _: {'available': True})
    budgets = []

    def provider(*args, timeout, **kwargs):
        budgets.append(timeout)
        def send(*args, on_budget_warning, **kwargs):
            on_budget_warning()
            return TurnResult(text='partial', outcome='uncertain', error='budget',
                              exit_diagnostics={'cleanup_started_ms': 1800000})
        return SimpleNamespace(send=send)

    monkeypatch.setattr(codex_executor, 'CodexCliProvider', provider)
    result = executor.run(task, should_stop=lambda: False)
    assert result['text'] == 'partial'
    assert result['codex_exit_diagnostics'] == {'cleanup_started_ms': 1800000}
    assert budgets == [1800] and hub.activity_snapshot()['agents'][0]['budget_warning']
    lane = hub._lanes['Codex']
    lane.finish(False, 'budget')
    assert hub.route(first, source_id='three')['ok']
    assert lane.take().budget_s == 1200
    hub.stop_all()
    assert hub.activity_snapshot()['agents'][0]['budget_s'] == 1200
    restarted = MultiAgentHub(tmp_path/'hub')
    assert restarted.registry.get('Codex2').budget_s == 0
    assert restarted.route(first, source_id='after restart')['ok']
    assert restarted._lanes['Codex'].take().budget_s == 1200


def test_custom_execution_limits_survive_restart_for_both_cursor_transports(tmp_path):
    from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand

    hub = MultiAgentHub(tmp_path/'hub')
    assert hub.registry.cursor_acp_budget_s == 0
    hub.register(alias='CursorCLI', repo=str(tmp_path), chat_id=SESSION_ID, executor='cursor_cli', bound_at_ms=1)
    hub.register(alias='CursorACP', repo=str(tmp_path), chat_id=OTHER_ID, executor='cursor_cli',
                 cursor_acp=True, bound_at_ms=1)
    hub.register(alias='Codex', repo=str(tmp_path), executor='codex')
    hub.set_cursor_acp_budget(7201)
    hub.set_codex_budget('Codex', 987)
    hub = MultiAgentHub(tmp_path/'hub')
    assert hub.registry.cursor_acp_budget_s == 7201
    assert hub.registry.get('Codex').budget_s == 987
    for alias in ('CursorCLI', 'CursorACP'):
        assert hub.route(ParsedCommand(target=alias, body='test', mode='ask'), source_id='one',
                         received_at_ms=2)['ok']
        assert hub._lanes[alias].take().budget_s == 7201
    hub.set_cursor_acp_budget(0)
    hub.set_codex_budget('Codex', 0)
    hub = MultiAgentHub(tmp_path/'hub')
    assert hub.registry.cursor_acp_budget_s == hub.registry.get('Codex').budget_s == 0


def test_existing_session_is_preserved_when_creating_and_switching(tmp_path, monkeypatch):
    path = tmp_path / 'sessions.json'
    executor = CodexAutomaticExecutor(path)
    key = executor._session_key('Codex', str(tmp_path))
    path.write_text(json.dumps({key: SESSION_ID}), encoding='utf-8')

    def read(session_id, repo):
        if session_id not in (SESSION_ID, OTHER_ID):
            raise codex_catalog.CatalogError('Сессия не найдена')
        return dict(id=session_id)

    monkeypatch.setattr(codex_executor, 'read_session', read)
    assert executor.session_view('Codex', str(tmp_path)) == {
        'active': SESSION_ID, 'known': [SESSION_ID]}
    executor.select_session('Codex', str(tmp_path), '')
    assert executor.session_view('Codex', str(tmp_path))['known'] == [SESSION_ID]
    executor.select_session('Codex', str(tmp_path), OTHER_ID)
    restarted = CodexAutomaticExecutor(path)
    assert restarted.session_view('Codex', str(tmp_path)) == {
        'active': OTHER_ID, 'known': [SESSION_ID, OTHER_ID]}
    assert executor.select_session('Codex', str(tmp_path), SESSION_ID)['active'] == SESSION_ID
    with pytest.raises(ValueError):
        executor.select_session('Codex', str(tmp_path), 'unknown-session')
    assert executor.session_view('Codex', str(tmp_path))['active'] == SESSION_ID


def test_catalog_search_jf_and_writer_lock(tmp_path, monkeypatch):
    project = tmp_path / 'Search_JF'
    project.mkdir()
    lock_dir = tmp_path / 'thread-writer-locks'
    lock_dir.mkdir()
    lockfile = lock_dir / (SESSION_ID + '.lock')
    lockfile.touch()
    calls = []
    thread = dict(id=SESSION_ID, name='Search JF', cwd=str(project),
                  path=str(tmp_path / 'rollout.jsonl'), updatedAt=1795892309)

    @contextmanager
    def server(*args, **kwargs):
        def request(method, **params):
            calls.append((method, params))
            if method == 'thread/read':
                return dict(thread=thread)
            if params['cursor'] is None:
                return dict(data=[], nextCursor='page-two')
            return dict(data=[thread], nextCursor=None)
        yield request, dict(codexHome=str(tmp_path))

    monkeypatch.setattr(codex_catalog, 'find_codex_exe', lambda: 'codex')
    monkeypatch.setattr(codex_catalog, 'app_server', server)
    row = codex_catalog.list_sessions(str(project))[0]
    assert row == dict(id=SESSION_ID, title='Search JF', cwd=str(project),
                       updated_at=1795892309, writer='free', project_matches=True)
    assert calls[1][1]['cursor'] == 'page-two'
    assert 'exec' in calls[0][1]['sourceKinds']
    executor = CodexAutomaticExecutor(tmp_path / 'bridge.json')
    with pytest.raises(ValueError, match='не совпадает'):
        executor.select_session('Codex', str(tmp_path), SESSION_ID)
    with lockfile.open('r+b') as held:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert codex_catalog.list_sessions(str(project))[0]['writer'] == 'busy'
        with pytest.raises(ValueError, match='занята'):
            executor.select_session('Codex-Search_JF', str(project), SESSION_ID)
    executor.select_session('Codex-Search_JF', str(project), SESSION_ID)
    assert CodexAutomaticExecutor(executor.path).session_view(
        'Codex-Search_JF', str(project))['active'] == SESSION_ID
    assert calls[-1] == ('thread/read', dict(threadId=SESSION_ID, includeTurns=False))


def test_resume_refuses_writer_conflict_without_retry_or_switch(tmp_path, monkeypatch):
    executor = CodexAutomaticExecutor(tmp_path / 'bridge.json')
    executor._save_session('Codex', str(tmp_path), SESSION_ID)
    monkeypatch.setattr(executor, 'probe', lambda task: {'available': True})
    task = SimpleNamespace(alias='Codex', repo=str(tmp_path), body='test')
    calls = []

    def unavailable(*args):
        raise codex_catalog.CatalogError('Сессия занята')

    def send(prompt, **kwargs):
        calls.append(kwargs['session_id'])
        return TurnResult(text='', error='thread already has an active writer', outcome='error')

    monkeypatch.setattr(codex_executor, 'CodexCliProvider', lambda *args, **kw: SimpleNamespace(send=send))
    monkeypatch.setattr(codex_executor, 'read_session', unavailable)
    assert executor.run(task, should_stop=lambda: False)['status'] == 'unavailable'
    assert calls == []
    monkeypatch.setattr(codex_executor, 'read_session', lambda session_id, repo: dict(id=session_id))
    assert executor.run(task, should_stop=lambda: False)['detail'] == 'codex_active_writer'
    assert calls == [SESSION_ID]
    assert executor.session_view(task.alias, task.repo)['active'] == SESSION_ID


def test_create_named_thread_discover_switch_and_resume_after_restart(tmp_path, monkeypatch):
    workspace = tmp_path / 'project'
    workspace.mkdir()
    (tmp_path / 'thread-writer-locks').mkdir()
    threads = {}
    calls = []

    @contextmanager
    def server(*args, **kwargs):
        def request(method, **params):
            calls.append(method)
            if method == 'thread/start':
                assert params == dict(cwd=str(workspace), ephemeral=False)
                sid = (SESSION_ID, OTHER_ID)[len(threads)]
                threads[sid] = dict(id=sid, cwd=str(workspace), path=str(tmp_path / (sid + '.jsonl')))
                return dict(thread=threads[sid])
            if method == 'thread/name/set':
                threads[params['threadId']]['name'] = params['name']
                return {}
            if method == 'thread/list':
                return dict(data=[threads[SESSION_ID]])  # Codex can omit a thread before its first turn.
            assert method == 'thread/read'
            return dict(thread=threads[params['threadId']])
        yield request, dict(codexHome=str(tmp_path))

    monkeypatch.setattr(codex_catalog, 'app_server', server)
    existing = codex_catalog.create_session(workspace, 'Existing')
    created = codex_catalog.create_session(workspace, 'New project chat')
    assert [row['title'] for row in codex_catalog.list_sessions(str(workspace), known=[created])] == [
        'Existing', 'New project chat']
    path = tmp_path / 'selected.json'
    executor = CodexAutomaticExecutor(path)
    for sid in (existing, created):
        executor.select_session('Codex', str(workspace), sid)
    executor = CodexAutomaticExecutor(path)
    monkeypatch.setattr(executor, 'probe', lambda task: {'available': True})
    task = SimpleNamespace(alias='Codex', repo=str(workspace), body='test')
    launched = []

    def send(prompt, **kwargs):
        launched.append((kwargs['session_id'], kwargs['workspace']))
        return TurnResult(text='answer', session_id=created, outcome='ok')

    monkeypatch.setattr(codex_executor, 'CodexCliProvider', lambda *args, **kw: SimpleNamespace(send=send))
    assert executor.run(task, should_stop=lambda: False)['status'] == 'sent'
    assert launched == [(created, workspace)]
    assert calls.count('thread/start') == 2 and 'turn/start' not in calls
    assert executor.session_view(task.alias, task.repo) == dict(active=created, known=[existing, created])
