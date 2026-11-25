"""Shared response IDs already accepted by either auto-transfer source.

This is not the GPT floor and not the old DOM anchor. It stores ids only.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
_PIN = re.compile(r"[0-9a-f-]{36}\Z", re.I)


def seen(path, pin: str, response_id: str) -> bool:
    if not isinstance(pin, str) or not isinstance(response_id, str):
        return False
    file = Path(path) if path else None
    if file is None or not file.is_file():
        return False
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    rows = data.get("pins") if isinstance(data, dict) else None
    found = rows.get(pin) if isinstance(rows, dict) else None
    return isinstance(found, list) and response_id in found


def remember(path, pin: str, response_id: str) -> bool:
    """Record one id. False means it was already recorded."""
    if not isinstance(pin, str) or not _PIN.fullmatch(pin):
        raise ValueError("invalid_pin")
    if not isinstance(response_id, str) or not _ID.fullmatch(response_id):
        raise ValueError("invalid_response_id")
    if path is None:
        return True
    file = Path(path)
    current: dict = {"version": 1, "pins": {}}
    if file.is_file():
        try:
            loaded = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = None
        if isinstance(loaded, dict) and isinstance(loaded.get("pins"), dict):
            current = loaded
    pins = current.setdefault("pins", {})
    rows = pins.get(pin)
    if not isinstance(rows, list):
        rows = []
    if response_id in rows:
        return False
    rows.append(response_id)
    pins[pin] = rows
    current["version"] = 1
    write_state(file, json.dumps(current, ensure_ascii=False, separators=(",", ":")))
    return True
