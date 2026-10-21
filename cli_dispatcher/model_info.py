"""Discover configured / reported model names — never invent."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any


UNKNOWN = "unknown"


def read_codex_config_model(config_path: Path | None = None) -> str | None:
    """Parse ``model = "…"`` from Codex config.toml if present."""
    path = config_path or (Path.home() / ".codex" / "config.toml")
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # Prefer top-level model = "…" (first unscoped assignment near file start).
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#") or not s:
            continue
        if s.startswith("["):
            # entered a table — stop looking for bare top-level model
            # (but allow if we haven't found yet and table is [desktop] etc.
            # Only accept model before any [section] OR under no section.
            break
        m = re.match(r'^model\s*=\s*"([^"]+)"\s*$', s)
        if m:
            return m.group(1).strip() or None
        m = re.match(r"^model\s*=\s*'([^']+)'\s*$", s)
        if m:
            return m.group(1).strip() or None
    # Fallback: first model = anywhere (some installs only set under tables)
    m = re.search(r'(?m)^\s*model\s*=\s*"([^"]+)"\s*$', text)
    if m:
        return m.group(1).strip() or None
    return None


def read_cursor_env_model() -> str | None:
    """Cursor may expose model via env; never invent a default name."""
    for key in ("CURSOR_AGENT_MODEL", "CURSOR_MODEL", "AGENT_MODEL"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    return None


def extract_model_from_event(ev: dict[str, Any]) -> str | None:
    """Pull model id from a CLI JSONL event if the field exists."""
    if not isinstance(ev, dict):
        return None
    for key in ("model", "model_id", "modelId", "model_name"):
        val = ev.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for nest in ("message", "item", "info", "data"):
        sub = ev.get(nest)
        if isinstance(sub, dict):
            for key in ("model", "model_id", "modelId", "model_name"):
                val = sub.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    return None


def resolve_display_model(
    *,
    provider: str,
    event_model: str | None = None,
    config_model: str | None = None,
) -> str:
    """Prefer live event model, then config/env; else ``unknown``."""
    if event_model and event_model.strip():
        return event_model.strip()
    if config_model and config_model.strip():
        return config_model.strip()
    # Provider-specific config lookup only when caller didn't pass config_model
    if provider == "Codex":
        cfg = read_codex_config_model()
        if cfg:
            return cfg
    if provider == "Cursor":
        env_m = read_cursor_env_model()
        if env_m:
            return env_m
    return UNKNOWN
