"""
Durable send-operation journal (SQLite).

Survives process crash. An unresolved send blocks progress; manual resolution via
``python -m bridge.send_journal`` releases the session but never retries that source. Content-based ``source_message_id`` is a
conservative synthetic fingerprint (SHA-256), not a provider turn id.
"""

from bridge.send_journal.store import (
    JournalCorruption,
    JournalError,
    JournalIOError,
    JournalLockError,
    ManualOutcome,
    SendJournal,
    SendJournalBlocked,
    SendPhase,
    SendResult,
    adapter_identity,
    block_message,
    default_journal_path,
    get_journal_path,
    set_journal_path,
    synthetic_source_message_id,
)

__all__ = [
    "JournalCorruption",
    "JournalError",
    "JournalIOError",
    "JournalLockError",
    "ManualOutcome",
    "SendJournal",
    "SendJournalBlocked",
    "SendPhase",
    "SendResult",
    "adapter_identity",
    "block_message",
    "default_journal_path",
    "get_journal_path",
    "set_journal_path",
    "synthetic_source_message_id",
]
