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


def test_diagnose_running_without_cdp_is_unsupported_not_restart_loop(monkeypatch):
    monkeypatch.setattr(launch, "probe_cdp", lambda _p: {"cdp_ok": False, "listening": False})
    monkeypatch.setattr(
        launch,
        "list_cursor_processes",
        lambda: [{"pid": 42, "name": "Cursor.exe", "executable": r"C:\Users\Me\Cursor.exe",
                  "commandline": "Cursor.exe", "has_cdp_flag": False}],
    )
    monkeypatch.setattr(launch, "find_cursor_exe", lambda: launch.Path(r"C:\Users\Me\Cursor.exe"))
    d = launch.diagnose_cursor()
    assert d["state"] == "desktop_cdp_unsupported"
    assert d["action"] is None
    assert "CLI/ACP" in d["message"] or "не поддержан" in d["message"].lower()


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


def test_diagnose_reports_different_running_install(monkeypatch):
    monkeypatch.setattr(launch, "probe_cdp", lambda _p: {"cdp_ok": True, "listening": True})
    monkeypatch.setattr(launch, "find_cursor_exe", lambda: launch.Path(r"C:\Users\Me\Cursor.exe"))
    monkeypatch.setattr(launch, "list_cursor_processes", lambda: [{
        "pid": 42, "name": "Cursor.exe", "executable": r"C:\Program Files\Cursor\Cursor.exe",
        "commandline": r'"C:\Program Files\Cursor\Cursor.exe" --remote-debugging-port=9226',
        "has_cdp_flag": True,
    }])
    d = launch.diagnose_cursor()
    assert d["state"] == "wrong_install"
    assert d["action"] == "offer_restart"
    assert "пользовательскую установку" in d["message"]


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
            pid = 9001

            def poll(self):
                return None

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


def test_start_cursor_reports_process_exiting_before_cdp(monkeypatch):
    monkeypatch.setattr(launch, "cdp_json_version", lambda *_a, **_k: None)
    monkeypatch.setattr(launch, "list_cursor_processes", lambda: [])
    monkeypatch.setattr(launch, "find_cursor_exe", lambda: launch.Path(r"C:\fake\Cursor.exe"))

    class Exited:
        def poll(self):
            return 1

    monkeypatch.setattr(launch.subprocess, "Popen", lambda *_a, **_k: Exited())
    result = launch.start_cursor_with_cdp(wait_s=2)
    assert result["started"] is False
    assert result["cdp_ok"] is False
    assert "завершился" in result["error"]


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
            pid = 4242

        return _P()

    monkeypatch.setattr(launch.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    launch._clear_chrome_ownership()
    r = launch.start_bridge_chrome(background=True)
    assert r["started"] is True
    assert r["owned"] is True
    assert r["pid"] == 4242
    assert launch.chrome_ownership_snapshot().owned is True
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
            pid = 5252

        return _P()

    monkeypatch.setattr(launch.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    launch._clear_chrome_ownership()
    r = launch.start_bridge_chrome(background=False)
    assert r["started"] is True
    assert r["owned"] is True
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


def test_attach_existing_chrome_is_not_owned(monkeypatch):
    """Scenario: attach to pre-existing CDP — close must not kill it."""
    launch._clear_chrome_ownership()
    monkeypatch.setattr(
        launch,
        "cdp_json_version",
        lambda *_a, **_k: {"webSocketDebuggerUrl": "ws://x"},
    )

    def boom(*_a, **_k):
        raise AssertionError("must not Popen when CDP already up")

    monkeypatch.setattr(launch.subprocess, "Popen", boom)
    r = launch.start_bridge_chrome(background=True)
    assert r["already"] is True
    assert r["owned"] is False
    assert launch.chrome_ownership_snapshot().owned is False
    logs: list[str] = []
    stop = launch.stop_owned_bridge_chrome(log=logs.append)
    assert stop["stopped"] is False
    assert stop["reason"] == "not_owned"
    assert any("not Bridge-owned" in m for m in logs)


def test_stop_owned_skips_when_not_owned(monkeypatch):
    launch._clear_chrome_ownership()
    monkeypatch.setattr(launch, "list_bridge_chrome_processes", lambda *_a, **_k: [{"pid": 1}])
    monkeypatch.setattr(
        launch,
        "_terminate_process_tree",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("must not kill")),
    )
    monkeypatch.setattr(
        launch,
        "_cdp_browser_close",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("must not close")),
    )
    r = launch.stop_owned_bridge_chrome()
    assert r["reason"] == "not_owned"
    assert r["stopped"] is False


def test_cold_start_close_stops_owned_chrome(monkeypatch, tmp_path):
    """Scenario: Bridge launches Chrome → close terminates owned endpoint only."""
    launch._clear_chrome_ownership()
    profile = tmp_path / "bridge-profile"
    states = {"n": 0}

    def version_seq(*_a, **_k):
        states["n"] += 1
        # start: first None then up; stop: Browser.close path sees up once then down
        if states["n"] == 1:
            return None
        if states["n"] <= 3:
            return {"webSocketDebuggerUrl": "ws://x"}
        return None

    monkeypatch.setattr(launch, "port_open", lambda *a: False)
    monkeypatch.setattr(launch, "cdp_json_version", version_seq)
    monkeypatch.setattr(launch, "find_chrome_exe", lambda: launch.Path(r"C:\fake\chrome.exe"))
    monkeypatch.setattr(
        launch,
        "minimize_bridge_chrome_windows",
        lambda *_a, **_k: {"ok": True, "minimized": 1, "changed": 1},
    )

    class _P:
        pid = 6060

    monkeypatch.setattr(launch.subprocess, "Popen", lambda *_a, **_k: _P())
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    started = launch.start_bridge_chrome(port=9222, profile=profile, background=True)
    assert started["started"] and started["owned"] and started["pid"] == 6060

    procs = {
        "alive": [
            {
                "pid": 6060,
                "commandline": (
                    f'chrome.exe --remote-debugging-port=9222 --user-data-dir="{profile}"'
                ),
            }
        ]
    }

    def list_procs(*_a, **_k):
        return list(procs["alive"])

    monkeypatch.setattr(launch, "list_bridge_chrome_processes", list_procs)
    monkeypatch.setattr(launch, "_cdp_browser_close", lambda _p: {"ok": True})

    def after_close_empty(*_a, **_k):
        procs["alive"] = []
        return []

    # First list in stop sees procs; after Browser.close wait loop uses list again.
    calls = {"n": 0}

    def list_seq(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            return list(procs["alive"])
        procs["alive"] = []
        return []

    monkeypatch.setattr(launch, "list_bridge_chrome_processes", list_seq)
    kill_calls: list[dict] = []

    def no_kill(*_a, **_k):
        kill_calls.append({"bad": True})
        raise AssertionError("graceful close should not need taskkill")

    monkeypatch.setattr(launch, "_terminate_process_tree", no_kill)
    logs: list[str] = []
    stopped = launch.stop_owned_bridge_chrome(port=9222, profile=profile, wait_s=2, log=logs.append)
    assert stopped["stopped"] is True
    assert stopped["reason"] == "graceful"
    assert stopped["port_free"] is True
    assert launch.chrome_ownership_snapshot().owned is False
    assert not kill_calls
    assert any("stopped" in m.lower() or "Browser.close" in m for m in logs)


def test_relaunch_after_teardown_can_start_again(monkeypatch, tmp_path):
    """Scenario: after owned teardown, a new start may launch Chrome again."""
    launch._clear_chrome_ownership()
    profile = tmp_path / "p"
    up = {"v": False}
    procs: list[dict] = []

    monkeypatch.setattr(launch, "port_open", lambda *_a, **_k: False)
    monkeypatch.setattr(
        launch,
        "cdp_json_version",
        lambda *_a, **_k: {"webSocketDebuggerUrl": "ws://x"} if up["v"] else None,
    )
    monkeypatch.setattr(launch, "find_chrome_exe", lambda: launch.Path(r"C:\fake\chrome.exe"))
    monkeypatch.setattr(
        launch,
        "minimize_bridge_chrome_windows",
        lambda *_a, **_k: {"ok": True, "changed": 1, "minimized": 1},
    )
    pids = {"n": 0}

    def fake_popen(*_a, **_k):
        pids["n"] += 1
        up["v"] = True
        procs[:] = [{"pid": 7000 + pids["n"], "commandline": "bridge-chrome"}]

        class _P:
            pid = 7000 + pids["n"]

        return _P()

    monkeypatch.setattr(launch.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    monkeypatch.setattr(launch, "list_bridge_chrome_processes", lambda *_a, **_k: list(procs))

    def browser_close(_port):
        up["v"] = False
        procs.clear()
        return {"ok": True}

    monkeypatch.setattr(launch, "_cdp_browser_close", browser_close)

    r1 = launch.start_bridge_chrome(port=9333, profile=profile, background=True)
    assert r1["owned"] and r1["pid"] == 7001

    stop = launch.stop_owned_bridge_chrome(port=9333, profile=profile, wait_s=2)
    assert stop["stopped"] is True
    assert launch.chrome_ownership_snapshot().owned is False

    r2 = launch.start_bridge_chrome(port=9333, profile=profile, background=True)
    assert r2["started"] is True
    assert r2["owned"] is True
    assert r2["pid"] == 7002


def test_stop_owned_refuses_foreign_endpoint(monkeypatch, tmp_path):
    """Owned flag set but live endpoint is not Bridge profile — never kill."""
    launch._clear_chrome_ownership()
    launch._record_launched_chrome(pid=9999, port=9222, profile=tmp_path / "bridge")
    monkeypatch.setattr(launch, "list_bridge_chrome_processes", lambda *_a, **_k: [])
    monkeypatch.setattr(
        launch,
        "cdp_json_version",
        lambda *_a, **_k: {"webSocketDebuggerUrl": "ws://foreign"},
    )
    monkeypatch.setattr(launch, "port_open", lambda *_a, **_k: True)

    def boom(*_a, **_k):
        raise AssertionError("must not kill foreign chrome")

    monkeypatch.setattr(launch, "_terminate_process_tree", boom)
    monkeypatch.setattr(launch, "_cdp_browser_close", boom)
    logs: list[str] = []
    r = launch.stop_owned_bridge_chrome(port=9222, profile=tmp_path / "bridge", log=logs.append)
    assert r["stopped"] is False
    assert r["reason"] == "foreign_or_mismatch"
    assert any("refusing kill" in m for m in logs)
    assert launch.chrome_ownership_snapshot().owned is False


def test_stop_owned_terminates_only_verified_pids(monkeypatch, tmp_path):
    """If Browser.close fails, terminate only Bridge-profile PIDs — never image name."""
    launch._clear_chrome_ownership()
    profile = tmp_path / "bridge"
    launch._record_launched_chrome(pid=111, port=9222, profile=profile)
    alive = [
        {
            "pid": 111,
            "commandline": f'chrome.exe --remote-debugging-port=9222 --user-data-dir="{profile}"',
        }
    ]
    monkeypatch.setattr(launch, "list_bridge_chrome_processes", lambda *_a, **_k: list(alive))
    monkeypatch.setattr(
        launch,
        "cdp_json_version",
        lambda *_a, **_k: {"webSocketDebuggerUrl": "ws"} if alive else None,
    )
    monkeypatch.setattr(launch, "port_open", lambda *_a, **_k: bool(alive))
    monkeypatch.setattr(launch, "_cdp_browser_close", lambda _p: {"ok": False, "error": "boom"})
    monkeypatch.setattr(launch.time, "sleep", lambda _s: None)
    kills: list[tuple[int, bool]] = []

    def term(pid, *, force=False):
        kills.append((pid, force))
        if force:
            alive.clear()
        return {"ok": True, "pid": pid, "forced": force}

    monkeypatch.setattr(launch, "_terminate_process_tree", term)
    monkeypatch.setattr(launch, "_pid_alive", lambda _pid: bool(alive))
    r = launch.stop_owned_bridge_chrome(port=9222, profile=profile, wait_s=0.01)
    assert r["stopped"] is True
    assert r["reason"] == "terminated"
    assert kills and all(pid == 111 for pid, _ in kills)
    assert any(force for _, force in kills)
