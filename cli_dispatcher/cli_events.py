"""Normalize real CLI JSONL into UI events — no fake progress / no hidden CoT."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from cli_dispatcher.activity_protocol import codex_item_activity
from cli_dispatcher.context_lifecycle import codex_usage


@dataclass(frozen=True)
class CliEvent:
    kind: str  # status | stage | tool | error | result | session | message
    summary: str
    detail: str = ""
    provider: str = ""
    elapsed_s: float | None = None
    activity: dict | None = field(default=None, repr=False, compare=False)
    context_usage: dict | None = field(default=None, repr=False, compare=False)

    def line(self) -> str:
        ts = datetime.now().astimezone().strftime("%H:%M:%S")
        parts = [ts, self.kind.upper()]
        if self.provider:
            parts.append(self.provider)
        if self.elapsed_s is not None:
            parts.append(f"{self.elapsed_s:.1f}s")
        head = " | ".join(parts)
        if self.detail:
            return f"{head} | {self.summary} · {self.detail}"
        return f"{head} | {self.summary}"


def _short(text: str, n: int = 120) -> str:
    t = " ".join((text or "").split())
    if len(t) <= n:
        return t
    return t[: n - 1] + "…"


def normalize_codex_event(ev: dict[str, Any], *, provider: str = "Codex") -> CliEvent | None:
    activity = codex_item_activity(ev)
    event = _codex_log_event(ev, provider)
    if event is None:
        return None
    return replace(event, activity=activity, context_usage=codex_usage(ev))


def _codex_log_event(ev: dict[str, Any], provider: str) -> CliEvent | None:
    """Map Codex exec --json events we actually receive. Skip unknown silently? No — stage."""
    et = str(ev.get("type") or "")
    if not et:
        return None

    if et == "thread.started":
        tid = ev.get("thread_id") or ""
        return CliEvent("session", "thread started", str(tid)[:48], provider=provider)

    if et == "turn.started":
        return CliEvent("stage", "turn started", provider=provider)

    if et == "turn.completed":
        return CliEvent("stage", "turn completed", provider=provider)

    if et in ("turn.failed", "error"):
        msg = str(ev.get("message") or ev.get("error") or et)
        return CliEvent("error", "turn/error", _short(msg, 200), provider=provider)

    if et == "item.started":
        item = ev.get("item") or {}
        itype = str(item.get("type") or "item")
        # Tool-ish items only — not inventing progress for reasoning.
        if itype in (
            "command_execution",
            "file_change",
            "mcp_tool_call",
            "web_search",
            "tool_call",
        ):
            cmd = item.get("command") or item.get("path") or item.get("name") or ""
            return CliEvent("tool", f"start {itype}", _short(str(cmd), 160), provider=provider)
        if itype == "agent_message":
            return CliEvent("stage", "assistant writing", provider=provider)
        return CliEvent("stage", f"item start: {itype}", provider=provider)

    if et == "item.completed":
        item = ev.get("item") or {}
        itype = str(item.get("type") or "item")
        if itype == "agent_message":
            preview = _short(str(item.get("text") or ""), 80)
            return CliEvent("message", "assistant message", preview, provider=provider)
        if itype in (
            "command_execution",
            "file_change",
            "mcp_tool_call",
            "web_search",
            "tool_call",
        ):
            extra = item.get("command") or item.get("path") or item.get("status") or ""
            exit_c = item.get("exit_code")
            detail = _short(str(extra), 140)
            if exit_c is not None:
                detail = f"exit={exit_c} {detail}".strip()
            return CliEvent("tool", f"done {itype}", detail, provider=provider)
        return CliEvent("stage", f"item done: {itype}", provider=provider)

    # Visible but honest: unknown types as stage name only (no fake %).
    if et.startswith("item.") or et.startswith("turn.") or et.startswith("thread."):
        return CliEvent("stage", et, provider=provider)
    return CliEvent("stage", et, provider=provider)


def normalize_cursor_event(ev: dict[str, Any], *, provider: str = "Cursor") -> CliEvent | None:
    et = str(ev.get("type") or "")
    if not et:
        return None

    if et == "system" and ev.get("subtype") == "init":
        sid = str(ev.get("session_id") or "")
        return CliEvent("session", "init", sid[:48], provider=provider)

    if et in ("tool_call", "tool_result", "tool-call", "tool-result"):
        name = (
            ev.get("name")
            or ev.get("toolName")
            or (ev.get("tool_call") or {}).get("name")
            or et
        )
        subtype = ev.get("subtype") or ""
        return CliEvent(
            "tool",
            f"{et} {subtype}".strip(),
            _short(str(name), 160),
            provider=provider,
        )

    # stream-json sometimes nests tools under assistant / user
    if et == "assistant":
        return CliEvent("stage", "assistant output", provider=provider)

    if et == "user":
        return CliEvent("stage", "user message ack", provider=provider)

    if et == "result":
        if ev.get("is_error"):
            return CliEvent(
                "error",
                "result error",
                _short(str(ev.get("result") or "error"), 200),
                provider=provider,
            )
        dur = ev.get("duration_ms")
        elapsed = (float(dur) / 1000.0) if isinstance(dur, (int, float)) else None
        preview = _short(str(ev.get("result") or "ok"), 80)
        return CliEvent("result", "done", preview, provider=provider, elapsed_s=elapsed)

    if et == "error":
        return CliEvent(
            "error",
            "error",
            _short(str(ev.get("message") or ev.get("error") or ev), 200),
            provider=provider,
        )

    return CliEvent("stage", et, provider=provider)


def turn_result_event(
    *,
    provider: str,
    text: str,
    error: str | None,
    stopped: bool,
    elapsed_s: float,
) -> CliEvent:
    if stopped:
        return CliEvent("result", "stopped", provider=provider, elapsed_s=elapsed_s)
    if error and not (text or "").strip():
        return CliEvent("error", "failed", _short(error, 200), provider=provider, elapsed_s=elapsed_s)
    return CliEvent(
        "result",
        "completed",
        _short(text, 80) if text else "(empty)",
        provider=provider,
        elapsed_s=elapsed_s,
    )


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
