"""Clipboard helpers used only while a bridge session is active."""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Iterator

import pyperclip


@contextmanager
def session_clipboard() -> Iterator[None]:
    """Snapshot clipboard at session start; restore on exit when possible."""
    previous = ""
    try:
        previous = pyperclip.paste() or ""
    except Exception:
        previous = ""
    try:
        yield
    finally:
        try:
            pyperclip.copy(previous)
        except Exception:
            pass


def read_clipboard() -> str:
    try:
        return pyperclip.paste() or ""
    except Exception:
        return ""


def write_clipboard(text: str) -> None:
    pyperclip.copy(text or "")


def wait_clipboard_change(
    previous: str,
    *,
    timeout: float = 3.0,
    poll: float = 0.05,
) -> str | None:
    """Wait until clipboard content differs from previous. None on timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = read_clipboard()
        if current != previous:
            return current
        time.sleep(poll)
    return None
