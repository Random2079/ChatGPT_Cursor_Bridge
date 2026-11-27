"""The only auto-transfer source is the Chrome extension. GitHub Issues is not wired."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

SOURCES = ("extension",)


def read_source(path) -> str:
    file = Path(path)
    if not file.is_file():
        return "extension"
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "extension"
    source = data.get("source") if isinstance(data, dict) else None
    return "extension" if source == "extension" else "extension"


def write_source(path, source: str) -> str:
    if source not in SOURCES:
        raise ValueError("Неизвестный источник автопередачи")
    write_state(Path(path), json.dumps({"version": 1, "source": source}, ensure_ascii=False))
    return source


def inbox_view(config_path) -> dict:
    """Read the experimental inbox. Never creates it and never sends."""
    empty = dict(installed=False, recording=False, pin_match=False, captured=0, pending=0, uncertain=0, pin=None)
    file = Path(config_path) if config_path else None
    if file is None or not file.is_file():
        return empty
    try:
        config = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    pin = config.get("pin") if isinstance(config, dict) else None
    inbox = config.get("inbox") if isinstance(config, dict) else None
    if not isinstance(pin, str) or not isinstance(inbox, str) or not Path(inbox).is_file():
        return dict(empty, installed=True, pin=pin if isinstance(pin, str) else None)
    db = None
    try:
        db = sqlite3.connect(Path(inbox).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        db.row_factory = sqlite3.Row
        source = db.execute("SELECT pin, doc, lease FROM source WHERE id=1").fetchone()
        counts = {row["state"]: row["n"] for row in db.execute(
            "SELECT state, COUNT(*) AS n FROM events GROUP BY state")}
    except sqlite3.Error:
        return dict(empty, installed=True)
    finally:
        if db is not None:
            db.close()
    recording = source is not None and bool(source["lease"]) and source["pin"] == pin
    return dict(
        installed=True,
        recording=recording,
        pin_match=recording,
        captured=int(counts.get("captured") or 0),
        pending=int(counts.get("pending") or 0),
        uncertain=int(counts.get("uncertain") or 0),
        pin=pin,
    )


def extension_poll(view: dict) -> dict:
    ready = view.get("recording") is True and view.get("pin_match") is True
    return dict(
        transfer_source="extension",
        extension=view,
        observing=False,
        baseline_required=False,
        ordering_status="extension",
        observer_ready=ready,
        source_ready=ready,
        live_available=False,
        preview=None,
        error="",
        connection_error="",
        state="watching" if ready else "disconnected",
        cursor_transport="acp",
        project_busy=False,
        gpt_boundary_found=None,
    )
