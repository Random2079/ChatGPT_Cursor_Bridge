"""Codex completion is three facts: terminal event, final answer, process exit."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from cli_dispatcher.codex_executor import CodexAutomaticExecutor
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.providers.codex_cli import CodexCliProvider


def _stdout(*events: dict) -> io.StringIO:
    return io.StringIO(''.join(json.dumps(event) + '\n' for event in events))


def _message(text: str, *, phase: str | None = None, completed: bool = True) -> dict:
    item = {'type': 'agent_message', 'id': 'item_0', 'text': text}
    if phase is not None:
        item['phase'] = phase
    return {'type': 'item.completed' if completed else 'item.updated', 'item': item}


def _run_provider(tmp_path: Path, events: list[dict], *, exit_at, exit_code=0,
                  stop_exit=None, should_stop=None):
    provider = CodexCliProvider(tmp_path)
    elapsed = 0.0
    proc = MagicMock(pid=12345, stdout=_stdout(*events), stderr=io.StringIO())
    proc.poll.return_value = None

    def wait_for_exit(timeout):
        nonlocal elapsed
        if exit_at is not None and exit_at <= elapsed + timeout:
            elapsed = exit_at
            return exit_code
        elapsed += timeout
        raise subprocess.TimeoutExpired('codex', timeout)

    proc.wait.side_effect = wait_for_exit

    def stop_proc():
        if stop_exit is not None:
            proc.wait.side_effect = lambda timeout: stop_exit

    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc),
        patch('cli_dispatcher.providers.codex_cli.time', SimpleNamespace(monotonic=lambda: elapsed)),
        patch.object(provider, 'stop', side_effect=stop_proc) as stop_mock,
    ):
        result = provider.send('test', session_id='existing', should_stop=should_stop)
    return result, stop_mock, proc


def test_late_exit_after_confirmed_turn_and_answer_is_ok(tmp_path: Path) -> None:
    """Cleanup delay must not turn a confirmed answer into uncertain."""
    result, stop_mock, _proc = _run_provider(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.completed'}],
        exit_at=6.0,
    )
    assert (result.outcome, result.text, result.session_id) == ('ok', 'saved answer', 'existing')
    assert result.exit_diagnostics['terminal_event'] == 'turn.completed'
    assert result.unconfirmed_pid is None
    stop_mock.assert_called_once()


def test_hung_process_after_confirmed_answer_keeps_ok_and_records_pid(tmp_path: Path) -> None:
    """Process completion stays a separate next-run guard, not a reason to drop the answer."""
    result, stop_mock, proc = _run_provider(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.completed'}],
        exit_at=None,
    )
    assert (result.outcome, result.text) == ('ok', 'saved answer')
    assert result.unconfirmed_pid == proc.pid
    stop_mock.assert_called()


def test_partial_text_without_terminal_event_is_not_success(tmp_path: Path) -> None:
    result, _stop, _proc = _run_provider(
        tmp_path,
        [_message('partial', completed=False)],
        exit_at=None,
    )
    assert result.outcome != 'ok'
    assert result.text == 'partial'


def test_terminal_event_without_final_answer_is_not_success(tmp_path: Path) -> None:
    result, _stop, _proc = _run_provider(
        tmp_path,
        [{'type': 'turn.completed'}],
        exit_at=6.0,
    )
    assert result.outcome != 'ok'
    assert result.text == ''


def test_commentary_phase_is_not_treated_as_final_answer(tmp_path: Path) -> None:
    """A quick process exit must not promote commentary to a delivered answer."""
    result, _stop, _proc = _run_provider(
        tmp_path,
        [_message('thinking out loud', phase='commentary'), {'type': 'turn.completed'}],
        exit_at=0.02,
    )
    assert result.outcome != 'ok'


def test_explicit_final_answer_phase_allows_ok_after_late_exit(tmp_path: Path) -> None:
    result, _stop, _proc = _run_provider(
        tmp_path,
        [_message('saved answer', phase='final_answer'), {'type': 'turn.completed'}],
        exit_at=6.0,
    )
    assert (result.outcome, result.text) == ('ok', 'saved answer')


def test_turn_failed_with_answer_text_is_not_success(tmp_path: Path) -> None:
    result, _stop, _proc = _run_provider(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.failed', 'message': 'boom'}],
        exit_at=0.02,
    )
    assert result.outcome != 'ok'


def test_stop_after_confirmed_answer_is_not_success(tmp_path: Path) -> None:
    result, _stop, _proc = _run_provider(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.completed'}],
        exit_at=0.02,
        should_stop=lambda: True,
    )
    assert result.outcome == 'stopped'


def test_natural_nonzero_exit_after_confirmed_turn_is_error(tmp_path: Path) -> None:
    result, stop_mock, _proc = _run_provider(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.completed'}],
        exit_at=0.02,
        exit_code=7,
    )
    assert result.outcome == 'error'
    stop_mock.assert_not_called()


def test_cleanup_exit_code_does_not_erase_confirmed_answer(tmp_path: Path) -> None:
    """A kill after a confirmed turn is cleanup, not a failed model result."""
    result, stop_mock, _proc = _run_provider(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.completed'}],
        exit_at=None,
        stop_exit=1,
    )
    assert (result.outcome, result.text) == ('ok', 'saved answer')
    stop_mock.assert_called()


def test_executor_sends_confirmed_answer_while_pid_unconfirmed(tmp_path: Path, monkeypatch) -> None:
    executor = CodexAutomaticExecutor(tmp_path / 'sessions.json')
    monkeypatch.setattr(executor, 'probe', lambda _task: {'available': True})
    monkeypatch.setattr(
        'cli_dispatcher.codex_executor.CodexCliProvider',
        lambda *args, **kwargs: SimpleNamespace(send=lambda *a, **k: TurnResult(
            text='saved answer', session_id='existing', outcome='ok',
            unconfirmed_pid=4242, exit_diagnostics={'terminal_event': 'turn.completed'},
        )),
    )
    task = SimpleNamespace(alias='Codex', repo=str(tmp_path), body='test')
    result = executor.run(task, should_stop=lambda: False)
    assert result['status'] == 'sent'
    assert result['text'] == 'saved answer'
    assert result['unconfirmed_pid'] == 4242


def test_unconfirmed_pid_blocks_next_codex_task_without_relaunch(tmp_path: Path, monkeypatch) -> None:
    executor = CodexAutomaticExecutor(tmp_path / 'sessions.json')
    monkeypatch.setattr(executor, 'probe', lambda _task: {'available': True})
    launches = []

    def send(*_args, **_kwargs):
        launches.append(1)
        return TurnResult(
            text='saved answer', session_id='existing', outcome='ok',
            unconfirmed_pid=4242, exit_diagnostics={'terminal_event': 'turn.completed'},
        )

    monkeypatch.setattr(
        'cli_dispatcher.codex_executor.CodexCliProvider',
        lambda *args, **kwargs: SimpleNamespace(send=send),
    )
    monkeypatch.setattr('bridge.send_journal.store._pid_alive', lambda pid: pid == 4242)
    task = SimpleNamespace(alias='Codex', repo=str(tmp_path), body='test')
    first = executor.run(task, should_stop=lambda: False)
    second = executor.run(task, should_stop=lambda: False)
    assert first['status'] == 'sent'
    assert second == dict(status='unavailable', detail='codex_previous_process_alive')
    assert launches == [1]


def test_executor_does_not_send_unconfirmed_partial_without_ok(tmp_path: Path, monkeypatch) -> None:
    executor = CodexAutomaticExecutor(tmp_path / 'sessions.json')
    monkeypatch.setattr(executor, 'probe', lambda _task: {'available': True})
    monkeypatch.setattr(
        'cli_dispatcher.codex_executor.CodexCliProvider',
        lambda *args, **kwargs: SimpleNamespace(send=lambda *a, **k: TurnResult(
            text='partial', session_id='existing', outcome='uncertain',
            error='Codex did not exit after the turn ended or stdout closed.',
        )),
    )
    task = SimpleNamespace(alias='Codex', repo=str(tmp_path), body='test')
    result = executor.run(task, should_stop=lambda: False)
    assert result['status'] == 'uncertain'
    assert result['text'] == 'partial'


def test_normal_exit_after_confirmed_turn_is_ok(tmp_path: Path) -> None:
    result, stop_mock, _proc = _run_provider(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.completed'}],
        exit_at=0.02,
    )
    assert (result.outcome, result.text, result.exit_code) == ('ok', 'saved answer', 0)
    assert result.unconfirmed_pid is None
    stop_mock.assert_not_called()


def test_stop_during_delayed_cleanup_is_not_success(tmp_path: Path) -> None:
    """STOP after a confirmed answer must win over delayed process exit."""
    stop = {'now': False}
    provider = CodexCliProvider(tmp_path)
    elapsed = 0.0
    events = [_message('saved answer'), {'type': 'turn.completed'}]
    proc = MagicMock(pid=12345, stdout=_stdout(*events), stderr=io.StringIO())
    proc.poll.return_value = None

    def wait_for_exit(timeout):
        nonlocal elapsed
        stop['now'] = True
        elapsed += timeout
        raise subprocess.TimeoutExpired('codex', timeout)

    proc.wait.side_effect = wait_for_exit
    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc),
        patch('cli_dispatcher.providers.codex_cli.time', SimpleNamespace(monotonic=lambda: elapsed)),
        patch.object(provider, 'stop'),
    ):
        result = provider.send('test', session_id='existing', should_stop=lambda: stop['now'])
    assert result.outcome == 'stopped'
    assert result.stopped is True


class _CrashStdout:
    def __init__(self, events: list[dict], error: Exception) -> None:
        self._events = events
        self._error = error

    def __iter__(self):
        for event in self._events:
            yield json.dumps(event) + '\n'
        raise self._error


def _run_crash(tmp_path: Path, events: list[dict], *, error=None, exit_at=None, exit_code=1):
    provider = CodexCliProvider(tmp_path)
    elapsed = 0.0
    stdout = _CrashStdout(events, error or ConnectionResetError('pipe closed'))
    proc = MagicMock(pid=12345, stdout=stdout, stderr=io.StringIO())
    proc.poll.return_value = None

    def wait_for_exit(timeout):
        nonlocal elapsed
        if exit_at is not None and exit_at <= elapsed + timeout:
            elapsed = exit_at
            return exit_code
        elapsed += timeout
        raise subprocess.TimeoutExpired('codex', timeout)

    proc.wait.side_effect = wait_for_exit
    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc),
        patch('cli_dispatcher.providers.codex_cli.time', SimpleNamespace(monotonic=lambda: elapsed)),
        patch.object(provider, 'stop'),
    ):
        return provider.send('test', session_id='existing')


def test_pipe_crash_before_confirmation_is_not_success(tmp_path: Path) -> None:
    result = _run_crash(
        tmp_path,
        [_message('partial', completed=False)],
        exit_at=None,
    )
    assert result.outcome != 'ok'


def test_pipe_crash_after_confirmed_answer_keeps_answer(tmp_path: Path) -> None:
    """A broken pipe after a confirmed turn is process failure, not answer loss."""
    result = _run_crash(
        tmp_path,
        [_message('saved answer'), {'type': 'turn.completed'}],
        exit_at=None,
    )
    assert (result.outcome, result.text) == ('ok', 'saved answer')
    assert result.unconfirmed_pid == 12345


def test_crash_exit_without_terminal_event_is_not_success(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path)
    proc = MagicMock(pid=12345, stdout=_stdout(_message('partial', completed=False)), stderr=io.StringIO('boom'))
    proc.poll.return_value = 1
    proc.wait.return_value = 1
    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc),
        patch.object(provider, 'stop') as stop_mock,
    ):
        result = provider.send('test', session_id='existing')
    assert result.outcome != 'ok'
    stop_mock.assert_not_called()


def test_executor_does_not_send_disconnect_without_ok(tmp_path: Path, monkeypatch) -> None:
    executor = CodexAutomaticExecutor(tmp_path / 'sessions.json')
    monkeypatch.setattr(executor, 'probe', lambda _task: {'available': True})
    monkeypatch.setattr(
        'cli_dispatcher.codex_executor.CodexCliProvider',
        lambda *args, **kwargs: SimpleNamespace(send=lambda *a, **k: TurnResult(
            text='saved answer', session_id='existing', outcome='disconnect',
            error='Connection broken.',
        )),
    )
    task = SimpleNamespace(alias='Codex', repo=str(tmp_path), body='test')
    result = executor.run(task, should_stop=lambda: False)
    assert result['status'] != 'sent'


def test_return_queue_does_not_duplicate_same_codex_answer(tmp_path: Path) -> None:
    from cli_dispatcher.gpt_return import GptReturnQueue

    queue = GptReturnQueue(tmp_path / 'gpt_return')
    first = queue.record_completed_answer(
        project_id='Bridge', chat_id='chat-1', task_id='task-1',
        alias='Codex', gpt_binding='bind-1', text='saved answer',
    )
    second = queue.record_completed_answer(
        project_id='Bridge', chat_id='chat-1', task_id='task-1',
        alias='Codex', gpt_binding='bind-1', text='saved answer',
    )
    assert first.get('status') in ('pending', 'queued', None) or first.get('digest')
    assert second.get('duplicate') or second.get('status') == 'duplicate_sent'
    items = queue.snapshot()['items']
    assert len([row for row in items if row.get('task_id') == 'task-1']) == 1
