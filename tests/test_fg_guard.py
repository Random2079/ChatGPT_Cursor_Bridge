"""Offline FG steal vs voluntary switch tests."""

from __future__ import annotations

from bridge.fg_guard import (
    FgGuard,
    FgSnapshot,
    focus_stolen_during_action,
    is_send_begin_step,
    is_send_end_step,
)


def test_step_classifiers():
    assert is_send_begin_step("before_send:Cursor")
    assert is_send_end_step("after_send:ChatGPT")
    assert not is_send_begin_step("before_wait:x")
    assert not is_send_end_step("loop")


def test_voluntary_same_hwnd_not_steal():
    a = FgSnapshot(1, "Chrome Yomi")
    assert focus_stolen_during_action(a, FgSnapshot(1, "Chrome Yomi")) is False


def test_steal_when_hwnd_changes_during_action():
    pre = FgSnapshot(10, "Chrome Yomi")
    post = FgSnapshot(20, "ChatGPT - Google Chrome")
    assert focus_stolen_during_action(pre, post) is True


def _guard_with_snaps(monkeypatch, snaps: list[FgSnapshot]) -> FgGuard:
    it = iter(snaps)
    monkeypatch.setattr("bridge.fg_guard.foreground", lambda: next(it))
    return FgGuard()


def test_begin_end_no_pause_if_user_stays_on_anime(monkeypatch):
    # __init__ baseline + begin + end
    g = _guard_with_snaps(
        monkeypatch,
        [
            FgSnapshot(1, "Bridge"),
            FgSnapshot(5, "Chrome Yomi"),
            FgSnapshot(5, "Chrome Yomi"),
        ],
    )
    g.begin_action("before_send:Cursor")
    assert g.end_action("after_send:Cursor") is True
    assert g.changed is False


def test_begin_end_detects_bridge_steal(monkeypatch):
    g = _guard_with_snaps(
        monkeypatch,
        [
            FgSnapshot(1, "Bridge"),
            FgSnapshot(5, "Chrome Yomi"),
            FgSnapshot(9, "Cursor Agents"),
        ],
    )
    g.begin_action("before_send:x")
    assert g.end_action("after_send:x") is False
    assert g.changed is True
    assert "steal" in g.events[-1]


def test_voluntary_alt_tab_before_send_is_not_steal(monkeypatch):
    """User already on anime when send starts; still there after — not a Bridge steal."""
    g = _guard_with_snaps(
        monkeypatch,
        [
            FgSnapshot(1, "Bridge GUI"),
            FgSnapshot(2, "Chrome Yomi"),  # check / begin
            FgSnapshot(2, "Chrome Yomi"),  # begin again if needed
            FgSnapshot(2, "Chrome Yomi"),  # end
        ],
    )
    assert g.baseline.hwnd == 1
    assert g.check("before_wait") is False  # differs from baseline — WARN only in app
    g.begin_action("before_send:Cursor")
    assert g.end_action("after_send:Cursor") is True
