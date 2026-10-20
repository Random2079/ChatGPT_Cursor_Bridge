"""Offline tests for log sanitize / export helpers."""

from __future__ import annotations

from datetime import datetime

from bridge.log_export import exportable_log, format_log_line, sanitize_log_text


def test_sanitize_redacts_ws_debugger_urls():
    raw = "cdp ws://127.0.0.1:9222/devtools/browser/abc-SECRET token=abc123"
    out = sanitize_log_text(raw)
    assert "ws://" not in out
    assert "[ws-redacted]" in out
    assert "abc123" not in out
    assert "[redacted]" in out


def test_sanitize_bearer():
    assert "redacted" in sanitize_log_text("Authorization: Bearer eyJhbGciOi.x.y").lower()


def test_format_log_line_adds_timestamp():
    fixed = datetime(2026, 10, 20, 15, 30, 5)
    line = format_log_line("SYS | ERROR | boom", when=fixed)
    assert line.startswith("15:30:05 | ")
    assert "boom" in line


def test_format_preserves_existing_timestamp():
    raw = "12:00:01 | SYS | START | ok"
    assert format_log_line(raw) == raw


def test_exportable_log_header_and_sanitize():
    raw = "12:00:01 | SYS | CDP | ws://127.0.0.1:9226/devtools/page/xyz\nno ts line"
    out = exportable_log(raw)
    assert out.startswith("# ChatGPT_Cursor_Bridge log export")
    assert "ws://" not in out
    assert "[ws-redacted]" in out
    assert "Secrets" in out or "redacted" in out.lower()
