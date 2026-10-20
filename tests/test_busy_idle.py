"""Offline BUSY/IDLE regression tests (no CDP)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from bridge.adapters.base import AdapterAmbiguity, AgentRole
from bridge.adapters.cursor_snap import classify_busy_timeout, snap_busy_from_visible_stops
from bridge.adapters.simple_mock import SimpleMockAgent
from bridge.engine import BridgeEngine, BridgeState
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER, STOP_MARKER
from bridge.safety import SafetyConfig
from tools.run_live_test import LiveTestSetupError, wait_cursor_seed_ready, write_live_report


class StuckBusyAgent(SimpleMockAgent):
    """Always reports generating until released."""

    def __init__(self, name: str, role: AgentRole, *, script: list[str] | None = None) -> None:
        super().__init__(
            name,
            role,
            script=script or [f"ok {SEND_MARKER}"],
            seed=f"hold {SEND_MARKER}",
            delay=0.05,
        )
        self._stuck = True

    def is_generating(self) -> bool:
        return self._stuck or self._generating

    def release(self) -> None:
        self._stuck = False


class SnapCursorStub:
    """Fake Cursor adapter driven by snapshot dicts (no CDP)."""

    def __init__(self, snaps: list[dict]) -> None:
        self.name = "CursorStub"
        self.role = AgentRole.CURSOR
        self._snaps = list(snaps)
        self._i = 0
        self._last = ""

    def focus(self) -> None:
        return

    def describe(self) -> str:
        return "snap-stub"

    def _current(self) -> dict:
        if self._i < len(self._snaps) - 1:
            self._i += 1
        return self._snaps[min(self._i, len(self._snaps) - 1)]

    def is_generating(self) -> bool:
        return snap_busy_from_visible_stops(self._current())

    def idle_evidence(self) -> dict:
        snap = self._current()
        last = (snap.get("last") or "").strip()
        return {
            "busy": snap_busy_from_visible_stops(snap),
            "busy_reason": snap.get("busyReason") or "",
            "visible_stop_count": int(snap.get("visibleStopCount") or 0),
            "response_len": int(snap.get("lastLen") or len(last)),
            "has_prompt": bool(snap.get("hasPrompt")),
            "last_preview": last[:120],
        }

    def copy_last_response(self) -> str:
        if self.is_generating():
            raise AdapterAmbiguity("busy")
        last = (self._current().get("last") or "").strip()
        self._last = last
        return last

    def paste_and_send(self, text: str) -> None:
        if self.is_generating():
            raise AdapterAmbiguity("busy send refused")


def test_snap_visible_vs_hidden_stop():
    hidden_busy = {"visibleStopCount": 0, "streaming": False}
    visible_busy = {"visibleStopCount": 1, "streaming": True, "busyReason": "visible_stop"}
    assert not snap_busy_from_visible_stops(hidden_busy)
    assert snap_busy_from_visible_stops(visible_busy)


def test_classify_busy_timeout_kinds():
    marked = f"done ping {SEND_MARKER}"
    assert "marked" in classify_busy_timeout(
        still_busy=True,
        response_len=40,
        initial_len=40,
        last_progress_age_s=30.0,
        last_text=marked,
        progress_observed=False,
    )
    assert "progress" in classify_busy_timeout(
        still_busy=True,
        response_len=50,
        initial_len=10,
        last_progress_age_s=2.0,
        last_text="growing",
        progress_observed=True,
    )
    assert "stall" in classify_busy_timeout(
        still_busy=True,
        response_len=20,
        initial_len=20,
        last_progress_age_s=20.0,
        last_text="stuck",
        progress_observed=False,
    )


def test_busy_then_idle_relay():
    a = SimpleMockAgent(
        "A",
        AgentRole.MOCK_A,
        script=[f"pong {SEND_MARKER}"],
        seed=f"ping {SEND_MARKER}",
        delay=0.05,
    )
    b = StuckBusyAgent("B", AgentRole.MOCK_B)

    def release_later() -> None:
        time.sleep(0.25)
        b.release()

    threading.Thread(target=release_later, daemon=True).start()

    lines: list[str] = []
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=2,
            settle_seconds=0.02,
            poll_interval_seconds=0.03,
            generate_timeout_seconds=5,
        ),
        logger=BridgeLogger(on_line=lines.append),
    )
    engine.start()
    deadline = time.time() + 6
    while time.time() < deadline and engine.state not in (BridgeState.STOPPED, BridgeState.PAUSED):
        time.sleep(0.03)
    if engine.state == BridgeState.PAUSED:
        engine.stop("test")
    engine.join(2)
    assert engine.relays >= 1
    assert any("RELAY" in x for x in lines)


def test_continuous_busy_times_out_without_send():
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[], seed=f"ping {SEND_MARKER}", delay=0.01)
    b = StuckBusyAgent("B", AgentRole.MOCK_B)
    lines: list[str] = []
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=2,
            settle_seconds=0.02,
            poll_interval_seconds=0.03,
            generate_timeout_seconds=0.35,
        ),
        logger=BridgeLogger(on_line=lines.append),
    )
    engine.start()
    deadline = time.time() + 3
    while time.time() < deadline and engine.state == BridgeState.RUNNING:
        time.sleep(0.03)
    engine.join(2)
    assert engine.relays == 0
    assert engine.state == BridgeState.PAUSED
    assert any(
        "AMBIGUITY" in x or "suspected_stall" in x or "busy_" in x or "timeout" in x.lower()
        for x in lines
    )
    engine.stop("test cleanup")
    engine.join(2)


def test_engine_logs_distinct_busy_diagnostics():
    a = SimpleMockAgent("A", AgentRole.MOCK_A, script=[], seed=f"x {SEND_MARKER}")
    snaps = [
        {"visibleStopCount": 1, "streaming": True, "last": "part1", "lastLen": 5, "hasPrompt": True},
        {"visibleStopCount": 1, "streaming": True, "last": "part1 longer", "lastLen": 12, "hasPrompt": True},
    ]
    b = SnapCursorStub(snaps)
    lines: list[str] = []
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=2,
            settle_seconds=0.01,
            poll_interval_seconds=0.02,
            generate_timeout_seconds=0.2,
        ),
        logger=BridgeLogger(on_line=lines.append),
    )
    engine.start()
    time.sleep(0.5)
    engine.join(1)
    joined = "\n".join(lines)
    assert "IDLE_WAIT" in joined or "BUSY" in joined
    assert "progress" in joined.lower() or "IDLE_PROGRESS" in joined
    engine.stop("test cleanup")
    engine.join(2)


def test_max_two_relays_round_trip():
    a = SimpleMockAgent(
        "A",
        AgentRole.MOCK_A,
        script=[f"a2 {STOP_MARKER}"],
        seed=f"a1 {SEND_MARKER}",
        delay=0.04,
    )
    b = SimpleMockAgent(
        "B",
        AgentRole.MOCK_B,
        script=[f"b1 {SEND_MARKER}"],
        delay=0.04,
    )
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(max_relays=2, settle_seconds=0.03, poll_interval_seconds=0.03, generate_timeout_seconds=8),
        logger=BridgeLogger(on_line=lambda _: None),
    )
    engine.start()
    deadline = time.time() + 6
    while time.time() < deadline and engine.state not in (BridgeState.STOPPED, BridgeState.PAUSED):
        time.sleep(0.03)
    engine.join(2)
    assert engine.relays <= 2
    assert engine.relays >= 2


def test_seed_timeout_writes_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("tools.run_live_test.ROOT", tmp_path)
    out = tmp_path / "tools" / "live_test_report.json"

    class NeverIdleCursor:
        name = "Cursor"
        role = AgentRole.CURSOR

        def is_generating(self) -> bool:
            return True

        def copy_last_response(self) -> str:
            return "partial"

        def idle_evidence(self) -> dict:
            return {"busy": True, "visible_stop_count": 1, "response_len": 6}

    with pytest.raises(LiveTestSetupError):
        wait_cursor_seed_ready(NeverIdleCursor(), timeout_s=0.15, poll_s=0.05)

    write_live_report({"stage": "cursor_seed", "reason": "timeout", "ok": False})
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["stage"] == "cursor_seed"
    assert data["ok"] is False


def test_wait_cursor_seed_success():
    class ReadyCursor:
        name = "Cursor"
        role = AgentRole.CURSOR
        _busy = True

        def is_generating(self) -> bool:
            return self._busy

        def copy_last_response(self) -> str:
            return "BRIDGE_READY"

        def idle_evidence(self) -> dict:
            return {"busy": self._busy, "visible_stop_count": 0, "response_len": 12}

    c = ReadyCursor()
    threading.Timer(0.1, lambda: setattr(c, "_busy", False)).start()
    ev = wait_cursor_seed_ready(c, timeout_s=2.0, poll_s=0.05)
    assert "BRIDGE_READY" in ev["seed_text_preview"]

def test_fast_seed_without_observing_busy():
    class FastCursor:
        name = 'fast'
        def is_generating(self):
            return False
        def copy_last_response(self):
            return 'BRIDGE_READY'
    assert wait_cursor_seed_ready(FastCursor(), timeout_s=2, poll_s=0.01)


def test_seed_failure_blocks_bootstrap_and_reports(tmp_path, monkeypatch):
    import tools.run_live_test as live
    class Cursor:
        name = 'test'
        def paste_and_send(self, text):
            pass
        def close(self):
            pass
    class Guard:
        baseline = type('Baseline', (), {'title': 'test'})()
        def check(self, step):
            return True
        def begin_action(self, step):
            return None
        def end_action(self, step):
            return True
    monkeypatch.setattr(live, 'ROOT', tmp_path)
    monkeypatch.setattr(live, 'FgGuard', Guard)
    monkeypatch.setattr(live, 'open_fresh_cursor', Cursor)
    def fail_seed(cursor):
        raise live.LiveTestSetupError('cursor_seed', 'timeout', {'busy': True})
    monkeypatch.setattr(live, 'wait_cursor_seed_ready', fail_seed)
    def forbidden_bootstrap():
        pytest.fail('must not bootstrap after seed failure')
    monkeypatch.setattr(live, 'ensure_chatgpt_conversation', forbidden_bootstrap)
    with pytest.raises(SystemExit) as exc:
        live.main()
    assert exc.value.code == 2
    report = json.loads((tmp_path / 'tools/live_test_report.json').read_text(encoding='utf-8'))
    assert report['relays'] == 0 and report['stage'] == 'cursor_seed'


def test_progress_then_stall_or_completed_busy():
    args = dict(still_busy=True, response_len=80, initial_len=0,
                last_progress_age_s=30, progress_observed=True)
    assert 'suspected_stall' in classify_busy_timeout(last_text='partial', **args)
    assert 'stable_marked' in classify_busy_timeout(last_text='done [[BRIDGE:SEND]]', **args)
