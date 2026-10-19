"""Offline tests for CDP launch/probe helpers (no real Chrome start)."""

from __future__ import annotations

from bridge.cdp import launch


def test_probe_reports_closed_port(monkeypatch):
    monkeypatch.setattr(launch, "port_open", lambda *_a, **_k: False)
    monkeypatch.setattr(launch, "cdp_json_version", lambda *_a, **_k: None)
    p = launch.probe_cdp(9222)
    assert p["listening"] is False
    assert p["cdp_ok"] is False


def test_ensure_does_not_kill_and_documents_cursor(monkeypatch):
    notes_log: list[str] = []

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

    def no_start(**_kw):
        raise AssertionError("must not start chrome in this test")

    monkeypatch.setattr(launch, "start_bridge_chrome", no_start)
    report = launch.ensure_cdp_ready(start_chrome_if_needed=False, log=notes_log.append)
    assert report["chrome_ok"] is False
    assert report["cursor_ok"] is False
    joined = " ".join(report["notes"])
    assert "will not auto-restart Cursor" in joined or "Cursor CDP missing" in joined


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

    def boom(**_k):
        raise AssertionError("should not start chrome when CDP already OK")

    monkeypatch.setattr(launch, "start_bridge_chrome", boom)
    report = launch.ensure_cdp_ready()
    assert report["chrome_ok"] and report["cursor_ok"]
