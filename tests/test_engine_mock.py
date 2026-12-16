"""Offline relay cycle with mock chat windows."""

from __future__ import annotations

import gc
import time
import tkinter as tk

import pytest

from bridge.adapters.base import AgentRole
from bridge.adapters.mock import MockAgentAdapter, MockChatWindow
from bridge.engine import BridgeEngine, BridgeState
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER, STOP_MARKER
from bridge.safety import SafetyConfig


@pytest.fixture
def collect_tk_cycles():
    yield
    # Tk widgets can retain Python cycles after destroy(). Release them on
    # the creator thread before the next test starts an Engine worker.
    gc.collect()


@pytest.fixture
def tk_root(collect_tk_cycles, monkeypatch):
    clipboard = ""

    def copy(text):
        nonlocal clipboard
        clipboard = text

    monkeypatch.setattr("pyperclip.copy", copy)
    monkeypatch.setattr("pyperclip.paste", lambda: clipboard)
    monkeypatch.setattr(tk.Toplevel, "focus_force", lambda self: None)
    root = tk.Tk()
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


def stop_engine(engine, root):
    engine.stop()
    deadline = time.monotonic() + 5
    while engine._thread.is_alive() and time.monotonic() < deadline:
        root.update()
        engine.join(0.02)
    assert not engine._thread.is_alive(), "Engine worker must finish before Tk teardown"


def test_bidirectional_until_stop(tk_root):
    root = tk_root
    engine = None
    try:
        a = MockChatWindow(
            root,
            "A",
            script=[f"A2 {SEND_MARKER}", f"A3 {STOP_MARKER}"],
            generate_delay=0.2,
        )
        b = MockChatWindow(
            root,
            "B",
            script=[f"B1 {SEND_MARKER}", f"B2 {SEND_MARKER}"],
            generate_delay=0.2,
        )
        a.seed_assistant(f"A1 kickoff {SEND_MARKER}")

        adapter_a = MockAgentAdapter(a, AgentRole.MOCK_A)
        adapter_b = MockAgentAdapter(b, AgentRole.MOCK_B)
        lines: list[str] = []
        engine = BridgeEngine(
            adapter_a,
            adapter_b,
            safety=SafetyConfig(max_relays=10, settle_seconds=0.15, poll_interval_seconds=0.1),
            logger=BridgeLogger(on_line=lines.append),
        )
        engine.start()

        deadline = time.time() + 15
        while time.time() < deadline:
            root.update()
            if engine.state == BridgeState.STOPPED:
                break
            time.sleep(0.05)

        assert engine.state == BridgeState.STOPPED
        assert engine.relays >= 2
        assert any("STOP_MARKER" in x or "[[BRIDGE:STOP]]" in x for x in lines)
        # Markers must not appear in the other side's *user* lines as payload —
        # engine strips them before paste. Assistant script lines may still contain markers.
        hist_b = b.history.get("1.0", "end")
        user_lines = [ln for ln in hist_b.splitlines() if ln.startswith("user:")]
        assert user_lines, "expected bridge pastes into B"
        assert all(SEND_MARKER not in ln for ln in user_lines)
        assert all(STOP_MARKER not in ln for ln in user_lines)
    finally:
        if engine is not None:
            stop_engine(engine, root)


def test_missing_marker_pauses(tk_root):
    root = tk_root
    engine = None
    try:
        a = MockChatWindow(root, "A", script=[], generate_delay=0.1)
        b = MockChatWindow(root, "B", script=[], generate_delay=0.1)
        a.seed_assistant("no marker here")
        engine = BridgeEngine(
            MockAgentAdapter(a, AgentRole.MOCK_A),
            MockAgentAdapter(b, AgentRole.MOCK_B),
            safety=SafetyConfig(max_relays=5, settle_seconds=0.1),
            logger=BridgeLogger(),
        )
        engine.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            root.update()
            if engine.state == BridgeState.PAUSED:
                break
            time.sleep(0.05)
        assert engine.state == BridgeState.PAUSED
    finally:
        if engine is not None:
            stop_engine(engine, root)
