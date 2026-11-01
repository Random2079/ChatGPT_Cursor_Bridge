"""Offline tests for CDP launch/probe helpers (no real Chrome/Cursor start)."""

from __future__ import annotations

import pytest

from bridge.cdp import launch


def test_probe_reports_closed_port(monkeypatch):
    monkeypatch.setattr(launch, "port_open", lambda *_a, **_k: False)
    monkeypatch.setattr(launch, "cdp_json_version", lambda *_a, **_k: None)
    p = launch.probe_cdp(9222)
    assert p["listening"] is False
    assert p["cdp_ok"] is False


def test_diagnose_not_running_offers_start(monkeypatch):
    monkeypatch.setattr(launch, "probe_cdp", lambda _p: {"cdp_ok": False, "listening": False})
    monkeypatch.setattr(launch, "list_cursor_processes", lambda: [])
    d = launch.diagnose_cursor()
    assert d["state"] == "not_running"
    assert d["action"] == "offer_start"


def test_diagnose_running_without_cdp_offers_restart(monkeypatch):
    monkeypatch.setattr(launch, "probe_cdp", lambda _p: {"cdp_ok": False, "listening": False})
    monkeypatch.setattr(
        launch,
        "list_cursor_processes",
        lambda: [{"pid": 42, "name": "Cursor.exe", "commandline": "Cursor.exe", "has_cdp_flag": False}],
    )
    d = launch.diagnose_cursor()
    assert d["state"] == "running_without_cdp"
    assert d["action"] == "offer_restart"
    assert "НИЧЕГО не убивает" in d["message"] or "не убивает" in d["message"].lower()


def test_diagnose_ready(monkeypatch):
    monkeypatch.setattr(
        launch,
        "probe_cdp",
        lambda _p: {"cdp_ok": True, "listening": True, "browser": "Cursor/1"},
    )
    monkeypatch.setattr(launch, "list_cursor_processes", lambda: [])
    d = launch.diagnose_cursor()
    assert d["state"] == "ready"
    assert d["action"] is None


def test_start_cursor_refuses_if_still_running(monkeypatch):
    monkeypatch.setattr(launch, "cdp_json_version", lambda *_a, **_k: None)
    monkeypatch.setattr(
        launch,
        "list_cursor_processes",
        lambda: [{"pid": 7, "name": "Cursor.exe", "commandline": "x", "has_cdp_flag": False}],
    )

    def boom(*_a, **_k):
        raise AssertionError("must not Popen while Cursor running")

    monkeypatch.setattr(launch.subprocess, "Popen", boom)
    r = launch.start_cursor_with_cdp()
    assert r["started"] is False
    assert "will not kill" in r["error"].lower() or "Close it yourself" in r["error"]


def test_start_cursor_launches_when_idle(monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(launch, "list_cursor_processes", lambda: [])
    monkeypatch.setattr(launch, "find_cursor_exe", lambda: launch.Path(r"C:\fake\Cursor.exe"))

    def fake_popen(args, **_kw):
        calls.append(list(args))

        class _P:
            pass

        return _P()

    # First check: not up; after Popen: up
    states = {"n": 0}

    def version_seq(*_a, **_k):
        states["n"] += 1
        if states["n"] == 1:
            return None
        return {"webSocketDebuggerUrl": "ws://x"}

    monkeypatch.setattr(launch, "port_open", lambda *a: False)
    monkeypatch.setattr(launch, "cdp_json_version", version_seq)
    monkeypatch.setattr(launch.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    r = launch.start_cursor_with_cdp(wait_s=2)
    assert r["cdp_ok"] is True
    assert r["started"] is True
    assert calls and "--remote-debugging-port=9226" in calls[0][1]


def test_ensure_does_not_auto_start_cursor(monkeypatch):
    monkeypatch.setattr(
        launch,
        "probe_cdp",
        lambda port: {
            "port": port,
            "listening": False,
            "cdp_ok": False,
            "browser": None,
            "ws": None,
        },
    )
    monkeypatch.setattr(launch, "list_cursor_processes", lambda: [])
    monkeypatch.setattr(launch, "start_bridge_chrome", lambda **_k: {"started": False, "error": "skip"})

    def boom(**_k):
        raise AssertionError("must not auto-start Cursor")

    monkeypatch.setattr(launch, "start_cursor_with_cdp", boom)
    report = launch.ensure_cdp_ready(start_chrome_if_needed=False)
    assert report["cursor_ok"] is False
    assert report["cursor_diag"]["action"] == "offer_start"


def test_ensure_uses_existing_chrome_cdp(monkeypatch):
    def probe(port):
        if port == 9222:
            return {
                "port": 9222,
                "listening": True,
                "cdp_ok": True,
                "browser": "Chrome/1",
                "ws": "ws://127.0.0.1:9222/devtools/browser/x",
            }
        return {
            "port": 9226,
            "listening": True,
            "cdp_ok": True,
            "browser": "Cursor/1",
            "ws": "ws://127.0.0.1:9226/devtools/browser/y",
        }

    monkeypatch.setattr(launch, "probe_cdp", probe)
    monkeypatch.setattr(launch, "list_cursor_processes", lambda: [])

    def boom(**_k):
        raise AssertionError("should not start chrome when CDP already OK")

    monkeypatch.setattr(launch, "start_bridge_chrome", boom)
    report = launch.ensure_cdp_ready()
    assert report["chrome_ok"] and report["cursor_ok"]
    assert "OK" in report["chrome_status"]
    assert "OK" in report["cursor_status"]


def test_status_label():
    assert launch.status_label(True, port=9222) == "OK :9222"
    assert "not_running" in launch.status_label(False, port=9226, detail="not_running")


def test_start_bridge_chrome_background_flags(monkeypatch):
    calls: list[list[str]] = []
    # First call (already up check) None, then after Popen OK — simulate cold start
    states = {"n": 0}

    def version_seq(*_a, **_k):
        states["n"] += 1
        if states["n"] == 1:
            return None
        return {"webSocketDebuggerUrl": "ws://x"}

    monkeypatch.setattr(launch, "port_open", lambda *a: False)
    monkeypatch.setattr(launch, "cdp_json_version", version_seq)
    monkeypatch.setattr(launch, "find_chrome_exe", lambda: launch.Path(r"C:\fake\chrome.exe"))
    monkeypatch.setattr(
        launch,
        "minimize_bridge_chrome_windows",
        lambda *_a, **_k: {"ok": True, "minimized": 1, "changed": 1},
    )

    def fake_popen(args, **_kw):
        calls.append(list(args))

        class _P:
            pass

        return _P()

    monkeypatch.setattr(launch.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    r = launch.start_bridge_chrome(background=True)
    assert r["started"] is True
    assert calls
    joined = " ".join(calls[0])
    assert "--user-data-dir=" in joined
    assert "--start-minimized" in joined
    assert "--window-position=80,80" in joined
    assert "--window-position=-32000,-32000" not in joined
    assert "--headless" not in joined


def test_start_bridge_chrome_visible_setup_no_minimize(monkeypatch):
    calls: list[list[str]] = []
    states = {"n": 0}
    show_calls: list[dict] = []

    def version_seq(*_a, **_k):
        states["n"] += 1
        if states["n"] == 1:
            return None
        return {"webSocketDebuggerUrl": "ws://x"}

    monkeypatch.setattr(launch, "port_open", lambda *a: False)
    monkeypatch.setattr(launch, "cdp_json_version", version_seq)
    monkeypatch.setattr(launch, "find_chrome_exe", lambda: launch.Path(r"C:\fake\chrome.exe"))
    monkeypatch.setattr(
        launch,
        "show_bridge_chrome_windows",
        lambda *_a, **_k: show_calls.append({"ok": True}) or {"ok": True, "changed": 1, "state": "normal"},
    )
    monkeypatch.setattr(
        launch,
        "minimize_bridge_chrome_windows",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("must not minimize on visible setup")),
    )

    def fake_popen(args, **_kw):
        calls.append(list(args))

        class _P:
            pass

        return _P()

    monkeypatch.setattr(launch.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    r = launch.start_bridge_chrome(background=False)
    assert r["started"] is True
    assert show_calls
    joined = " ".join(calls[0])
    assert "--start-minimized" not in joined
    assert "--window-position=80,80" in joined
    assert "--headless" not in joined


def test_set_bridge_chrome_window_state_normal_and_minimized(monkeypatch):
    calls: list[tuple[str, dict]] = []

    class FakeCdp:
        def __init__(self, *_a, **_k):
            pass

        def call(self, method, params=None):
            calls.append((method, params or {}))
            if method == "Browser.getWindowForTarget":
                return {"windowId": 7}
            return {}

        def close(self):
            pass

    monkeypatch.setattr(launch, "cdp_json_version", lambda *_a, **_k: {"webSocketDebuggerUrl": "ws://x"})
    monkeypatch.setattr(
        "bridge.cdp.client.SyncCdp",
        FakeCdp,
        raising=False,
    )
    # Import path used inside set_bridge_chrome_window_state
    import bridge.cdp.client as client_mod

    monkeypatch.setattr(client_mod, "SyncCdp", FakeCdp)
    monkeypatch.setattr(client_mod, "browser_ws_url", lambda _p: "ws://fake")
    monkeypatch.setattr(
        client_mod,
        "list_targets",
        lambda _p: [{"type": "page", "id": "t1"}],
    )

    shown = launch.show_bridge_chrome_windows(port=9222)
    assert shown["ok"] is True
    assert shown["changed"] == 1
    assert shown["state"] == "normal"
    assert any(
        m == "Browser.setWindowBounds" and p["bounds"].get("windowState") == "normal"
        for m, p in calls
    )
    assert any(
        m == "Browser.setWindowBounds" and p["bounds"].get("left") == 80
        for m, p in calls
    )

    calls.clear()
    hid = launch.minimize_bridge_chrome_windows(port=9222)
    assert hid["ok"] is True
    assert hid["minimized"] == 1
    assert any(
        m == "Browser.setWindowBounds" and p["bounds"].get("windowState") == "minimized"
        for m, p in calls
    )
