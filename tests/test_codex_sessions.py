import json

import pytest

from cli_dispatcher.codex_executor import CodexAutomaticExecutor


def test_existing_session_is_preserved_when_creating_and_switching(tmp_path):
    path = tmp_path / 'sessions.json'
    executor = CodexAutomaticExecutor(path)
    key = executor._session_key('Codex', str(tmp_path))
    path.write_text(json.dumps({key: 'original-session'}), encoding='utf-8')

    assert executor.session_view('Codex', str(tmp_path)) == {
        'active': 'original-session', 'known': ['original-session']}
    executor.select_session('Codex', str(tmp_path), '')
    assert executor.session_view('Codex', str(tmp_path))['known'] == ['original-session']
    executor._save_session('Codex', str(tmp_path), 'new-session')
    assert executor.select_session('Codex', str(tmp_path), 'original-session')['active'] == 'original-session'
    assert executor.session_view('Codex', str(tmp_path))['known'] == ['original-session', 'new-session']
    with pytest.raises(ValueError):
        executor.select_session('Codex', str(tmp_path), 'unknown-session')
    assert executor.session_view('Codex', str(tmp_path))['active'] == 'original-session'
