"""Offline: model detection + stalled stream / no auto-retry."""

from __future__ import annotations

import io
import json
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from cli_dispatcher.model_info import (
    UNKNOWN,
    extract_model_from_event,
    read_codex_config_model,
    resolve_display_model,
)
from cli_dispatcher.model_prefs import ModelPrefs
from cli_dispatcher.providers.codex_cli import CodexCliProvider
from cli_dispatcher.providers.cursor_cli import CursorCliProvider
from cli_dispatcher.stream_watch import StreamStall, iter_stdout_lines


@pytest.fixture(autouse=True)
def _fake_cursor_process_is_not_a_submit(monkeypatch):
    """Stream parsing uses a fake process. Host refusal is covered in test_host_send_gate."""
    monkeypatch.setattr("bridge.host_send_gate.assert_granted_submit", lambda payload: None)


def test_read_codex_config_model(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        'notify = ["x"]\nmodel = "gpt-6.1-sol"\nmodel_reasoning_effort = "medium"\n[desktop]\n',
        encoding="utf-8",
    )
    assert read_codex_config_model(cfg) == "gpt-6.1-sol"


def test_read_codex_config_missing(tmp_path: Path) -> None:
    assert read_codex_config_model(tmp_path / "nope.toml") is None


def test_resolve_display_unknown_when_empty() -> None:
    # Avoid reading real ~/.codex — unknown provider + no hints
    assert resolve_display_model(provider="Other", event_model=None, config_model=None) == UNKNOWN
    assert resolve_display_model(provider="Codex", event_model="x", config_model=None) == "x"
    assert resolve_display_model(provider="Codex", event_model=None, config_model="y") == "y"


def test_extract_model_from_event() -> None:
    assert extract_model_from_event({"model": "composer-2.5"}) == "composer-2.5"
    assert extract_model_from_event({"type": "x"}) is None
    assert extract_model_from_event({"item": {"model_id": "gpt-5.2"}}) == "gpt-5.2"


def test_iter_stdout_stall() -> None:
    # Empty stream that never closes — reader blocks; we use a custom file-like
    class SlowStdout(io.StringIO):
        def __iter__(self):  # type: ignore[override]
            time.sleep(5)
            return iter(())

    # Better: queue that never gets lines
    class HangStdout:
        def __iter__(self):
            while True:
                time.sleep(10)
                yield ""

    # Use a pipe-like: generator that never yields via thread sleep
    buf = io.StringIO()

    def gen():
        time.sleep(10)
        return
        yield  # pragma: no cover

    # Simpler unit: mock get timeout by feeding nothing
    class FakeOut:
        def __iter__(self):
            # block forever unless thread killed — use Event wait
            threading.Event().wait(timeout=30)
            return
            yield  # pragma: no cover

    raised = False
    try:
        list(iter_stdout_lines(FakeOut(), idle_timeout=0.3))  # type: ignore[arg-type]
    except StreamStall as e:
        raised = True
        assert e.idle_timeout == 0.3
    assert raised


def test_codex_stop_interrupts_silent_stdout_without_waiting_for_idle_timeout(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path, idle_timeout=10.0)
    stopped = threading.Event()

    class SilentOutput:
        def __iter__(self):
            threading.Event().wait(timeout=3)
            return
            yield

    proc = MagicMock()
    proc.stdout = SilentOutput()
    proc.stderr.read.return_value = ''
    proc.wait.return_value = 0
    timer = threading.Timer(.05, stopped.set)
    with (patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('C:/fake/codex.exe')),
          patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc),
          patch.object(provider, 'stop') as stop_proc):
        timer.start()
        started = time.monotonic()
        result = provider.send('test', session_id='existing', should_stop=stopped.is_set)
        timer.join()
    assert time.monotonic() - started < 2
    assert result.stopped is True and result.session_id == 'existing'
    stop_proc.assert_called_once()


def test_list_codex_choices_from_cache(tmp_path: Path, monkeypatch) -> None:
    cache = tmp_path / "models_cache.json"
    cache.write_text(
        json.dumps({"models": [{"id": "gpt-6-astra"}, {"id": "gpt-6-luna"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "cli_dispatcher.model_prefs.Path.home",
        lambda: tmp_path,
    )
    # read_codex_models_cache uses Path.home()/.codex/…
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "models_cache.json").write_text(
        cache.read_text(encoding="utf-8"), encoding="utf-8"
    )
    from cli_dispatcher.model_prefs import list_codex_model_choices

    choices = list_codex_model_choices()
    assert "" in choices
    assert "gpt-6-astra" in choices
    assert "gpt-6-luna" in choices


def test_model_prefs_persist(tmp_path: Path) -> None:
    path = tmp_path / "models.json"
    prefs = ModelPrefs(path)
    prefs.set("Codex", "gpt-5.4")
    prefs.set("Cursor", "composer-2.5")
    prefs2 = ModelPrefs(path)
    assert prefs2.get("Codex") == "gpt-5.4"
    assert prefs2.effective("Cursor") == "composer-2.5"
    prefs2.set("Codex", "")
    assert prefs2.effective("Codex") is None


def test_codex_passes_model_flag(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path, model="gpt-5.4", idle_timeout=5.0)
    lines = [
        json.dumps({"type": "thread.started", "thread_id": "t1"}),
        json.dumps(
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "ok"},
            }
        ),
    ]
    proc = MagicMock()
    proc.pid = 9
    proc.poll.return_value = 0
    proc.stdout = iter([ln + "\n" for ln in lines])
    proc.stderr = MagicMock()
    proc.stderr.read.return_value = ""
    proc.wait.return_value = 0
    captured: list[list[str]] = []

    def fake_popen(cmd, **_kwargs):
        captured.append(list(cmd))
        return proc

    with (
        patch(
            "cli_dispatcher.providers.codex_cli.find_codex_exe",
            return_value=Path("C:/fake/codex.exe"),
        ),
        patch("cli_dispatcher.providers.codex_cli.subprocess.Popen", side_effect=fake_popen),
        patch(
            "cli_dispatcher.providers.codex_cli.read_codex_config_model",
            return_value="gpt-6.1-sol",
        ),
    ):
        result = provider.send("hi", session_id=None)

    assert result.outcome == "ok"
    assert "-m" in captured[0]
    assert captured[0][captured[0].index("-m") + 1] == "gpt-5.4"
    assert result.model == "gpt-5.4"


def test_cursor_passes_model_flag(tmp_path: Path) -> None:
    provider = CursorCliProvider(tmp_path, idle_timeout=5.0)
    provider.set_model_override("composer-2.5")
    lines = [
        json.dumps({"type": "result", "session_id": "c1", "result": "hi"}),
    ]
    proc = MagicMock()
    proc.pid = 10
    proc.poll.return_value = 0
    proc.stdout = iter([ln + "\n" for ln in lines])
    proc.stderr = MagicMock()
    proc.stderr.read.return_value = ""
    proc.wait.return_value = 0
    captured: list[list[str]] = []

    def fake_popen(cmd, **_kwargs):
        captured.append(list(cmd))
        return proc

    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen", side_effect=fake_popen),
    ):
        result = provider.send("x", session_id=None, force=False, mode="ask")

    assert "--model" in captured[0]
    assert captured[0][captured[0].index("--model") + 1] == "composer-2.5"
    assert result.session_id == "c1"


def test_cursor_stop_preserves_resume_id_while_cli_is_silent(tmp_path: Path) -> None:
    provider = CursorCliProvider(tmp_path, idle_timeout=10)
    cancel, close = threading.Event(), threading.Event()

    class SilentStdout:
        def __iter__(self):
            close.wait(3)
            return iter(())

    proc = MagicMock()
    proc.stdout = SilentStdout()
    proc.stderr = io.StringIO('')
    proc.wait.return_value = 1
    timer = threading.Timer(.05, cancel.set)
    with (
        patch('cli_dispatcher.providers.cursor_cli.find_agent_cmd', return_value=['agent.exe']),
        patch('cli_dispatcher.providers.cursor_cli.subprocess.Popen', return_value=proc),
        patch.object(provider, 'stop', side_effect=close.set) as stop_proc,
    ):
        timer.start()
        try:
            turn = provider.send('test', session_id='saved-session', should_stop=cancel.is_set)
        finally:
            close.set()
            timer.join()
    stop_proc.assert_called_once()
    assert turn.stopped and turn.session_id == 'saved-session'


def test_codex_waits_for_initial_output_past_the_former_execution_limit(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path, idle_timeout=0.04)
    quiet = threading.Event()
    clock = SimpleNamespace(now=0.0)

    def stdout():
        if quiet.wait(timeout=2):
            clock.now = 1900.0
            yield '{"type":"item.completed","item":{"type":"agent_message","text":"done"}}\n'
            yield '{"type":"turn.completed"}\n'

    proc = MagicMock()
    proc.pid = 1
    proc.poll.return_value = None
    proc.stdout = stdout()
    proc.stderr = MagicMock()
    proc.stderr.read.return_value = ""
    proc.wait.return_value = 0

    with (
        patch("cli_dispatcher.providers.codex_cli.find_codex_exe", return_value=Path("C:/fake/codex.exe")),
        patch("cli_dispatcher.providers.codex_cli.subprocess.Popen", return_value=proc),
        patch("cli_dispatcher.providers.codex_cli.time", SimpleNamespace(monotonic=lambda: clock.now)),
        patch.object(provider, "stop") as stop_proc,
    ):
        result = provider.send("hi", session_id="sess-keep",
                               on_status=lambda line: quiet.set() if line == "Waiting for CLI activity" else None)

    assert quiet.is_set()
    assert (result.outcome, result.text) == ("ok", "done")
    assert result.exit_diagnostics['terminal_ms'] == 1_900_000
    assert result.session_id == "sess-keep"
    stop_proc.assert_not_called()


@pytest.mark.parametrize("timeout", [0, 0.06])
def test_cursor_plain_waits_for_silent_output_or_stops_at_user_limit(tmp_path: Path, timeout: float):
    provider = CursorCliProvider(tmp_path, timeout=timeout, idle_timeout=0.01)
    closed = threading.Event()

    def stdout():
        if not closed.wait(timeout=0.2):
            yield '{"type":"result","session_id":"kept","result":"done"}\n'

    proc = MagicMock(stdout=stdout(), stderr=io.StringIO())
    proc.poll.return_value = None
    proc.wait.return_value = 0
    with (
        patch('cli_dispatcher.providers.cursor_cli.find_agent_cmd', return_value=['agent.exe']),
        patch('cli_dispatcher.providers.cursor_cli.subprocess.Popen', return_value=proc) as launch,
        patch.object(provider, 'stop', side_effect=closed.set) as stop_proc,
    ):
        turn = provider.send('ping', session_id='kept', mode='ask')
    launch.assert_called_once()
    if timeout:
        assert turn.outcome == 'uncertain' and turn.error and 'лимит' in turn.error
        stop_proc.assert_called_once()
    else:
        assert (turn.outcome, turn.text) == ('ok', 'done')
        stop_proc.assert_not_called()


@pytest.mark.parametrize('mode', ['complete', 'budget', 'stop'])
def test_codex_active_turn_is_not_killed_for_stdout_silence(tmp_path: Path, mode: str) -> None:
    provider = CodexCliProvider(tmp_path, idle_timeout=0.04, timeout=0.2 if mode == 'budget' else 5)
    quiet = threading.Event()
    cancelled = threading.Event()
    closed = threading.Event()

    def stdout():
        yield '{"type":"turn.started"}\n'
        if mode == 'complete':
            assert quiet.wait(timeout=2)
            yield '{"type":"item.completed","item":{"type":"agent_message","text":"done"}}\n'
            yield '{"type":"turn.completed"}\n'
        else:
            closed.wait(timeout=2)

    def status(detail):
        if detail == 'Turn active; no stdout':
            quiet.set()
            if mode == 'stop':
                cancelled.set()

    proc = MagicMock(stdout=stdout(), stderr=io.StringIO())
    proc.poll.return_value = None
    proc.wait.return_value = 0
    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc) as launch,
        patch.object(provider, 'stop', side_effect=closed.set) as stop_proc,
    ):
        result = provider.send('test', session_id='existing', on_status=status, should_stop=cancelled.is_set)

    assert quiet.is_set()
    launch.assert_called_once()
    assert result.session_id == 'existing'
    if mode == 'complete':
        assert (result.outcome, result.text) == ('ok', 'done')
        stop_proc.assert_not_called()
    else:
        stop_proc.assert_called_once()
        assert result.outcome == ('uncertain' if mode == 'budget' else 'stopped')
        if mode == 'budget':
            assert 'execution budget' in result.error and 'no auto-retry' in result.error


def test_codex_observes_exit_even_if_stdout_is_still_open(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path, idle_timeout=0.05)
    closed = threading.Event()

    def stdout():
        yield '{"type":"item.completed","item":{"type":"agent_message","text":"partial"}}\n'
        closed.wait(timeout=2)

    proc = MagicMock(stdout=stdout(), stderr=io.StringIO('explicit process error'))
    proc.poll.return_value = proc.wait.return_value = 7
    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc),
        patch.object(provider, 'stop') as stop_proc,
    ):
        try:
            result = provider.send('test', session_id='existing')
        finally:
            closed.set()

    assert result.outcome == 'error'
    assert result.error == 'explicit process error'
    assert result.exit_diagnostics['exit_code'] == 7
    assert 'stdout_eof_ms' not in result.exit_diagnostics
    stop_proc.assert_not_called()


@pytest.mark.parametrize(('exit_at', 'outcome'), [
    (0.02, 'ok'), (4.75, 'ok'), (6.0, 'uncertain'), (None, 'uncertain'),
], ids=['quick-exit', 'delayed-exit', 'after-grace-period', 'hung'])
def test_codex_exit_after_terminal_event(tmp_path: Path, exit_at, outcome) -> None:
    provider = CodexCliProvider(tmp_path)
    elapsed = 0.0
    proc = MagicMock(pid=12345, stdout=io.StringIO(
        '{"type":"item.completed","item":{"type":"agent_message","text":"saved answer"}}\n'
        '{"type":"turn.completed"}\n'), stderr=io.StringIO())
    proc.poll.return_value = None

    def wait_for_exit(timeout):
        nonlocal elapsed
        if exit_at is not None and exit_at <= elapsed + timeout:
            elapsed = exit_at
            return 0
        elapsed += timeout
        raise subprocess.TimeoutExpired('codex', timeout)

    proc.wait.side_effect = wait_for_exit
    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc) as launch,
        patch('cli_dispatcher.providers.codex_cli.time', SimpleNamespace(monotonic=lambda: elapsed)),
        patch.object(provider, 'stop') as stop_proc,
    ):
        result = provider.send('test', session_id='existing')

    assert (result.outcome, result.text, result.session_id) == (outcome, 'saved answer', 'existing')
    trace = result.exit_diagnostics
    assert trace['terminal_event'] == 'turn.completed'
    assert trace['terminal_ms'] == trace['stdout_eof_ms'] == 0
    assert trace.get('exit_observed_ms') == (round(exit_at * 1000) if exit_at is not None else None)
    assert trace.get('exit_code') == (0 if exit_at is not None else None)
    assert trace.get('cleanup_started_ms') == (5000 if outcome == 'uncertain' else None)
    launch.assert_called_once()
    if outcome == 'ok':
        assert result.exit_code == 0
        assert elapsed == exit_at
        stop_proc.assert_not_called()
    else:
        assert 'did not exit' in result.error and 'no auto-retry' in result.error
        stop_proc.assert_called_once()
        if exit_at is None:
            assert result.unconfirmed_pid == proc.pid
        else:
            assert result.exit_code == 0
            assert result.unconfirmed_pid is None


def test_codex_budget_warns_once_and_preserves_partial_when_exit_is_unconfirmed(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path, timeout=0.2, idle_timeout=0.04)
    closed = threading.Event()
    warnings = []

    def output():
        yield '{"type":"turn.started"}\n'
        yield '{"type":"item.updated","item":{"id":"partial","type":"agent_message","text":"partial"}}\n'
        closed.wait(timeout=2)

    proc = MagicMock(pid=12345, stdout=output(), stderr=io.StringIO())
    proc.poll.return_value = None
    proc.wait.side_effect = subprocess.TimeoutExpired('codex', 0.05)
    with (
        patch('cli_dispatcher.providers.codex_cli.find_codex_exe', return_value=Path('codex.exe')),
        patch('cli_dispatcher.providers.codex_cli.subprocess.Popen', return_value=proc) as launch,
        patch.object(provider, 'stop', side_effect=closed.set) as stop,
    ):
        result = provider.send('test', session_id='existing', on_budget_warning=lambda: warnings.append(1))
    assert warnings == [1]
    assert (result.text, result.outcome, result.unconfirmed_pid) == ('partial', 'uncertain', 12345)
    assert 'execution budget' in result.error and 'Process exit unconfirmed' in result.error
    launch.assert_called_once()
    stop.assert_called_once()


def test_codex_reports_config_model(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text('model = "from-config-test"\n', encoding="utf-8")
    provider = CodexCliProvider(tmp_path, idle_timeout=5.0)

    lines = [
        json.dumps({"type": "thread.started", "thread_id": "t1"}),
        json.dumps(
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "pong"},
            }
        ),
    ]
    proc = MagicMock()
    proc.pid = 2
    proc.poll.return_value = 0
    proc.stdout = iter([ln + "\n" for ln in lines])
    proc.stderr = MagicMock()
    proc.stderr.read.return_value = ""
    proc.wait.return_value = 0

    with (
        patch("cli_dispatcher.providers.codex_cli.find_codex_exe", return_value=Path("C:/fake/codex.exe")),
        patch("cli_dispatcher.providers.codex_cli.subprocess.Popen", return_value=proc),
        patch(
            "cli_dispatcher.providers.codex_cli.read_codex_config_model",
            return_value="from-config-test",
        ),
    ):
        result = provider.send("ping", session_id=None)

    assert result.text == "pong"
    assert result.model == "from-config-test"
    assert result.outcome == "ok"


def test_cursor_event_model_overrides_unknown(tmp_path: Path) -> None:
    provider = CursorCliProvider(tmp_path, idle_timeout=5.0)
    lines = [
        json.dumps(
            {
                "type": "system",
                "subtype": "init",
                "session_id": "c1",
                "model": "composer-2.5",
            }
        ),
        json.dumps({"type": "result", "session_id": "c1", "result": "hi"}),
    ]
    proc = MagicMock()
    proc.pid = 3
    proc.poll.return_value = 0
    proc.stdout = iter([ln + "\n" for ln in lines])
    proc.stderr = MagicMock()
    proc.stderr.read.return_value = ""
    proc.wait.return_value = 0

    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen", return_value=proc),
        patch(
            "cli_dispatcher.providers.cursor_cli.read_cursor_env_model",
            return_value=None,
        ),
    ):
        result = provider.send("x", session_id=None, force=False, mode="ask")

    assert result.model == "composer-2.5"
    assert result.session_id == "c1"


def test_cursor_disconnect_oserror(tmp_path: Path) -> None:
    provider = CursorCliProvider(tmp_path, idle_timeout=5.0)

    class BoomStdout:
        def __iter__(self):
            raise ConnectionResetError("simulated drop")
            yield  # pragma: no cover

    proc = MagicMock()
    proc.pid = 4
    proc.poll.return_value = None
    proc.stdout = BoomStdout()
    proc.stderr = MagicMock()
    proc.stderr.read.return_value = ""
    proc.wait.return_value = 1

    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen", return_value=proc),
        patch.object(provider, "stop"),
    ):
        result = provider.send("x", session_id="keep-me")

    assert result.outcome == "disconnect"
    assert result.session_id == "keep-me"
    assert result.error and "Manual Resume" in result.error
