"""Persist preferred auto-send / auto-return toggles between ordinary launches.

Process gates (claim/redeem, pin, draft, STOP) stay fail-closed. This file only
remembers the owner's preferred ON/OFF so a restart can re-arm the process
permission — never grants a send by itself.
"""
from __future__ import annotations

import json
from pathlib import Path

from cli_dispatcher.atomic_state import write_state


DEFAULT = dict(auto_send=False, auto_return=False)


def load(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return dict(
        auto_send=bool(data.get('auto_send')),
        auto_return=bool(data.get('auto_return')),
    )


def save(path: Path, *, auto_send: bool | None = None, auto_return: bool | None = None) -> dict:
    current = load(path)
    if auto_send is not None:
        current['auto_send'] = bool(auto_send)
    if auto_return is not None:
        current['auto_return'] = bool(auto_return)
    write_state(Path(path), json.dumps(current, ensure_ascii=False, indent=2))
    return current


def apply_on_startup(path: Path, *, arm_send, arm_return) -> dict:
    """Re-arm process permissions from prefs. Callers keep busy/STOP checks."""
    prefs = load(path)
    if prefs.get('auto_send') and callable(arm_send):
        arm_send()
    if prefs.get('auto_return') and callable(arm_return):
        arm_return()
    return prefs
