"""Offline FG guard policy tests."""

from __future__ import annotations

from bridge.fg_guard import FgGuard, FgSnapshot, should_pause_on_fg_step


def test_should_pause_only_on_send_steps():
    assert should_pause_on_fg_step("before_send:ChatGPT") is True
    assert should_pause_on_fg_step("after_send:Cursor") is True
    assert should_pause_on_fg_step("before_wait:ChatGPT") is False
    assert should_pause_on_fg_step("loop") is False
    assert should_pause_on_fg_step("seed_cursor") is False


def test_fg_guard_still_detects_hwnd_change(monkeypatch):
    snaps = iter(
        [
            FgSnapshot(hwnd=1, title="Game"),
            FgSnapshot(hwnd=2, title="Chrome"),
        ]
    )
    monkeypatch.setattr("bridge.fg_guard.foreground", lambda: next(snaps))
    g = FgGuard()
    assert g.check("before_wait:x") is False
    assert g.changed is True
