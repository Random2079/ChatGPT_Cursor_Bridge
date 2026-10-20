"""Offline tests for transcript / agent report files."""

from __future__ import annotations

from pathlib import Path

from cli_dispatcher.session_store import ChatMessage
from cli_dispatcher.transcript_log import format_messages, write_snapshot


def test_write_snapshot_and_agent_report(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "cli_dispatcher.transcript_log.default_data_dir", lambda: tmp_path
    )
    msgs = [
        ChatMessage(role="user", text="what is 2+2?", provider="Codex"),
        ChatMessage(role="assistant", text="2 + 2 = 4.", provider="Codex"),
        ChatMessage(role="assistant", text="Relay ok", provider="Cursor"),
        ChatMessage(role="system", text="Done. Forwards used: 2/2", provider=""),
    ]
    path = write_snapshot(
        mode="Relay test",
        status="Relay done · turns=3 · forwards=2/2",
        sessions="Codex=abc · Cursor=def",
        messages=msgs,
    )
    assert path.is_file()
    body = path.read_text(encoding="utf-8")
    assert "2 + 2 = 4." in body
    assert "Relay ok" in body
    latest = tmp_path / "logs" / "latest.txt"
    report = tmp_path / "logs" / "latest_agent_report.txt"
    assert latest.is_file()
    assert report.is_file()
    rep = report.read_text(encoding="utf-8")
    assert "verdict: PASS" in rep
    assert "assistant_turns: 2" in rep


def test_format_messages_roles() -> None:
    text = format_messages(
        [
            ChatMessage(role="user", text="hi", provider="Codex"),
            ChatMessage(role="assistant", text="yo", provider="Cursor"),
        ]
    )
    assert "You: hi" in text
    assert "Cursor: yo" in text
