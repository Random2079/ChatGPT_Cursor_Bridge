"""Offline tests for Codex↔Cursor relay — no live CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.relay import (
    MAX_RELAYS,
    RELAY_HISTORY_KEY,
    format_relay_prompt,
    other_provider,
    run_relay,
)
from cli_dispatcher.session_store import ChatMessage, SessionStore


class FakeProvider:
    def __init__(self, name: str, replies: list[str] | None = None, *, error: str | None = None) -> None:
        self.name = name
        self.replies = list(replies or [])
        self.error = error
        self.calls: list[tuple[str, str | None]] = []
        self.stopped = False
        self._call_i = 0

    def send(
        self,
        prompt: str,
        *,
        session_id: str | None,
        on_delta: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_event: Callable | None = None,  # noqa: ARG002
        should_stop: Callable[[], bool] | None = None,
        **_kwargs: object,
    ) -> TurnResult:
        self.calls.append((prompt, session_id))
        if should_stop and should_stop():
            self.stopped = True
            return TurnResult(text="", stopped=True, session_id=session_id)
        if self.error:
            return TurnResult(text="", error=self.error, session_id=session_id)
        if self._call_i >= len(self.replies):
            return TurnResult(text="", error="no more fake replies", session_id=session_id)
        text = self.replies[self._call_i]
        self._call_i += 1
        sid = session_id or f"{self.name}-sess-{self._call_i}"
        if on_delta:
            on_delta(text)
        return TurnResult(text=text, session_id=sid)

    def stop(self) -> None:
        self.stopped = True


def test_other_provider() -> None:
    assert other_provider("Codex") == "Cursor"
    assert other_provider("Cursor") == "Codex"


def test_format_relay_prompt_mentions_direction() -> None:
    p = format_relay_prompt(from_provider="Codex", to_provider="Cursor", text="hello")
    assert "Codex → Cursor" in p
    assert "hello" in p
    assert "Do not call tools" in p


def test_relay_max_two_forwards_three_turns() -> None:
    codex = FakeProvider("Codex", ["A1", "A2"])
    cursor = FakeProvider("Cursor", ["B1"])
    result = run_relay(
        {"Codex": codex, "Cursor": cursor},
        starter="Codex",
        user_prompt="go",
        max_relays=2,
    )
    assert result.ok
    assert result.error is None
    assert len(result.turns) == 3  # start + 2 relays
    assert result.relays_done == 2
    assert [t.provider for t in result.turns] == ["Codex", "Cursor", "Codex"]
    assert result.turns[0].is_relay is False
    assert result.turns[1].is_relay is True
    assert result.turns[2].is_relay is True
    assert len(codex.calls) == 2
    assert len(cursor.calls) == 1
    # second Codex prompt is a relay wrapper of Cursor reply
    assert "Relay test" in codex.calls[1][0]
    assert "B1" in codex.calls[1][0]


def test_relay_zero_forwards_only_starter() -> None:
    codex = FakeProvider("Codex", ["only"])
    cursor = FakeProvider("Cursor", ["unused"])
    result = run_relay(
        {"Codex": codex, "Cursor": cursor},
        starter="Codex",
        user_prompt="hi",
        max_relays=0,
    )
    assert result.ok
    assert len(result.turns) == 1
    assert result.relays_done == 0
    assert cursor.calls == []


def test_relay_rejects_over_hard_cap() -> None:
    result = run_relay(
        {"Codex": FakeProvider("Codex", ["x"]), "Cursor": FakeProvider("Cursor", ["y"])},
        starter="Codex",
        user_prompt="hi",
        max_relays=MAX_RELAYS + 1,
    )
    assert not result.ok
    assert result.error and "hard cap" in result.error
    assert result.turns == []


def test_relay_empty_prompt() -> None:
    result = run_relay(
        {"Codex": FakeProvider("Codex"), "Cursor": FakeProvider("Cursor")},
        starter="Codex",
        user_prompt="   ",
    )
    assert result.error == "Empty prompt"


def test_relay_provider_error_aborts() -> None:
    codex = FakeProvider("Codex", error="boom")
    cursor = FakeProvider("Cursor", ["never"])
    result = run_relay(
        {"Codex": codex, "Cursor": cursor},
        starter="Codex",
        user_prompt="hi",
        max_relays=2,
    )
    assert result.error and "Codex error" in result.error
    assert len(result.turns) == 1
    assert cursor.calls == []


def test_relay_empty_reply_aborts() -> None:
    codex = FakeProvider("Codex", [""])
    # FakeProvider returns "" as text - but our Fake returns empty string as success.
    # Override: replies with empty means TurnResult text=""
    cursor = FakeProvider("Cursor", ["x"])
    result = run_relay(
        {"Codex": codex, "Cursor": cursor},
        starter="Codex",
        user_prompt="hi",
        max_relays=2,
    )
    assert result.error and "empty reply" in result.error
    assert cursor.calls == []


def test_relay_stop_before_second_hop() -> None:
    stop_after_first = {"n": 0}

    def should_stop() -> bool:
        # stop when starter finished and before/during next — simulate user Stop after turn 0
        return stop_after_first["n"] >= 1

    class Counting(FakeProvider):
        def send(self, prompt, **kwargs):  # type: ignore[no-untyped-def]
            stop_after_first["n"] += 1
            return super().send(prompt, **kwargs)

    codex = Counting("Codex", ["A1", "A2"])
    cursor = FakeProvider("Cursor", ["B1", "B2"])
    # After first send, should_stop becomes true at start of second iteration
    result = run_relay(
        {"Codex": codex, "Cursor": cursor},
        starter="Codex",
        user_prompt="hi",
        max_relays=2,
        should_stop=should_stop,
    )
    assert result.stopped
    assert len(codex.calls) == 1
    assert cursor.calls == []


def test_relay_stop_mid_provider_turn() -> None:
    flag = {"stop": False}

    class MidStop(FakeProvider):
        def send(self, prompt, **kwargs):  # type: ignore[no-untyped-def]
            self.calls.append((prompt, kwargs.get("session_id")))
            flag["stop"] = True
            return TurnResult(text="", stopped=True, session_id="x")

    result = run_relay(
        {"Codex": MidStop("Codex"), "Cursor": FakeProvider("Cursor", ["y"])},
        starter="Codex",
        user_prompt="hi",
        max_relays=2,
        should_stop=lambda: flag["stop"],
    )
    assert result.stopped
    assert result.relays_done == 0


def test_relay_sessions_persisted_separately(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions.json")
    store.set_session_id("Codex", "single-codex")
    store.append_message("Codex", ChatMessage(role="user", text="solo", provider="Codex"))

    store.set_relay_sessions({"Codex": "relay-c", "Cursor": "relay-u"})
    store.append_message(
        RELAY_HISTORY_KEY,
        ChatMessage(role="assistant", text="from relay", provider="Codex"),
    )

    store2 = SessionStore(tmp_path / "sessions.json")
    assert store2.get_session_id("Codex") == "single-codex"
    assert store2.get_messages("Codex")[0].text == "solo"
    assert store2.get_relay_sessions() == {"Codex": "relay-c", "Cursor": "relay-u"}
    assert store2.get_messages(RELAY_HISTORY_KEY)[0].text == "from relay"

    store2.clear_relay()
    assert store2.get_relay_sessions() == {"Codex": None, "Cursor": None}
    assert store2.get_messages(RELAY_HISTORY_KEY) == []
    assert store2.get_session_id("Codex") == "single-codex"


def test_relay_cursor_starter_order() -> None:
    codex = FakeProvider("Codex", ["C1"])
    cursor = FakeProvider("Cursor", ["U1", "U2"])
    result = run_relay(
        {"Codex": codex, "Cursor": cursor},
        starter="Cursor",
        user_prompt="ping",
        max_relays=2,
    )
    assert [t.provider for t in result.turns] == ["Cursor", "Codex", "Cursor"]
    assert result.relays_done == 2


def test_max_relays_constant_is_two() -> None:
    assert MAX_RELAYS == 2
