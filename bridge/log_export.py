"""Sanitize and export Bridge GUI log text (no secrets / CDP debugger URLs)."""

from __future__ import annotations

import re
from datetime import datetime

# Redact common secret-ish patterns and CDP debugger endpoints.
_REDACT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"ws://[^\s\"']+", re.I), "[ws-redacted]"),
    (re.compile(r"wss://[^\s\"']+", re.I), "[ws-redacted]"),
    (re.compile(r"devtools://[^\s\"']+", re.I), "[devtools-redacted]"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|token|secret|password|authorization)\b\s*[:=]\s*\S+"
        ),
        r"\1=[redacted]",
    ),
    (
        re.compile(r"(?i)bearer\s+[a-z0-9._\-]+"),
        "Bearer [redacted]",
    ),
]


def sanitize_log_text(text: str) -> str:
    out = text or ""
    for pat, repl in _REDACT_PATTERNS:
        out = pat.sub(repl, out)
    return out


def format_log_line(message: str, *, when: datetime | None = None) -> str:
    """Ensure a timestamp prefix; keep existing HH:MM:SS | … lines as-is."""
    msg = (message or "").rstrip("\n")
    if re.match(r"^\d{2}:\d{2}:\d{2}\s*\|", msg):
        return msg
    ts = (when or datetime.now()).strftime("%H:%M:%S")
    return f"{ts} | {msg}"


def exportable_log(raw_widget_text: str) -> str:
    """Full log ready for clipboard/file: timestamps preserved, secrets stripped."""
    lines = []
    for line in (raw_widget_text or "").splitlines():
        lines.append(sanitize_log_text(format_log_line(line)))
    body = "\n".join(lines)
    if body and not body.endswith("\n"):
        body += "\n"
    header = (
        f"# ChatGPT_Cursor_Bridge log export {datetime.now().isoformat(timespec='seconds')}\n"
        "# Secrets / ws debugger URLs redacted.\n"
    )
    return header + body
