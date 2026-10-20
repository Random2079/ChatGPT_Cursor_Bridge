"""Engine must not paste/send after pause, and must not OK after skipped send."""

from __future__ import annotations

import time

from bridge.adapters.base import AgentRole
from bridge.adapters.simple_mock import SimpleMockAgent
from bridge.engine import BridgeEngine, BridgeState
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER
from bridge.safety import SafetyConfig


def test_pause_before_send_skips_paste():
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[], seed=f"ping {SEND_MARKER}")
    b = SimpleMockAgent("B", AgentRole.MOCK_B, script=[f"pong {SEND_MARKER}"], delay=0.05)
    lines: list[str] = []
    sent: list[str] = []

    orig = b.paste_and_send

    def wrap(text: str) -> None:
        sent.append(text)
        orig(text)

    b.paste_and_send = wrap  # type: ignore[method-assign]

    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=2,
            settle_seconds=0.02,
            poll_interval_seconds=0.02,
            generate_timeout_seconds=3,
        ),
        logger=BridgeLogger(on_line=lines.append),
        on_fg_check=lambda step: engine.pause() if step.startswith("before_send") else None,
    )
    engine.start()
    deadline = time.time() + 3
    while time.time() < deadline and engine.state != BridgeState.PAUSED:
        time.sleep(0.03)
    time.sleep(0.2)
    engine.stop("test")
    engine.join(2)
    joined = "\n".join(lines)
    assert "SKIP_SEND" in joined
    assert sent == []
    assert engine.relays == 0
    assert not any("| OK |" in x for x in lines)


def test_pause_after_send_blocks_next_paste():
    """FG_STEAL pauses after a completed send; the return trip must not paste."""
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[f"back {SEND_MARKER}"], seed=f"ping {SEND_MARKER}")
    b = SimpleMockAgent("B", AgentRole.MOCK_B, script=[f"pong {SEND_MARKER}"], delay=0.05)
    lines: list[str] = []
    sent: dict[str, list[str]] = {"A": [], "B": []}

    def wrap(agent: SimpleMockAgent):
        orig = agent.paste_and_send

        def inner(text: str) -> None:
            sent[agent.name].append(text)
            orig(text)

        agent.paste_and_send = inner  # type: ignore[method-assign]

    wrap(a)
    wrap(b)

    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=3,
            settle_seconds=0.02,
            poll_interval_seconds=0.02,
            generate_timeout_seconds=3,
        ),
        logger=BridgeLogger(on_line=lines.append),
        on_fg_check=lambda step: engine.pause() if step.startswith("after_send") else None,
    )
    engine.start()
    deadline = time.time() + 3
    while time.time() < deadline and engine.state != BridgeState.PAUSED:
        time.sleep(0.03)
    time.sleep(0.25)
    engine.stop("test")
    engine.join(2)
    assert engine.relays == 1
    assert sent["B"] == ["ping"]
    assert sent["A"] == []
    assert engine.state == BridgeState.STOPPED
