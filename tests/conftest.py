"""Keep every offline test journal separate from the installation journal."""
from __future__ import annotations

import pytest

from bridge.send_journal import set_journal_path


@pytest.fixture(autouse=True)
def isolated_send_journal(tmp_path, monkeypatch):
    path = tmp_path / "send_journal.sqlite3"
    monkeypatch.delenv("BRIDGE_SEND_JOURNAL_PATH", raising=False)
    set_journal_path(path)
    # Mock journals are isolated per test too; production still uses work/mock-sessions.
    monkeypatch.setattr("bridge.mock_journal.default_journal_path", lambda: tmp_path / "work" / "live.sqlite3")
    try:
        yield path
    finally:
        set_journal_path(None)
