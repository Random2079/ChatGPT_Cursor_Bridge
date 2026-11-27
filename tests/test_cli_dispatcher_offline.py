"""Offline unit tests — no live CLI / network."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.providers.codex_cli import CodexCliProvider
from cli_dispatcher.providers.cursor_cli import CursorCliProvider
from cli_dispatcher.session_store import ChatMessage, SessionStore


@pytest.fixture(autouse=True)
def _fake_cursor_process_is_not_a_submit(monkeypatch):
    """CLI parsing uses a fake process. Host refusal is covered in test_host_send_gate."""
    monkeypatch.setattr("bridge.host_send_gate.assert_granted_submit", lambda payload: None)


def test_session_store_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "sessions.json"
    store = SessionStore(path)
    store.set_session_id("Codex", "thread-abc")
    store.append_message(
        "Codex", ChatMessage(role="user", text="hi", provider="Codex")
    )
    store.append_message(
        "Codex", ChatMessage(role="assistant", text="hello", provider="Codex")
    )

    store2 = SessionStore(path)
    assert store2.get_session_id("Codex") == "thread-abc"
    msgs = store2.get_messages("Codex")
    assert len(msgs) == 2
    assert msgs[0].text == "hi"
    assert msgs[1].text == "hello"

    store2.clear_session("Codex")
    assert store2.get_session_id("Codex") is None
    assert store2.get_messages("Codex") == []


def test_session_store_isolated_from_bridge_sqlite(tmp_path: Path) -> None:
    """Dispatcher must not touch Bridge send_journal.sqlite3."""
    bridge_db = tmp_path / "work" / "send_journal.sqlite3"
    bridge_db.parent.mkdir(parents=True)
    bridge_db.write_bytes(b"sqlite-fake")
    store = SessionStore(tmp_path / "sessions.json")
    store.set_session_id("Codex", "x")
    assert bridge_db.read_bytes() == b"sqlite-fake"
    assert store.path.name == "sessions.json"


def _fake_popen_lines(lines: list[str], *, stderr: str = "", returncode: int = 0):
    proc = MagicMock()
    proc.pid = 4242
    proc.poll.return_value = None
    proc.stdout = iter(lines)
    proc.stderr = MagicMock()
    proc.stderr.read.return_value = stderr
    proc.wait.return_value = returncode
    return proc


def test_codex_parses_jsonl_and_session(tmp_path: Path) -> None:
    events = [
        {"type": "thread.started", "thread_id": "thr-1"},
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": "pong"},
        },
    ]
    lines = [json.dumps(e) for e in events]
    provider = CodexCliProvider(tmp_path)
    deltas: list[str] = []
    statuses: list[str] = []

    with (
        patch(
            "cli_dispatcher.providers.codex_cli.find_codex_exe",
            return_value=Path("C:/fake/codex.exe"),
        ),
        patch("cli_dispatcher.providers.codex_cli.subprocess.Popen") as popen,
    ):
        popen.return_value = _fake_popen_lines(lines)
        result = provider.send(
            "ping",
            session_id=None,
            on_delta=deltas.append,
            on_status=statuses.append,
        )

    assert result.session_id == "thr-1"
    assert result.text == "pong"
    assert result.error is None
    assert any("pong" in d for d in deltas)
    assert any("thr-1" in s for s in statuses)
    cmd = popen.call_args[0][0]
    assert "exec" in cmd
    assert "--json" in cmd
    assert "resume" not in cmd


def test_codex_resume_uses_session(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path)
    with (
        patch(
            "cli_dispatcher.providers.codex_cli.find_codex_exe",
            return_value=Path("C:/fake/codex.exe"),
        ),
        patch("cli_dispatcher.providers.codex_cli.subprocess.Popen") as popen,
    ):
        popen.return_value = _fake_popen_lines(
            [json.dumps({"type": "thread.started", "thread_id": "thr-9"})]
        )
        provider.send("again", session_id="thr-9")
    cmd = popen.call_args[0][0]
    assert "resume" in cmd
    assert "thr-9" in cmd
    # exec-level flags must come before the resume subcommand
    assert cmd.index("--color") < cmd.index("resume")
    assert cmd.index("-C") < cmd.index("resume")
    assert cmd.index("--sandbox") < cmd.index("resume")
    assert cmd.index("--json") < cmd.index("resume")


def test_codex_workspace_executor_uses_official_auto_review(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path, sandbox="workspace-write", approve_for_me=True)
    with (
        patch("cli_dispatcher.providers.codex_cli.find_codex_exe", return_value=Path("C:/fake/codex.exe")),
        patch("cli_dispatcher.providers.codex_cli.subprocess.Popen") as popen,
    ):
        popen.return_value = _fake_popen_lines([
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}})
        ])
        provider.send("task", session_id=None)
    cmd = popen.call_args[0][0]
    assert "--approve-for-me" in cmd
    assert "--sandbox" not in cmd  # current official CLI chooses workspace-write for this flag


def test_codex_missing_exe(tmp_path: Path) -> None:
    provider = CodexCliProvider(tmp_path)
    with patch(
        "cli_dispatcher.providers.codex_cli.find_codex_exe", return_value=None
    ):
        r = provider.send("x", session_id=None)
    assert r.text == ""
    assert r.error and "not found" in r.error


def test_cursor_parses_stream_json(tmp_path: Path) -> None:
    events = [
        {"type": "system", "subtype": "init", "session_id": "sess-c1"},
        {
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": "Hello"}]},
        },
        {"type": "result", "session_id": "sess-c1", "result": "Hello from Cursor"},
    ]
    lines = [json.dumps(e) for e in events]
    provider = CursorCliProvider(tmp_path)
    deltas: list[str] = []

    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen") as popen,
    ):
        popen.return_value = _fake_popen_lines(lines)
        result = provider.send(
            "hi",
            session_id=None,
            on_delta=deltas.append,
        )

    assert result.session_id == "sess-c1"
    assert "Hello from Cursor" in result.text
    cmd = popen.call_args[0][0]
    assert "--mode" in cmd and "ask" in cmd
    assert "--force" in cmd  # Single/Relay default
    assert "--output-format" in cmd and "stream-json" in cmd
    assert "--resume" not in cmd


def test_cursor_safe_plan_no_force(tmp_path: Path) -> None:
    import os

    provider = CursorCliProvider(tmp_path)
    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen") as popen,
    ):
        popen.return_value = _fake_popen_lines([])
        provider.send("plan", session_id=None, mode="plan", force=False, workspace=tmp_path)
    cmd = popen.call_args[0][0]
    assert "--mode" in cmd and "plan" in cmd
    assert "--force" not in cmd
    # Windows Cursor CLI rejects --sandbox enabled; only non-Windows keep it.
    if os.name == "nt":
        assert "--sandbox" not in cmd
    else:
        assert "--sandbox" in cmd and "enabled" in cmd


def test_cursor_resume_flag(tmp_path: Path) -> None:
    provider = CursorCliProvider(tmp_path)
    with (
        patch(
            "cli_dispatcher.providers.cursor_cli.find_agent_cmd",
            return_value=["C:/fake/agent.exe"],
        ),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen") as popen,
    ):
        popen.return_value = _fake_popen_lines([])
        result = provider.send("hi", session_id="old-sess")
    cmd = popen.call_args[0][0]
    assert "--resume" in cmd
    assert "old-sess" in cmd
    assert result.outcome == 'error' and result.session_id == 'old-sess'


def test_cursor_resume_accepts_only_confirmed_session(tmp_path: Path) -> None:
    for reported, expected in [('old-sess', 'ok'), ('new-sess', 'error')]:
        with (
            patch('cli_dispatcher.providers.cursor_cli.find_agent_cmd', return_value=['agent.exe']),
            patch('cli_dispatcher.providers.cursor_cli.subprocess.Popen') as popen,
        ):
            popen.return_value = _fake_popen_lines([
                json.dumps({'type':'result', 'session_id':reported, 'result':'answer'}),
            ])
            result = CursorCliProvider(tmp_path).send('hello', session_id='old-sess')
        assert result.session_id == 'old-sess' and result.outcome == expected
        assert result.text == ('answer' if expected == 'ok' else '')


def test_turn_result_dataclass() -> None:
    r = TurnResult(text="ok", session_id="s", stopped=False)
    assert r.error is None
    assert r.raw_events == []
