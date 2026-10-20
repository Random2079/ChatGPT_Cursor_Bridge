"""Offline FG steal vs voluntary switch tests."""

from __future__ import annotations

import inspect

from bridge.adapters.cdp_chatgpt import _PAGE_STATE_JS
from bridge.adapters.chatgpt_send_js import CLICK_SEND_JS_TMPL as CG_CLICK, INSERT_JS_TMPL as CG_INSERT
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.cdp_cursor import (
    _CLICK_SEND_JS,
    _INSERT_JS_TMPL,
    _READ_JS,
)
from bridge.adapters.cdp_cursor import CursorCdpAdapter
from bridge.fg_guard import (
    OS_FOREGROUND_APIS,
    FgGuard,
    FgSnapshot,
    fg_step_logs,
    focus_stolen_during_action,
    format_fg_probe,
    is_send_begin_step,
    is_send_end_step,
    js_activation_calls,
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


def test_diag_logs_hwnd_pid_title_time_around_send(monkeypatch):
    g = _guard_with_snaps(
        monkeypatch,
        [
            FgSnapshot(1, "Bridge", pid=10, taken_at="t0"),
            FgSnapshot(7, "Cursor Agents", pid=20, taken_at="t1"),
            FgSnapshot(8, "Bridge test - Google Chrome", pid=30, taken_at="t2"),
        ],
    )
    before = fg_step_logs(g, "before_send:ChatGPT:Bridge test")
    after = fg_step_logs(g, "after_send:ChatGPT:Bridge test")
    assert before == [
        (
            "FG_DIAG",
            "before_send:ChatGPT:Bridge test: hwnd=7 pid=20 title='Cursor Agents' at=t1",
            False,
        )
    ]
    assert after[0] == (
        "FG_DIAG",
        "after_send:ChatGPT:Bridge test: hwnd=8 pid=30 title='Bridge test - Google Chrome' at=t2",
        False,
    )
    assert after[1][0] == "FG_STEAL"
    assert after[1][2] is True
    assert "Cursor Agents" in after[1][1]
    assert "Bridge test - Google Chrome" in after[1][1]
    assert all("FG_STEAL" not in line for line in g.probes)
    probe = format_fg_probe("before_send:x", FgSnapshot(7, "Cursor Agents", pid=20, taken_at="t1"))
    assert "hwnd=7" in probe and "pid=20" in probe and "at=t1" in probe


def test_same_hwnd_diag_does_not_pause(monkeypatch):
    g = _guard_with_snaps(
        monkeypatch,
        [
            FgSnapshot(1, "Bridge", pid=1, taken_at="t0"),
            FgSnapshot(5, "Cursor Agents", pid=9, taken_at="t1"),
            FgSnapshot(5, "Cursor Agents", pid=9, taken_at="t2"),
        ],
    )
    fg_step_logs(g, "before_send:ChatGPT")
    after = fg_step_logs(g, "after_send:ChatGPT")
    assert [item[0] for item in after] == ["FG_DIAG"]
    assert after[0][2] is False
    assert g.changed is False


def test_wait_mismatch_warns_without_pause(monkeypatch):
    g = _guard_with_snaps(
        monkeypatch,
        [
            FgSnapshot(1, "Bridge", pid=1, taken_at="t0"),
            FgSnapshot(2, "Game", pid=4, taken_at="t1"),
        ],
    )
    logs = fg_step_logs(g, "before_wait:Cursor")
    assert logs == [("FG_WARN", g.events[-1], False)]


def test_send_js_can_activate_host_python_does_not_call_os_focus():
    """Inventory only. Does not prove the 17:00 steal, and does not disable the guard."""
    cg_hits = js_activation_calls(CG_INSERT) + js_activation_calls(CG_CLICK)
    cu_insert = js_activation_calls(_INSERT_JS_TMPL)
    cu_click = js_activation_calls(_CLICK_SEND_JS)
    assert ".focus(" in cg_hits and ".click(" in cg_hits
    assert ".focus(" in cu_insert
    assert ".click(" in cu_click
    assert js_activation_calls(_PAGE_STATE_JS) == []
    assert js_activation_calls(_READ_JS) == []

    src = "\n".join(
        inspect.getsource(fn)
        for fn in (
            ChatGPTCdpAdapter.paste_and_send,
            ChatGPTCdpAdapter.focus,
            CursorCdpAdapter.paste_and_send,
            CursorCdpAdapter.focus,
        )
    )
    for api in OS_FOREGROUND_APIS:
        assert api not in src
    assert "click_aria_label" not in src
    assert "SetForegroundWindow" not in src
