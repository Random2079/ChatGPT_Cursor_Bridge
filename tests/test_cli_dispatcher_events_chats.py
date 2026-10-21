"""Offline tests: CLI event normalize + durable chat catalog."""

from __future__ import annotations

from pathlib import Path

from cli_dispatcher.cli_events import (
    normalize_codex_event,
    normalize_cursor_event,
    turn_result_event,
)
from cli_dispatcher.session_store import ChatMessage, SessionStore


def test_normalize_codex_tool_and_message() -> None:
    ev = normalize_codex_event(
        {
            "type": "item.completed",
            "item": {"type": "command_execution", "command": "git status", "exit_code": 0},
        }
    )
    assert ev is not None
    assert ev.kind == "tool"
    assert "git status" in ev.detail

    msg = normalize_codex_event(
        {"type": "item.completed", "item": {"type": "agent_message", "text": "hello world"}}
    )
    assert msg is not None
    assert msg.kind == "message"


def test_normalize_no_fake_percent() -> None:
    # Unknown type → stage with type name, not invented progress
    ev = normalize_codex_event({"type": "item.foo_bar"})
    assert ev is not None
    assert ev.kind == "stage"
    assert "%" not in ev.summary
    assert "foo_bar" in ev.summary


def test_normalize_cursor_result_duration() -> None:
    ev = normalize_cursor_event(
        {"type": "result", "result": "ok done", "duration_ms": 1500}
    )
    assert ev is not None
    assert ev.kind == "result"
    assert ev.elapsed_s == 1.5


def test_turn_result_event() -> None:
    e = turn_result_event(
        provider="Codex", text="hi", error=None, stopped=False, elapsed_s=2.25
    )
    assert e.kind == "result"
    assert e.elapsed_s == 2.25
    assert "2.2" in e.line() or "2.3" in e.line()


def test_chats_survive_new_chat_and_reload(tmp_path: Path) -> None:
    path = tmp_path / "sessions.json"
    store = SessionStore(path)
    store.append_message("Codex", ChatMessage(role="user", text="first hello", provider="Codex"))
    store.append_message(
        "Codex", ChatMessage(role="assistant", text="reply1", provider="Codex")
    )
    store.set_session_id("Codex", "sess-1")
    first_id = store.get_active_chat_id("Codex")
    assert first_id

    store.start_new_chat("Codex")
    assert store.get_messages("Codex") == []
    store.append_message("Codex", ChatMessage(role="user", text="second", provider="Codex"))
    second_id = store.get_active_chat_id("Codex")
    assert second_id != first_id

    chats = store.list_chats(key="Codex")
    assert len(chats) >= 2
    assert any(c.id == first_id and c.message_count == 2 for c in chats)

    # reopen first — history restored
    meta = store.open_chat(first_id)
    assert meta is not None
    msgs = store.get_messages("Codex")
    assert len(msgs) == 2
    assert msgs[0].text == "first hello"
    assert store.get_session_id("Codex") == "sess-1"

    # reload from disk
    store2 = SessionStore(path)
    assert len(store2.list_chats(key="Codex")) >= 2
    store2.open_chat(first_id)
    assert store2.get_messages("Codex")[0].text == "first hello"


def test_migrate_legacy_providers(tmp_path: Path) -> None:
    path = tmp_path / "sessions.json"
    path.write_text(
        """{
  "providers": {
    "Codex": {
      "session_id": "old-sess",
      "messages": [
        {"role": "user", "text": "legacy hi", "provider": "Codex", "ts": "t"}
      ]
    }
  }
}
""",
        encoding="utf-8",
    )
    store = SessionStore(path)
    chats = store.list_chats(key="Codex")
    assert chats
    assert any(c.session_id == "old-sess" for c in chats)
    assert store.get_messages("Codex")[0].text == "legacy hi"


def test_clear_session_keeps_catalog(tmp_path: Path) -> None:
    path = tmp_path / "sessions.json"
    store = SessionStore(path)
    store.append_message("Cursor", ChatMessage(role="user", text="keep me", provider="Cursor"))
    old = store.get_active_chat_id("Cursor")
    store.clear_session("Cursor")
    assert store.get_messages("Cursor") == []
    assert any(c.id == old for c in store.list_chats(key="Cursor"))
