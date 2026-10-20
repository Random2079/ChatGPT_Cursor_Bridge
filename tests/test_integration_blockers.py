"""Integration blockers: mock journal isolation + journaled prep/bootstrap paths."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from bridge.adapters.base import AgentRole, AdapterSendUncertain
from bridge.adapters.simple_mock import SimpleMockAgent, demo_pair_limit3
from bridge.durable_submit import (
    DurableSubmitOutcome,
    durable_paste_and_send,
    find_progress_blocker,
    live_send_journal,
)
from bridge.engine import BridgeEngine, BridgeState
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER
from bridge.mock_journal import (
    adapters_are_proven_mock,
    journal_for_bridge_start,
    open_isolated_mock_journal,
)
from bridge.cdp.discover import ChatTarget
from bridge import prep_pin_live as prep
from bridge.send_journal import SendJournal, SendResult
from bridge.safety import SafetyConfig
from test_send_journal import _UncertainOnFirstSend, _wait_paused


def _run_mock_engine_once(journal: SendJournal) -> BridgeEngine:
    a, b = demo_pair_limit3()
    eng = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=3,
            settle_seconds=0.05,
            poll_interval_seconds=0.05,
            generate_timeout_seconds=10,
        ),
        logger=BridgeLogger(),
        send_journal=journal,
    )
    eng.start()
    deadline = time.time() + 15
    while time.time() < deadline:
        if eng.relays >= 1 or eng.state == BridgeState.STOPPED:
            break
        time.sleep(0.05)
    eng.stop(reason="mock done")
    eng.join(3)
    return eng


def test_proven_mock_detection():
    a, b = demo_pair_limit3()
    assert adapters_are_proven_mock(a, b) is True


def test_journal_for_bridge_start_uses_scratch_only_for_proven_mock():
    a, b = demo_pair_limit3()
    j = journal_for_bridge_start(a, b, mode="test")
    assert "mock-sessions" in str(j.path)
    j2 = journal_for_bridge_start(a, b, mode="live")
    assert "mock-sessions" not in str(j2.path)
    j.close()
    j2.close()


def test_two_successive_mock_runs_same_script(isolated_send_journal):
    live_path = Path(isolated_send_journal)
    p1, j1 = open_isolated_mock_journal()
    p2, j2 = open_isolated_mock_journal()
    assert p1 != p2
    e1 = _run_mock_engine_once(j1)
    e2 = _run_mock_engine_once(j2)
    assert e1.relays >= 1
    assert e2.relays >= 1
    assert SendJournal.open(live_path).inspect_operations() == []
    assert len(j1.inspect_operations()) >= 1
    assert len(j2.inspect_operations()) >= 1


def test_mock_uncertain_does_not_block_live_journal(isolated_send_journal):
    live = SendJournal.open(isolated_send_journal)
    mock_path, mock_j = open_isolated_mock_journal()
    src = SimpleMockAgent("S", AgentRole.MOCK_A, script=[], seed=f"x {SEND_MARKER}")
    dst = _UncertainOnFirstSend()
    eng = BridgeEngine(
        src,
        dst,
        send_journal=mock_j,
        safety=SafetyConfig(max_relays=1, settle_seconds=0.01, poll_interval_seconds=0.01),
        logger=BridgeLogger(),
    )
    eng.start()
    _wait_paused(eng, timeout=5)
    assert mock_j.find_blocking_operation() is not None
    assert live.find_blocking_operation() is None
    eng.stop()
    eng.join(2)
    live.close()


def test_live_unknown_blocks_after_successful_mock_run(isolated_send_journal):
    live = SendJournal.open(isolated_send_journal)
    _, mock_j = open_isolated_mock_journal()
    _run_mock_engine_once(mock_j)
    assert mock_j.find_blocking_operation() is None

    src = SimpleMockAgent("S", AgentRole.MOCK_A, script=[], seed=f"y {SEND_MARKER}")
    dst = _UncertainOnFirstSend()
    live_eng = BridgeEngine(
        src,
        dst,
        send_journal=live,
        safety=SafetyConfig(max_relays=1, settle_seconds=0.01, poll_interval_seconds=0.01),
        logger=BridgeLogger(),
    )
    live_eng.start()
    _wait_paused(live_eng, timeout=5)
    assert live.find_blocking_operation() is not None
    live_eng.stop()
    live_eng.join(2)
    live.close()


def test_run_prep_blocked_before_cdp(monkeypatch, isolated_send_journal):
    journal = SendJournal.open(isolated_send_journal)
    op = journal.begin_send(
        source=_UncertainOnFirstSend(),
        recipient=_UncertainOnFirstSend(),
        raw_source_response="blocked",
        send_payload="x",
    )
    journal.mark_unresolved(op, result=SendResult.UNCERTAIN, exception_text="sim")

    monkeypatch.setattr(prep, "diagnose_pin_prep", lambda **_: prep.PrepReport(chrome_ok=True, cursor_cdp_ok=True))
    called = {"seed": False}

    def _no_seed(*_a, **_k):
        called["seed"] = True
        return {"ok": True, "already": True}

    monkeypatch.setattr(prep, "ensure_chatgpt_bridge_seed", _no_seed)
    rep = prep.run_prep(journal=journal)
    assert called["seed"] is False
    assert rep.ok is False
    assert find_progress_blocker(journal)


def test_cursor_seed_uncertain_skips_chatgpt(monkeypatch):
    rep_base = prep.PrepReport(chrome_ok=True, cursor_cdp_ok=True)
    rep_base.cursor_agent = {"find": {"found": True}}
    monkeypatch.setattr(prep, "diagnose_pin_prep", lambda **_: rep_base)
    monkeypatch.setattr(prep, "list_cursor_workbenches", lambda _p: [SimpleNamespace(title="Agents", target_id="t")])

    class FakeCursor:
        def read_composer_draft(self):
            return ""

        def copy_last_response(self):
            return ""

        def is_generating(self):
            return False

        def close(self):
            pass

    monkeypatch.setattr(prep, "CursorCdpAdapter", lambda *_a, **_k: FakeCursor())
    monkeypatch.setattr(prep, "select_cursor_agent_safe", lambda *_a, **_k: {"ok": True})

    chatgpt_called = {"n": 0}

    def _cg_seed(*_a, **_k):
        chatgpt_called["n"] += 1
        return {"ok": True}

    monkeypatch.setattr(prep, "ensure_chatgpt_bridge_seed", _cg_seed)

    def _durable(recipient, payload, *, action, journal=None, **kwargs):
        if action == "prep.cursor_seed":
            return DurableSubmitOutcome(operation_id="op1", uncertain=True, message="lost cdp")
        return DurableSubmitOutcome(operation_id="op2")

    monkeypatch.setattr(prep, "durable_paste_and_send", _durable)
    rep = prep.run_prep(send_cursor_seed=True, send_chatgpt_seed=True)
    assert chatgpt_called["n"] == 0
    assert any("lost cdp" in b for b in rep.blockers)


def test_cdp_probe_send_refuses():
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, str(root / "tools" / "cdp_probe_send.py")],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2
    assert "disabled" in (proc.stderr + proc.stdout).lower()


def test_gui_controller_two_successful_identical_mock_starts(monkeypatch, isolated_send_journal):
    """Actual GUI Start/Stop with fresh identical pairs, without Tk or CDP."""
    import app as gui_module
    from bridge.fg_guard import FgSnapshot
    logs = []
    gui = gui_module.BridgeApp.__new__(gui_module.BridgeApp)
    gui.engine = None
    gui._live_adapters = []
    gui.mode = SimpleNamespace(get=lambda: "test")
    gui.max_relays = SimpleNamespace(get=lambda: 2)
    gui._append_log = logs.append
    gui._on_state = lambda state: None
    gui._build_mock_pair = demo_pair_limit3  # New pair; same script for BOTH Starts.
    monkeypatch.setattr(gui_module, "SafetyConfig", lambda **kwargs: SafetyConfig(
        **kwargs, settle_seconds=.02, poll_interval_seconds=.02, generate_timeout_seconds=4))
    monkeypatch.setattr("bridge.fg_guard.foreground", lambda: FgSnapshot(1, "test"))
    paths = []
    for _ in range(2):
        gui._start()
        engine = gui.engine
        try:
            engine.join(4)
            assert engine.state == BridgeState.STOPPED
            assert engine.relays == 2
            paths.append(engine._journal.path)
        finally:
            gui._stop()
            engine.join(2)
    assert paths[0] != paths[1]
    assert all("mock-sessions" in str(path) for path in paths)
    live = SendJournal.open(isolated_send_journal)
    assert live.inspect_operations() == []
    live.close()
    assert not any("SEND_BLOCKED" in line for line in logs)


def test_prep_seed_journaled_uncertain_no_second_submit(isolated_send_journal, monkeypatch):
    journal = SendJournal.open(isolated_send_journal)
    sends = []

    class FakeCG:
        pinned_conversation_id = "abc"

        def __init__(self, *_a, **_k):
            pass

        def _page_state(self):
            return {"body": "", "hasComposer": True, "streaming": False, "composerDraft": ""}

        def paste_and_send(self, text):
            sends.append(text)
            raise AdapterSendUncertain("cdp lost")

        def close(self):
            pass

    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", FakeCG)
    target = ChatTarget(
        9222,
        "T1",
        "Bridge test",
        "https://chatgpt.com/c/abc",
        "ws://x",
        "chatgpt",
    )
    r1 = prep.ensure_chatgpt_bridge_seed(target, journal=journal)
    assert r1["reason"] == "send_uncertain"
    assert len(sends) == 1
    r2 = prep.ensure_chatgpt_bridge_seed(target, journal=journal)
    assert r2["reason"] == "send_blocked"
    assert len(sends) == 1
