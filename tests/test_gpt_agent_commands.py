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
