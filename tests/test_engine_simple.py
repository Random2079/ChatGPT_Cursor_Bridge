"""Headless mock bridge — 3-relay limit, markers, no tkinter."""

from __future__ import annotations

import time

from bridge.adapters.simple_mock import SimpleMockAgent, demo_pair_limit3
from bridge.adapters.base import AgentRole
from bridge.engine import BridgeEngine, BridgeState
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER
from bridge.safety import SafetyConfig


def test_three_relays_then_limit_or_stop():
    a, b = demo_pair_limit3()
    lines: list[str] = []
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(max_relays=3, settle_seconds=0.05, poll_interval_seconds=0.05, generate_timeout_seconds=10),
        logger=BridgeLogger(on_line=lines.append),
    )
    engine.start()
    deadline = time.time() + 8
    while time.time() < deadline and engine.state not in (BridgeState.STOPPED, BridgeState.PAUSED):
        time.sleep(0.05)
    # may STOP on marker or hit limit; either way relays <= 3
    if engine.state == BridgeState.PAUSED:
        engine.stop(reason="test end")
    engine.join(timeout=2)
    assert engine.relays <= 3
    assert engine.relays >= 1
    assert any("RELAY" in x or "OK" in x for x in lines)


def test_echo_of_outbound_is_skipped():
    """If B's 'assistant' text equals what we just sent to B, treat as echo."""
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[], seed=f"payload-x {SEND_MARKER}")
    b = SimpleMockAgent("B", AgentRole.MOCK_B, script=[f"payload-x {SEND_MARKER}"])
    lines: list[str] = []
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=5,
            settle_seconds=0.05,
            poll_interval_seconds=0.05,
            generate_timeout_seconds=3,
        ),
        logger=BridgeLogger(on_line=lines.append),
    )
    engine.start()
    deadline = time.time() + 5
    while time.time() < deadline and engine.state not in (BridgeState.PAUSED, BridgeState.STOPPED):
        time.sleep(0.05)
    engine.stop()
    assert engine.relays == 1
    assert engine.echoes_skipped >= 1 or any("ECHO" in x for x in lines)
