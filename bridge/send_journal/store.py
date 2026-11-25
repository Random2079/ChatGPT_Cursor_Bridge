"""SQLite-backed send journal with cross-process send-slot locking."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

from bridge.adapters.base import AgentAdapter

_JOURNAL_PATH_OVERRIDE: Path | None = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS send_operations (
    operation_id TEXT PRIMARY KEY,
    source_identity TEXT NOT NULL,
    recipient_identity TEXT NOT NULL,
    source_message_id TEXT NOT NULL,
    raw_source_response TEXT NOT NULL,
    send_payload TEXT NOT NULL,
    phase TEXT NOT NULL,
    result TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    adapter_started_at REAL,
    adapter_finished_at REAL,
    exception_text TEXT,
    manual_outcome TEXT,
    manual_note TEXT,
    manual_resolved_at REAL,
    owner_pid INTEGER,
    owner_token TEXT
);
CREATE INDEX IF NOT EXISTS idx_send_ops_source_msg ON send_operations(source_message_id);
CREATE INDEX IF NOT EXISTS idx_send_ops_unresolved ON send_operations(phase, result);
"""


class SendPhase(str, Enum):
    PENDING = "pending"
    INFLIGHT = "inflight"
    RESOLVED = "resolved"


class SendResult(str, Enum):
    NONE = "none"
    OK = "ok"  # Existing adapter returned normally; not a new DOM-delivery guarantee.
    UNCERTAIN = "uncertain"
    ERROR = "error"
    NOT_ATTEMPTED = "not_attempted"
    DRAFT_UNCONFIRMED = "draft_unconfirmed"  # Terminal draft-only result; NEVER successful delivery.
    ABANDONED = "abandoned"
    CONFIRMED_DELIVERED = "confirmed_delivered"


class ManualOutcome(str, Enum):
    ABANDONED = "abandoned"
    CONFIRMED_DELIVERED = "confirmed-delivered"


class JournalError(RuntimeError):
    """Base journal failure — engine must fail closed."""


class JournalIOError(JournalError):
    pass


class JournalLockError(JournalError):
    pass


class JournalCorruption(JournalError):
    pass


class SendJournalBlocked(JournalError):
    """Unresolved operation prevents send."""

    def __init__(self, message: str, operation_id: str | None = None) -> None:
        super().__init__(message)
        self.operation_id = operation_id


def default_journal_path() -> Path:
    repo = Path(__file__).resolve().parents[2]
    return repo / "work" / "send_journal.sqlite3"


def get_journal_path() -> Path:
    env = os.environ.get("BRIDGE_SEND_JOURNAL_PATH")
    if env:
        return Path(env).expanduser().resolve()
    if _JOURNAL_PATH_OVERRIDE is not None:
        return _JOURNAL_PATH_OVERRIDE
    return default_journal_path()


def set_journal_path(path: Path | None) -> None:
    global _JOURNAL_PATH_OVERRIDE
    _JOURNAL_PATH_OVERRIDE = path


def adapter_identity(adapter: AgentAdapter) -> str:
    """Diagnostic endpoint identity; never use a mutable title as a live identity."""
    override = getattr(adapter, "journal_identity", None)
    if isinstance(override, str) and override.strip():
        return override.strip()
    target = getattr(adapter, "target", None)
    pin = getattr(adapter, "pinned_conversation_id", None)
    if pin:
        return f"chatgpt|pin={pin}"
    target_id = getattr(adapter, "pinned_target_id", None) or getattr(target, "target_id", None)
    kind = getattr(target, "kind", None) or getattr(getattr(adapter, "role", None), "name", "")
    port = getattr(target, "port", None)
    if kind == "cursor" or str(kind).lower() == "cursor":
        return f"cursor|port={port or 9226}|target={target_id or 'unknown'}"
    if target_id:
        return f"target={target_id}"
    name = getattr(adapter, "name", type(adapter).__name__)
    try:
        desc = adapter.describe()
    except (AttributeError, TypeError):
        desc = name
    return f"local|name={name}|describe={desc}"


def synthetic_source_message_id(raw_source: str, source_identity: str) -> str:
    """Conservative content identity, NOT a native turn id.

    ChatGPT: conversation id survives title/target changes. Cursor has no agent pin:
    use its endpoint, ignoring ephemeral target ids. Identical text at that endpoint
    is blocked conservatively even if it belongs to another workbench/agent.
    """
    identity = source_identity
    if identity.startswith("cursor|"):
        identity = "|".join(p for p in identity.split("|") if not p.startswith("target="))
    normalized = " ".join(raw_source.split())
    digest = hashlib.sha256(f"{identity}\0{normalized}".encode("utf-8")).hexdigest()
    return f"synth-sha256:{digest}"


def _is_unresolved_row(phase: str, result: str) -> bool:
    if phase in (SendPhase.PENDING.value, SendPhase.INFLIGHT.value):
        return True
    return result in (
        SendResult.UNCERTAIN.value,
        SendResult.ERROR.value,
        SendResult.NONE.value,
    )


def _is_tombstone(result: str, manual_outcome: str | None) -> bool:
    if result in (SendResult.OK.value, SendResult.ABANDONED.value, SendResult.DRAFT_UNCONFIRMED.value):
        return True
    if result == SendResult.CONFIRMED_DELIVERED.value:
        return True
    if manual_outcome in (ManualOutcome.ABANDONED.value, ManualOutcome.CONFIRMED_DELIVERED.value):
        return True
    return False


@dataclass(frozen=True)
class OperationRecord:
    operation_id: str
    source_identity: str
    recipient_identity: str
    source_message_id: str
    raw_source_response: str
    send_payload: str
    phase: str
    result: str
    created_at: float
    updated_at: float
    adapter_started_at: float | None
    adapter_finished_at: float | None
    exception_text: str | None
    manual_outcome: str | None
    manual_note: str | None
    manual_resolved_at: float | None
    owner_pid: int | None
    owner_token: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> OperationRecord:
        try:
            record = cls(**{k: row[k] for k in row.keys()})
            SendPhase(record.phase)
            SendResult(record.result)
        except (TypeError, KeyError, ValueError) as exc:
            raise JournalCorruption(f"invalid operation record: {exc}") from exc
        return record


class SendJournal:
    """Shared durable journal; one unresolved/inflight send blocks all engines."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path if path is not None else get_journal_path()).resolve()
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()

    @classmethod
    def open(cls, path: Path | None = None) -> SendJournal:
        j = cls(path)
        j._ensure_open()
        return j

    def _ensure_open(self) -> sqlite3.Connection:
        with self._lock:
            return self._open_unlocked()

    def _open_unlocked(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise JournalIOError(f"cannot create journal directory {self.path.parent}: {exc}") from exc
        try:
            conn = sqlite3.connect(
                str(self.path),
                timeout=1.0,
                isolation_level=None,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("PRAGMA foreign_keys=ON")
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("journal quick_check failed")
            conn.executescript(_SCHEMA)
            self._reconcile_crash_state(conn)
            self._conn = conn
            return conn
        except (sqlite3.Error, JournalError) as exc:
            if "conn" in locals():
                conn.close()
            raise JournalCorruption(f"journal open failed at {self.path}: {exc}") from exc

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _reconcile_crash_state(self, conn: sqlite3.Connection) -> None:
        now = time.time()
        try:
            with self._lock:
                self._reconcile_crash_state_unlocked(conn, now)
        except sqlite3.Error as exc:
            raise JournalCorruption(f"crash reconciliation failed: {exc}") from exc

    def _reconcile_crash_state_unlocked(self, conn: sqlite3.Connection, now: float) -> None:
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT operation_id, phase, result, owner_pid FROM send_operations "
                "WHERE phase IN (?, ?)",
                (SendPhase.PENDING.value, SendPhase.INFLIGHT.value),
            ).fetchall()
            for row in rows:
                if row["owner_pid"] is not None and _pid_alive(row["owner_pid"]):
                    continue  # Another process is still in paste_and_send; not a crash.
                conn.execute(
                    "UPDATE send_operations SET phase=?, result=?, updated_at=?, "
                    "exception_text=COALESCE(exception_text, ?) WHERE operation_id=?",
                    (
                        SendPhase.INFLIGHT.value,
                        SendResult.UNCERTAIN.value,
                        now,
                        "recovered pending/inflight after crash — treat as unknown delivery",
                        row["operation_id"],
                    ),
                )
            conn.execute("COMMIT")
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def inspect_operations(self, operation_id: str | None = None) -> list[OperationRecord]:
        conn = self._ensure_open()
        with self._lock:
            try:
                if operation_id:
                    rows = conn.execute(
                        "SELECT * FROM send_operations WHERE operation_id=?",
                        (operation_id,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM send_operations ORDER BY created_at DESC LIMIT 50"
                    ).fetchall()
            except sqlite3.Error as exc:
                raise JournalIOError(f"inspect failed: {exc}") from exc
        return [OperationRecord.from_row(r) for r in rows]

    def find_blocking_operation(self) -> OperationRecord | None:
        conn = self._ensure_open()
        with self._lock:
            try:
                rows = conn.execute(
                    "SELECT * FROM send_operations ORDER BY created_at DESC"
                ).fetchall()
            except sqlite3.Error as exc:
                raise JournalIOError(f"block scan failed: {exc}") from exc
        for row in rows:
            rec = OperationRecord.from_row(row)
            if _is_unresolved_row(rec.phase, rec.result):
                return rec
        return None

    def assert_send_allowed(self, source_message_id: str) -> None:
        """Fail closed before adapter read/send if journal blocks."""
        blocker = self.find_blocking_operation()
        if blocker is not None:
            raise SendJournalBlocked(
                block_message(blocker),
                operation_id=blocker.operation_id,
            )
        if self._source_message_tombstoned(source_message_id):
            raise SendJournalBlocked(
                f"source message already resolved in journal (tombstone) id={source_message_id}; "
                "inspect journal — will not re-send",
            )

    def _source_message_tombstoned(self, source_message_id: str) -> bool:
        conn = self._ensure_open()
        with self._lock:
            try:
                rows = conn.execute(
                    "SELECT result, manual_outcome FROM send_operations WHERE source_message_id=?",
                    (source_message_id,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise JournalIOError(f"tombstone scan failed: {exc}") from exc
        for row in rows:
            if _is_tombstone(row["result"], row["manual_outcome"]):
                return True
        return False

    def begin_send(
        self,
        *,
        source: AgentAdapter,
        recipient: AgentAdapter,
        raw_source_response: str,
        send_payload: str,
        operation_id: str | None = None,
    ) -> str:
        conn = self._ensure_open()
        src_id = adapter_identity(source)
        dst_id = adapter_identity(recipient)
        msg_id = synthetic_source_message_id(raw_source_response, src_id)
        self.assert_send_allowed(msg_id)

        if operation_id is None:
            operation_id = uuid.uuid4().hex
        elif not re.fullmatch(r"[0-9a-f]{32}", operation_id):
            raise ValueError("Нужен новый operation ID")
        now = time.time()
        owner_pid = os.getpid()
        owner_token = uuid.uuid4().hex
        with self._lock:
            try:
                conn.execute("BEGIN IMMEDIATE")
                if self._any_unresolved_in_tx(conn):
                    conn.execute("ROLLBACK")
                    blocker = self._find_blocking_from_rows(
                        conn.execute("SELECT * FROM send_operations ORDER BY created_at DESC").fetchall()
                    )
                    raise SendJournalBlocked(
                        block_message(blocker) if blocker else "unresolved send exists",
                        operation_id=blocker.operation_id if blocker else None,
                    )
                # Re-check the tombstone under the SAME write transaction. A human
                # may have resolved the operation since assert_send_allowed above.
                if self._source_message_tombstoned(msg_id):
                    conn.execute("ROLLBACK")
                    raise SendJournalBlocked(f"source message already resolved: {msg_id}; no retry")
                conn.execute(
                    """
                    INSERT INTO send_operations (
                        operation_id, source_identity, recipient_identity, source_message_id,
                        raw_source_response, send_payload, phase, result,
                        created_at, updated_at, owner_pid, owner_token
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        operation_id,
                        src_id,
                        dst_id,
                        msg_id,
                        raw_source_response,
                        send_payload,
                        SendPhase.INFLIGHT.value,
                        SendResult.NONE.value,
                        now,
                        now,
                        owner_pid,
                        owner_token,
                    ),
                )
                conn.execute("COMMIT")
            except SendJournalBlocked:
                raise
            except sqlite3.IntegrityError as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise SendJournalBlocked(f"operation already journaled: {operation_id}; no retry") from exc
            except sqlite3.OperationalError as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                if "locked" in str(exc).lower():
                    raise JournalLockError(f"journal locked during begin_send: {exc}") from exc
                raise JournalIOError(f"begin_send failed: {exc}") from exc
            except sqlite3.Error as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise JournalIOError(f"begin_send failed: {exc}") from exc
        return operation_id

    @staticmethod
    def _find_blocking_from_rows(rows: Iterable[sqlite3.Row]) -> OperationRecord | None:
        for row in rows:
            rec = OperationRecord.from_row(row)
            if _is_unresolved_row(rec.phase, rec.result):
                return rec
        return None

    def _any_unresolved_in_tx(self, conn: sqlite3.Connection) -> bool:
        rows = conn.execute("SELECT * FROM send_operations").fetchall()
        for row in rows:
            rec = OperationRecord.from_row(row)
            if _is_unresolved_row(rec.phase, rec.result):
                return True
        return False

    def mark_adapter_started(self, operation_id: str) -> None:
        self._update(
            operation_id,
            adapter_started_at=time.time(),
        )

    def complete_success(self, operation_id: str) -> None:
        now = time.time()
        self._finish(
            operation_id,
            phase=SendPhase.RESOLVED,
            result=SendResult.OK,
            adapter_finished_at=now,
            clear_owner=True,
        )

    def complete_draft_unconfirmed(self, operation_id: str, detail: str) -> None:
        """Terminal Auto Transfer draft failure; no success claim and no retry.

        Only the no-Send draft return calls this. Real Send uncertainty keeps
        mark_unresolved and its existing blocking/manual-resolution rules.
        """
        self._finish(operation_id, phase=SendPhase.RESOLVED, result=SendResult.DRAFT_UNCONFIRMED,
                     adapter_finished_at=time.time(), exception_text=detail, clear_owner=True)

    def mark_unresolved(
        self,
        operation_id: str,
        *,
        result: SendResult,
        exception_text: str,
    ) -> None:
        self._finish(
            operation_id,
            phase=SendPhase.INFLIGHT,
            result=result,
            adapter_finished_at=time.time(),
            exception_text=exception_text,
            clear_owner=True,
        )

    def release_not_attempted(self, operation_id: str, reason: str) -> None:
        """Pause/stop before adapter call — no delivery attempt."""
        self._finish(
            operation_id,
            phase=SendPhase.RESOLVED,
            result=SendResult.NOT_ATTEMPTED,
            adapter_finished_at=time.time(),
            exception_text=reason,
            clear_owner=True,
        )

    def _finish(
        self,
        operation_id: str,
        *,
        phase: SendPhase,
        result: SendResult,
        adapter_finished_at: float | None = None,
        exception_text: str | None = None,
        clear_owner: bool = False,
    ) -> None:
        conn = self._ensure_open()
        now = time.time()
        with self._lock:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT operation_id FROM send_operations WHERE operation_id=?",
                    (operation_id,),
                ).fetchone()
                if row is None:
                    conn.execute("ROLLBACK")
                    raise JournalCorruption(f"unknown operation_id {operation_id}")
                sets = ["phase=?", "result=?", "updated_at=?"]
                vals: list[Any] = [phase.value, result.value, now]
                if adapter_finished_at is not None:
                    sets.append("adapter_finished_at=?")
                    vals.append(adapter_finished_at)
                if exception_text is not None:
                    sets.append("exception_text=?")
                    vals.append(exception_text)
                if clear_owner:
                    sets.append("owner_pid=NULL")
                    sets.append("owner_token=NULL")
                vals.append(operation_id)
                conn.execute(
                    f"UPDATE send_operations SET {', '.join(sets)} WHERE operation_id=?",
                    vals,
                )
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise JournalIOError(f"finish operation {operation_id} failed: {exc}") from exc

    def _update(self, operation_id: str, **fields: Any) -> None:
        if not fields:
            return
        conn = self._ensure_open()
        sets = [f"{k}=?" for k in fields]
        vals = list(fields.values())
        vals.append(time.time())
        sets.append("updated_at=?")
        vals.append(operation_id)
        with self._lock:
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    f"UPDATE send_operations SET {', '.join(sets)} WHERE operation_id=?",
                    vals,
                )
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise JournalIOError(f"update {operation_id} failed: {exc}") from exc

    def manual_resolve(
        self,
        operation_id: str,
        outcome: ManualOutcome,
        note: str,
        *,
        expected_fingerprint: str | None = None,
        cancelled=None,
    ) -> OperationRecord:
        if not note.strip():
            raise JournalError("manual resolution requires a non-empty inspection note")
        outcome = ManualOutcome(outcome)
        conn = self._ensure_open()
        now = time.time()
        result = (
            SendResult.CONFIRMED_DELIVERED
            if outcome == ManualOutcome.CONFIRMED_DELIVERED
            else SendResult.ABANDONED
        )
        with self._lock:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT * FROM send_operations WHERE operation_id=?",
                    (operation_id,),
                ).fetchone()
                if row is None:
                    conn.execute("ROLLBACK")
                    raise JournalError(f"operation not found: {operation_id}")
                rec = OperationRecord.from_row(row)
                if expected_fingerprint is not None and operation_fingerprint(rec) != expected_fingerprint:
                    conn.execute("ROLLBACK")
                    raise JournalError('Operation changed after inspection; resolution refused')
                if cancelled is not None and cancelled():
                    conn.execute("ROLLBACK")
                    raise JournalLockError('Stop before manual resolution; operation preserved')
                if rec.owner_pid is not None and _pid_alive(rec.owner_pid):
                    conn.execute("ROLLBACK")
                    raise JournalLockError(
                        f"operation {operation_id} still owned by live pid {rec.owner_pid}; exit Bridge process first (Stop alone may leave an in-flight call)"
                    )
                if not _is_unresolved_row(rec.phase, rec.result):
                    conn.execute("ROLLBACK")
                    raise JournalError(f"operation {operation_id} already resolved ({rec.result})")
                conn.execute(
                    """
                    UPDATE send_operations SET
                        phase=?, result=?, manual_outcome=?, manual_note=?,
                        manual_resolved_at=?, updated_at=?, owner_pid=NULL, owner_token=NULL,
                        exception_text=COALESCE(exception_text, ?)
                    WHERE operation_id=?
                    """,
                    (
                        SendPhase.RESOLVED.value,
                        result.value,
                        outcome.value,
                        note,
                        now,
                        now,
                        "manual resolution — not bridge OK",
                        operation_id,
                    ),
                )
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise JournalIOError(f"manual resolve failed: {exc}") from exc
        rows = self.inspect_operations(operation_id)
        return rows[0]


def operation_fingerprint(record: OperationRecord) -> str:
    data=asdict(record)
    # Opening the journal re-touches already-uncertain crash rows. Identity,
    # payload, owner, phase/result and audit fields must still match exactly.
    data.pop('updated_at',None)
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) is NOT a safe process probe on Windows.
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only
        if not handle:
            return ctypes.get_last_error() != 87  # invalid PID; access denied stays blocked
        try:
            return kernel.WaitForSingleObject(handle, 0) != 0
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # Lack of permission/evidence must not authorize resolution.
    return True


def block_message(blocker: OperationRecord | None) -> str:
    if blocker is None:
        return "send blocked — unresolved journal operation"
    return (
        f"send blocked — unresolved operation {blocker.operation_id} "
        f"({blocker.result}/{blocker.phase}). "
        f"Inspect: python -m bridge.send_journal inspect {blocker.operation_id} "
        f"Resolve: python -m bridge.send_journal resolve {blocker.operation_id} "
        f"--outcome abandoned --note '...'"
    )


def format_operation(rec: OperationRecord) -> str:
    lines = [
        f"operation_id: {rec.operation_id}",
        f"phase/result: {rec.phase} / {rec.result}",
        f"source: {rec.source_identity}",
        f"recipient: {rec.recipient_identity}",
        f"source_message_id: {rec.source_message_id} (synthetic — not provider id)",
        f"payload: {rec.send_payload[:200]}{'…' if len(rec.send_payload) > 200 else ''}",
        f"raw_source_response: {len(rec.raw_source_response)} chars",
        f"exception: {rec.exception_text or ''}",
        f"manual: {rec.manual_outcome or ''} {rec.manual_note or ''}",
        f"owner_pid: {rec.owner_pid}",
        f"created: {rec.created_at} updated: {rec.updated_at}",
    ]
    return "\n".join(lines)
