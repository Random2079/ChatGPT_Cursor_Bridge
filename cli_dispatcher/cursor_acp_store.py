"""Read-only access to Cursor ACP session stores and local compaction archives.

The adapter never writes the original database, WAL or SHM. SQLite is opened
with ``mode=ro`` and ``PRAGMA query_only``. Secrets from store metadata are
not returned.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from cli_dispatcher.cursor_cli_sessions import SESSION_RE
from cli_dispatcher.task_activity import redact_secrets

_SUMMARY_OPEN = "<conversation_summary>"
_SUMMARY_CLOSE = "</conversation_summary>"
_INDEX_ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*(segment_\d+\.md)\s*\|", re.M)
_TIMESTAMP = re.compile(r"^-\s*Timestamp:\s*(\S+)\s*$", re.M)
_EXTRA_SECRETS = (
    (re.compile(r"(?i)\bblobEncryptionKey\b\s*[=:]\s*\S+"), "blobEncryptionKey=[redacted]"),
    (re.compile(r"(?i)\b(cookie|set-cookie)\s*[=:]\s*\S+"), r"\1=[redacted]"),
    (re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token)\s*[=:]\s*\S+"), r"\1=[redacted]"),
)
_SUMMARY_LIMIT = 20000
_CACHE = {}
_CACHE_LOCK = RLock()
_SUMMARY_MARK = b"<conversation_summary>"


def default_acp_root() -> Path:
    return Path.home() / ".cursor" / "acp-sessions"


def default_projects_root() -> Path:
    return Path.home() / ".cursor" / "projects"


# Why a compaction reading is not trustworthy. Empty string means no caveat.
#   format_unverified — source readable, but zero detected entries cannot prove
#                       that no internal compaction happened (format may change);
#   archive_missing   — store readable, no archive to corroborate the count;
#   archive_mismatch  — store and archive disagree;
#   store_unavailable — store unreadable/damaged;
#   store_missing     — no store file at all;
#   invalid_session_id — id is not a session id;
#   baseline_missing  — no measurement before the task (new session or none);
#   session_changed   — baseline and result belong to different sessions.
REASON_LABELS = {
    "format_unverified": "нулевое обнаружение не доказывает отсутствие сжатий",
    "archive_missing": "архив сегментов не найден",
    "archive_mismatch": "база и архив расходятся",
    "store_unavailable": "локальная база недоступна",
    "store_missing": "локальная база не найдена",
    "invalid_session_id": "некорректный идентификатор сессии",
    "baseline_missing": "нет измерения до задания",
    "session_changed": "сессия изменилась во время задания",
}


def _empty(session_id, *, detail, source="cursor_acp_store", reason=""):
    return dict(
        session_id=session_id if isinstance(session_id, str) else "",
        available=False,
        summary="",
        count=None,
        last_at=None,
        source=source,
        reliability="unavailable",
        observed_at=time.time(),
        archive_segments=None,
        store_summaries=None,
        store_rows=None,
        reason=reason,
        detail=detail,
    )


def _sanitize(text: str) -> str:
    value = redact_secrets(text or "")
    for pattern, repl in _EXTRA_SECRETS:
        value = pattern.sub(repl, value)
    return value


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return ""


def _extract_summary(text: str, *, preserve=False) -> str | None:
    stripped = (text or "").lstrip()
    if not stripped.startswith(_SUMMARY_OPEN):
        return None
    body = stripped[len(_SUMMARY_OPEN):]
    # The compacted body may mention the closing tag. Use the last closer.
    end = body.rfind(_SUMMARY_CLOSE)
    inner = body[:end] if end >= 0 else body
    return inner if preserve else inner.strip()


def _connect_ro(path: Path):
    uri = path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        con.execute("PRAGMA query_only = ON")
        flag = con.execute("PRAGMA query_only").fetchone()
        if not flag or int(flag[0]) != 1:
            raise sqlite3.Error("query_only is not enabled")
        con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
    except Exception:
        con.close()
        raise
    return con


def _copy_store_snapshot(db: Path, dest_dir: Path) -> Path:
    dest = dest_dir / db.name
    shutil.copy2(db, dest)
    for suffix in ("-wal", "-shm"):
        src = Path(str(db) + suffix)
        if src.is_file():
            shutil.copy2(src, Path(str(dest) + suffix))
    return dest


def _read_store_summaries(db: Path, *, preserve=False):
    # Open a private copy so the live WAL shared-memory file is not mapped.
    before = _fingerprint(db, None)
    with tempfile.TemporaryDirectory(prefix="bridge-acp-ro-") as tmp:
        snapshot = _copy_store_snapshot(db, Path(tmp))
        if _fingerprint(db, None) != before:
            raise sqlite3.Error("Cursor store changed during snapshot")
        return _scan_store_summaries(snapshot, preserve=preserve)

def _scan_store_summaries(db: Path, *, preserve=False):
    summaries = []
    rows = 0
    con = _connect_ro(db)
    try:
        for _rowid, data in con.execute("SELECT rowid, data FROM blobs ORDER BY rowid"):
            rows += 1
            raw = data if isinstance(data, (bytes, bytearray)) else str(data).encode("utf-8", "replace")
            if _SUMMARY_MARK not in raw:
                continue
            try:
                payload = json.loads(raw)
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict) or payload.get("role") != "user":
                continue
            extracted = _extract_summary(_content_text(payload.get("content")), preserve=preserve)
            if extracted is not None:
                summaries.append(extracted)
    finally:
        con.close()
    return summaries, rows


def _archive_dir(session_id: str, projects_root: Path) -> Path | None:
    if not projects_root.is_dir():
        return None
    matches = []
    try:
        matches = [path.parent for path in projects_root.glob(
            f"*/agent-transcripts/{session_id}/compaction/INDEX.md") if path.is_file()]
    except OSError:
        return None
    if not matches:
        return None
    matches.sort(key=lambda path: path.stat().st_mtime if path.exists() else 0, reverse=True)
    return matches[0]


def _parse_archive(archive: Path):
    index = archive / "INDEX.md"
    try:
        text = index.read_text(encoding="utf-8")
    except OSError:
        return None
    files = [name for _num, name in _INDEX_ROW.findall(text)]
    if not files:
        files = sorted(path.name for path in archive.glob("segment_*.md"))
    last_at = None
    if files:
        last = archive / files[-1]
        try:
            body = last.read_text(encoding="utf-8")
        except OSError:
            body = ""
        match = _TIMESTAMP.search(body)
        if match:
            stamp = match.group(1).replace("Z", "+00:00")
            try:
                last_at = datetime.fromisoformat(stamp).timestamp()
            except ValueError:
                last_at = None
        # No file-mtime fallback: a segment's mtime is not a compaction time.
    return dict(segments=len(files), last_at=last_at)


def _fingerprint(db: Path, archive: Path | None):
    parts = []
    paths = [db, Path(str(db) + "-wal")]
    if archive is not None:
        paths.extend([archive / "INDEX.md"])
        try:
            segments = sorted(archive.glob("segment_*.md"))
        except OSError:
            segments = []
        if segments:
            paths.append(segments[-1])
    for path in paths:
        try:
            stat = path.stat()
            parts.append((str(path), stat.st_mtime, stat.st_size))
        except OSError:
            parts.append((str(path), None, None))
    return tuple(parts)


def read_compacted_context(session_id, *, acp_root=None, projects_root=None, include_summary=True):
    """Detected compaction summaries plus how far that detection can be trusted.

    ``count`` is the number of saved summaries actually found. ``reliability``
    says what the reading can support: ``confirmed`` (found and corroborated),
    ``observed`` (source read, zero detected — informative, not a proof),
    ``partial`` (sources disagree or only one is readable), ``unavailable``.
    ``reason`` names the caveat so a consumer never has to guess.
    """
    observed_at = time.time()
    if not isinstance(session_id, str) or not SESSION_RE.fullmatch(session_id):
        return _empty(session_id, detail="invalid_session_id", reason="invalid_session_id")
    session_id = session_id.lower()
    acp_root = Path(acp_root) if acp_root is not None else default_acp_root()
    projects_root = Path(projects_root) if projects_root is not None else default_projects_root()
    folder = acp_root / session_id
    db = folder / "store.db"
    archive = _archive_dir(session_id, projects_root)
    archive_info = _parse_archive(archive) if archive is not None else None

    if not db.is_file():
        result = _empty(session_id, detail="store_missing", reason="store_missing")
        result["observed_at"] = observed_at
        if archive_info:
            result.update(
                available=True,
                count=archive_info["segments"],
                store_summaries=None,
                last_at=archive_info["last_at"],
                source="compaction_archive",
                reliability="partial",
                archive_segments=archive_info["segments"],
                reason="store_missing",
                detail="store_missing_archive_only",
            )
        return result

    cache_key = (str(db.resolve()), str(projects_root), _fingerprint(db, archive), include_summary)
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
    if cached is not None:
        result = dict(cached)
        result["observed_at"] = observed_at
        return result

    try:
        summaries, rows = _read_store_summaries(db)
    except (OSError, sqlite3.Error, ValueError):
        result = _empty(session_id, detail="store_damaged", reason="store_unavailable")
        result["observed_at"] = observed_at
        if archive_info:
            result["archive_segments"] = archive_info["segments"]
        return result

    count = len(summaries)
    last_summary = summaries[-1] if summaries else ""
    source = "cursor_acp_store"
    archive_segments = None
    # The store file mtime is not a compaction time: it changes on every write,
    # including when nothing was compacted. Only a real archive timestamp counts.
    last_at = None
    reason = ""
    if archive_info:
        archive_segments = archive_info["segments"]
        source = "cursor_acp_store+compaction_archive"
        last_at = archive_info["last_at"]
        if archive_segments == count:
            reliability = "confirmed" if count > 0 else "observed"
            if count == 0:
                reason = "format_unverified"
        else:
            reliability = "partial"
            reason = "archive_mismatch"
    else:
        # Store readable, no archive: a positive count is still a real observation,
        # a zero cannot be corroborated and must not read as "never compacted".
        if count > 0:
            reliability = "observed"
            reason = "archive_missing"
        else:
            reliability = "observed"
            reason = "format_unverified"
    summary = ""
    if include_summary and last_summary:
        summary = _sanitize(last_summary)
        if len(summary) > _SUMMARY_LIMIT:
            summary = summary[:_SUMMARY_LIMIT].rstrip() + "\n…"
    result = dict(
        session_id=session_id,
        available=True,
        summary=summary,
        count=count,
        store_summaries=count,
        store_rows=rows,
        last_at=last_at,
        source=source,
        reliability=reliability,
        observed_at=observed_at,
        archive_segments=archive_segments,
        reason=reason,
        detail="",
    )
    with _CACHE_LOCK:
        if len(_CACHE) > 64:
            _CACHE.clear()
        _CACHE[cache_key] = dict(result)
    return result


def compaction_metrics(before, after, *, same_session=True, session_replaced=False) -> dict:
    """Detected compactions after a task and the delta of that same session.

    ``total``/``during_task`` are the detected numbers, or ``None`` when the
    source cannot support them. A missing baseline never becomes zero. ``reason``
    names the caveat for the consumer (baseline_missing, session_changed,
    store_unavailable, format_unverified, archive_mismatch, archive_missing).
    """
    def detected(record):
        """Detected count, if the source was read at all (zero included)."""
        if not isinstance(record, dict) or not record.get("available"):
            return None
        count = record.get("count")
        return count if type(count) is int and count >= 0 else None

    if session_replaced:
        return dict(total=None, during_task=None, reason="session_changed",
                    total_state="unknown", during_state="unknown",
                    store_summaries=None, store_rows=None, archive_segments=None, last_at=None)

    total = detected(after)
    previous = detected(before)
    # `reason` explains a field that is unknown (or a detected zero); `note`
    # carries a corroboration caveat even when the numbers are known.
    reason = ""
    during = None
    if total is None:
        reason = (after or {}).get("reason") or "store_unavailable"
    elif previous is None:
        reason = "baseline_missing"
    elif not same_session or total < previous:
        reason = "session_changed"
    else:
        during = total - previous
    note = (after or {}).get("reason") or ""
    if not reason and total == 0:
        reason = note or "format_unverified"
    return dict(
        total=total,
        during_task=during,
        reason=reason,
        note=note,
        total_state="known" if total is not None else "unknown",
        during_state="known" if during is not None else "unknown",
        reliability=(after or {}).get("reliability") or "unavailable",
        store_summaries=(after or {}).get("store_summaries"),
        store_rows=(after or {}).get("store_rows"),
        archive_segments=(after or {}).get("archive_segments"),
        last_at=(after or {}).get("last_at"),
        session_id=(after or {}).get("session_id") or (before or {}).get("session_id") or "",
    )


def public_compaction(record: dict) -> dict | None:
    """Detected count and its caveats for the context UI. Never invents a time."""
    if not record or not record.get("available"):
        return None
    count = record.get("count")
    if type(count) is not int or count < 0:
        return None
    last_at = record.get("last_at")
    return dict(
        count=count,
        last_at=float(last_at) if isinstance(last_at, (int, float)) and last_at > 0 else None,
        source=record.get("source") or "cursor_acp_store",
        reliability=record.get("reliability") or "unavailable",
        reason=record.get("reason") or "",
        observed_at=record.get("observed_at"),
        archive_segments=record.get("archive_segments"),
        store_rows=record.get("store_rows"),
    )


def read_summary_history(session_id, *, acp_root, projects_root):
    """Return original summary bodies with secrets masked, separately from handoff."""
    from cli_dispatcher.handoff_recovery import redact

    unavailable = dict(available=False, summaries=[], archive_segments=None, last_archive_at=None)
    if not isinstance(session_id, str) or not SESSION_RE.fullmatch(session_id):
        return unavailable
    session_id = session_id.lower()
    archive = _archive_dir(session_id, projects_root)
    archive_info = _parse_archive(archive) if archive is not None else None
    try:
        db = acp_root / session_id / "store.db"
        if not db.is_file() or not db.resolve().is_relative_to(acp_root.resolve()):
            return unavailable
        texts, _rows = _read_store_summaries(db, preserve=True)
    except (OSError, sqlite3.Error, ValueError):
        return unavailable
    entries = []
    for index, original in enumerate(texts, 1):
        safe = _sanitize(redact(original))
        entries.append(dict(number=index, text=safe, masked=(safe != original)))
    return dict(available=True, summaries=entries, archive_segments=(archive_info or {}).get("segments"),
                last_archive_at=(archive_info or {}).get("last_at"))


def compacted_transfer_text(record: dict) -> str:
    if not record:
        return ""
    lines = [
        "Compacted context Cursor",
        f"Источник: {record.get('source') or 'неизвестно'}",
        f"Достоверность: {record.get('reliability') or 'unavailable'}",
        f"Сжатий: {record.get('count') if record.get('count') is not None else 'неизвестно'}",
    ]
    reason = record.get("reason") or ""
    if reason:
        lines.append(f"Ограничение: {REASON_LABELS.get(reason, reason)}")
    last_at = record.get("last_at")
    if isinstance(last_at, (int, float)) and last_at > 0:
        stamp = datetime.fromtimestamp(last_at, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f"Время: {stamp}")
    else:
        lines.append("Время: неизвестно")
    observed = record.get("observed_at")
    if isinstance(observed, (int, float)) and observed > 0:
        stamp = datetime.fromtimestamp(observed, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f"Прочитано: {stamp}")
    summary = (record.get("summary") or "").strip()
    if summary:
        lines.extend(["", summary])
    elif record.get("available"):
        lines.extend(["", "Последний conversation_summary отсутствует."])
    else:
        lines.extend(["", "Локальный compacted context недоступен."])
    return "\n".join(lines)
