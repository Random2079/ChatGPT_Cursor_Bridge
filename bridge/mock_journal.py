"""Per-run isolated send journal for proven mock adapters only."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Iterable

from bridge.adapters.base import AgentAdapter
from bridge.adapters.mock import MockAgentAdapter
from bridge.adapters.simple_mock import SimpleMockAgent
from bridge.send_journal import SendJournal, default_journal_path

_PROVEN_MOCK_TYPES = (SimpleMockAgent, MockAgentAdapter)


def adapters_are_proven_mock(*adapters: AgentAdapter) -> bool:
    """True only for headless/Tk mock adapters — never CDP/live classes."""
    return bool(adapters) and all(type(a) in _PROVEN_MOCK_TYPES for a in adapters)


def mock_session_journal_path(session_id: str | None = None) -> Path:
    repo = default_journal_path().parent.parent
    sid = session_id or uuid.uuid4().hex
    if not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
        raise ValueError("mock session id must be a simple name")
    return (repo / "work" / "mock-sessions" / sid / "journal.sqlite3").resolve()


def open_isolated_mock_journal(session_id: str | None = None) -> tuple[Path, SendJournal]:
    path = mock_session_journal_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, SendJournal.open(path)


def journal_for_bridge_start(
    source: AgentAdapter,
    target: AgentAdapter,
    *,
    mode: str,
) -> SendJournal:
    """
    Mock/test UI may request mock mode, but only proven mock adapters get a scratch journal.
    Live CDP adapters always use the default durable journal.
    """
    pair: Iterable[AgentAdapter] = (source, target)
    if mode == "test" and adapters_are_proven_mock(*pair):
        _, journal = open_isolated_mock_journal()
        return journal
    return SendJournal()
