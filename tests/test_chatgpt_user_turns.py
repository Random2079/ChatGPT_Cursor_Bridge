"""Offline tests for ChatGPT user-turn parsing (confirm_chatgpt_reply)."""

from __future__ import annotations

from bridge.adapters.base import AdapterAmbiguity, AgentRole
from bridge.adapters.chatgpt_turns import count_chatgpt_user_turns, parse_chatgpt_user_turns
from bridge.adapters.simple_mock import SimpleMockAgent
from bridge.cdp.discover import ChatTarget
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.engine import BridgeEngine, BridgeState
from bridge.fg_guard import FgGuard, FgSnapshot
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER
from bridge.safety import SafetyConfig
from bridge.cdp.client import SyncCdp
import time


SAMPLE_BODY = """Перейти к контенту
ChatGPT
Недавние
Вы сказали:
hello seed
ChatGPT сказал:
test ping 1
[[BRIDGE:SEND]]
Вы сказали:
test pong 1
ChatGPT сказал:
test pong 1
Нравится стиль общения ассистента?
"""


def test_attr_selector_would_be_empty_but_labels_work():
    # Simulates live report: role attrs missing, labels present
    assert parse_chatgpt_user_turns(SAMPLE_BODY) == ["hello seed", "test pong 1"]
    assert count_chatgpt_user_turns(SAMPLE_BODY) == 2


def test_confirm_delta_one_new_user_turn():
    before = parse_chatgpt_user_turns(
        "Вы сказали:\nhello seed\nChatGPT сказал:\ntest ping 1\n[[BRIDGE:SEND]]\n"
    )
    after = parse_chatgpt_user_turns(SAMPLE_BODY)
    assert len(after) - len(before) == 1
    assert after[-1] == "test pong 1"


def test_english_you_said_labels():
    body = "You said:\nping\nChatGPT said:\npong\nYou said:\nagain\n"
    assert parse_chatgpt_user_turns(body) == ["ping", "again"]


def test_empty_body():
    assert parse_chatgpt_user_turns("") == []
    assert count_chatgpt_user_turns("ChatGPT сказал:\nonly assistant") == 0


def test_wrong_chat_rejected_before_cdp():
    t = ChatTarget(
        port=9222,
        target_id="x",
        title="home",
        url="https://chatgpt.com/",
        ws_url="ws://127.0.0.1:9/devtools/page/x",
        kind="chatgpt_home",
    )
    try:
        ChatGPTCdpAdapter(t, require_conversation=True)
        assert False, "expected AdapterAmbiguity"
    except AdapterAmbiguity as exc:
        assert "/c/" in str(exc)


def test_pause_and_stop():
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[], seed=f"x {SEND_MARKER}")
    b = SimpleMockAgent("B", AgentRole.MOCK_B, script=[f"y {SEND_MARKER}"], delay=0.2)
    lines: list[str] = []
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=5,
            settle_seconds=0.05,
            poll_interval_seconds=0.05,
            generate_timeout_seconds=5,
        ),
        logger=BridgeLogger(on_line=lines.append),
    )
    engine.start()
    time.sleep(0.15)
    engine.pause()
    assert engine.state == BridgeState.PAUSED
    time.sleep(0.2)
    assert engine.relays <= 1  # may have completed first before pause
    engine.stop("audit")
    engine.join(2)
    assert engine.state == BridgeState.STOPPED
    assert any("STOP" in x for x in lines)


def test_fg_guard_detects_change(monkeypatch):
    snaps = iter(
        [
            FgSnapshot(hwnd=1, title="Game"),
            FgSnapshot(hwnd=1, title="Game"),
            FgSnapshot(hwnd=2, title="Chrome"),
        ]
    )

    def fake_fg() -> FgSnapshot:
        return next(snaps)

    monkeypatch.setattr("bridge.fg_guard.foreground", fake_fg)
    g = FgGuard()
    assert g.baseline.hwnd == 1
    assert g.check("ok") is True
    assert g.check("steal") is False
    assert g.changed is True


def test_cdp_evaluate_after_close_flag():
    s = SyncCdp.__new__(SyncCdp)
    s._closed = True
    try:
        s.evaluate("1+1")
        assert False, "expected RuntimeError"
    except RuntimeError as exc:
        assert "closed" in str(exc).lower()


def test_fg_change_pauses_engine_like_app():
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[], seed=f"x {SEND_MARKER}")
    b = SimpleMockAgent("B", AgentRole.MOCK_B, script=[f"y {SEND_MARKER}"], delay=0.3)
    lines: list[str] = []

    def on_fg(_step: str) -> None:
        engine.pause()

    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=5,
            settle_seconds=0.05,
            poll_interval_seconds=0.05,
            generate_timeout_seconds=5,
        ),
        logger=BridgeLogger(on_line=lines.append),
        on_fg_check=on_fg,
    )
    engine.start()
    deadline = time.time() + 3
    while time.time() < deadline and engine.state != BridgeState.PAUSED:
        time.sleep(0.05)
    assert engine.state == BridgeState.PAUSED
    engine.stop("audit")
    engine.join(2)
