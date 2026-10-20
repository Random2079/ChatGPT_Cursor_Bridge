"""Plain-text transcripts for copy/paste to coordinator agents."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from cli_dispatcher.session_store import ChatMessage, default_data_dir


def logs_dir() -> Path:
    d = default_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def format_messages(messages: list[ChatMessage], *, header: str = "") -> str:
    lines: list[str] = []
    if header:
        lines.append(header.rstrip())
        lines.append("")
    for m in messages:
        who = m.provider or m.role
        if m.role == "user":
            who = "You"
        elif m.role in ("system", "error"):
            who = "sys"
        lines.append(f"{who}: {m.text}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_snapshot(
    *,
    mode: str,
    status: str,
    sessions: str,
    messages: list[ChatMessage],
) -> Path:
    """Write timestamped log + overwrite latest.txt. Returns path to stamped file."""
    now = datetime.now(timezone.utc).astimezone()
    stamp = now.strftime("%Y%m%d_%H%M%S")
    safe_mode = "".join(c if c.isalnum() or c in "-_" else "_" for c in mode)
    path = logs_dir() / f"{stamp}_{safe_mode}.txt"
    header = (
        f"# CLI Chat Dispatcher transcript\n"
        f"# utc={now.astimezone(timezone.utc).isoformat()}\n"
        f"# mode={mode}\n"
        f"# status={status}\n"
        f"# sessions={sessions}\n"
    )
    body = format_messages(messages, header=header)
    path.write_text(body, encoding="utf-8")
    latest = logs_dir() / "latest.txt"
    latest.write_text(body, encoding="utf-8")
    report = logs_dir() / "latest_agent_report.txt"
    report.write_text(
        _agent_report(mode=mode, status=status, sessions=sessions, messages=messages),
        encoding="utf-8",
    )
    return path


def _agent_report(
    *,
    mode: str,
    status: str,
    sessions: str,
    messages: list[ChatMessage],
) -> str:
    turns = [m for m in messages if m.role == "assistant"]
    errors = [m for m in messages if m.role == "system" and "error" in m.text.lower()]
    stopped = any("stop" in (m.text or "").lower() for m in messages if m.role == "system")
    ok = (not errors) and (not stopped) and bool(turns)
    verdict = "PASS" if ok else "FAIL/PARTIAL"
    lines = [
        "# Agent report — CLI Chat Dispatcher",
        f"verdict: {verdict}",
        f"mode: {mode}",
        f"status: {status}",
        f"sessions: {sessions}",
        f"assistant_turns: {len(turns)}",
        f"errors: {len(errors)}",
        "",
        "## Transcript",
        format_messages(messages).rstrip(),
        "",
    ]
    return "\n".join(lines)
