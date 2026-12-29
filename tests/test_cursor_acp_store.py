import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from cli_dispatcher.cursor_acp_store import read_compacted_context


SESSION = "00001001-0000-4000-8000-000000001001"


def _store(root: Path, session_id: str, messages, *, meta=None, wal=False):
    folder = root / session_id
    folder.mkdir(parents=True)
    db = folder / "store.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE blobs(id TEXT PRIMARY KEY, data BLOB)")
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    payload = meta if meta is not None else {"agentId": session_id, "name": "fixture"}
    con.execute("INSERT INTO meta VALUES(?, ?)", ("0", json.dumps(payload).encode().hex()))
    for index, message in enumerate(messages):
        blob_id = f"{index:064x}"
        data = message if isinstance(message, (bytes, bytearray)) else json.dumps(message).encode()
        con.execute("INSERT INTO blobs VALUES(?, ?)", (blob_id, data))
    con.commit()
    con.close()
    if wal:
        con = sqlite3.connect(db)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("INSERT INTO blobs VALUES(?, ?)", ("f" * 64, json.dumps({"role": "assistant", "content": "wal"}).encode()))
        con.commit()
        con.close()
    return folder


def _summary(text: str):
    return {"role": "user", "content": f"<conversation_summary>\n{text}\n</conversation_summary>"}


def test_missing_store_is_unavailable_and_has_no_summary(tmp_path):
    result = read_compacted_context(SESSION, acp_root=tmp_path / "acp", projects_root=tmp_path / "projects")
    assert result["available"] is False
    assert result["count"] is None
    assert result["summary"] == ""
    assert result["reliability"] == "unavailable"
    assert result["source"] == "cursor_acp_store"


def test_store_without_summary_reports_zero_observed_compactions(tmp_path):
    acp = tmp_path / "acp"
    _store(acp, SESSION, [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "ok"}])
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=tmp_path / "projects")
    assert result["available"] is True
    assert result["count"] == 0
    assert result["summary"] == ""
    # A detected zero is an observation, not proof that nothing was compacted.
    assert result["reliability"] == "observed"
    assert result["reason"] == "format_unverified"
    # The store file mtime is not a compaction time.
    assert result["last_at"] is None


def test_multiple_summaries_keep_the_latest_and_count_all(tmp_path):
    acp = tmp_path / "acp"
    _store(acp, SESSION, [
        {"role": "user", "content": "start"},
        _summary("first compacted state"),
        {"role": "assistant", "content": [{"type": "text", "text": "continue"}]},
        _summary("second compacted state"),
        _summary("third compacted state TOKEN=super-secret-value"),
    ])
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=tmp_path / "projects")
    assert result["count"] == 3
    assert "third compacted state" in result["summary"]
    assert "first compacted state" not in result["summary"]
    assert "super-secret-value" not in result["summary"]
    assert "TOKEN=[redacted]" in result["summary"]
    # No archive in this fixture: the store reading is an observation, not a
    # confirmed total, and its count stays usable.
    assert result["reliability"] == "observed"
    assert result["reason"] == "archive_missing"


def test_damaged_store_does_not_raise_or_invent_a_count(tmp_path):
    acp = tmp_path / "acp"
    folder = acp / SESSION
    folder.mkdir(parents=True)
    (folder / "store.db").write_bytes(b"this is not sqlite")
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=tmp_path / "projects")
    assert result["available"] is False
    assert result["count"] is None
    assert result["summary"] == ""
    assert result["reliability"] == "unavailable"


def test_compaction_archive_is_an_additional_source(tmp_path):
    acp = tmp_path / "acp"
    projects = tmp_path / "projects"
    _store(acp, SESSION, [_summary("from store")])
    archive = projects / "C-Dev-DS-ChatGPT-Cursor-Bridge" / "agent-transcripts" / SESSION / "compaction"
    archive.mkdir(parents=True)
    (archive / "INDEX.md").write_text(
        "| Segment | File | Turns | Approx bytes | Keywords |\n"
        "|---|---|---|---|---|\n"
        "| 000 | segment_000.md | 10 | 100 | a |\n"
        "| 001 | segment_001.md | 12 | 120 | b |\n",
        encoding="utf-8",
    )
    (archive / "segment_001.md").write_text(
        "# HISTORICAL\n\n## Segment metadata\n- Timestamp: 2026-12-20T16:11:23Z\n\n"
        "## Summary (curated by compaction step)\n\narchive summary text\n",
        encoding="utf-8",
    )
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=projects)
    assert result["count"] == 1
    assert result["archive_segments"] == 2
    assert result["reliability"] == "partial"
    assert result["last_at"]
    assert "from store" in result["summary"]
    assert "archive summary text" not in result["summary"]


def test_read_does_not_change_store_wal_or_shm(tmp_path):
    acp = tmp_path / "acp"
    folder = _store(acp, SESSION, [_summary("keep files")], wal=True)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=tmp_path / "projects")
    after = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    assert result["count"] == 1
    assert before["store.db"] == after["store.db"]
    if "store.db-wal" in before:
        assert before["store.db-wal"] == after["store.db-wal"]
    if "store.db-shm" in before:
        assert before["store.db-shm"] == after["store.db-shm"]
    assert set(before) == set(after)


def test_invalid_session_id_is_rejected_without_touching_disk(tmp_path):
    marker = tmp_path / "acp"
    marker.mkdir()
    result = read_compacted_context("../secret", acp_root=marker, projects_root=tmp_path / "projects")
    assert result["available"] is False
    assert result["count"] is None
    assert list(marker.iterdir()) == []


def test_sqlite_opens_read_only_with_query_only(tmp_path, monkeypatch):
    acp = tmp_path / "acp"
    _store(acp, SESSION, [_summary("readonly")])
    seen = {}
    real = sqlite3.connect

    def wrapped(database, *args, **kwargs):
        seen["database"] = str(database)
        seen["uri"] = kwargs.get("uri")
        return real(database, *args, **kwargs)

    monkeypatch.setattr("cli_dispatcher.cursor_acp_store.sqlite3.connect", wrapped)
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=tmp_path / "projects")
    assert result["count"] == 1
    assert "mode=ro" in seen["database"]
    assert seen["uri"] is True


def test_user_prompt_that_mentions_the_tag_is_not_counted(tmp_path):
    acp = tmp_path / "acp"
    _store(acp, SESSION, [
        {"role": "user", "content": "Please keep <conversation_summary> in the report"},
        {"role": "user", "content": [{"type": "text", "text": "<conversation_summary>\nlisted summary\n</conversation_summary>"}]},
        _summary("final listed-or-string summary"),
    ])
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=tmp_path / "projects")
    assert result["count"] == 2
    assert "final listed-or-string summary" in result["summary"]
    assert "Please keep" not in result["summary"]


def test_summary_body_may_mention_the_closing_tag(tmp_path):
    acp = tmp_path / "acp"
    body = "keep going after </conversation_summary> mention and finish the transfer notes"
    _store(acp, SESSION, [_summary(body)])
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=tmp_path / "projects")
    assert result["count"] == 1
    assert "finish the transfer notes" in result["summary"]
    assert "</conversation_summary>" in result["summary"]


def test_matching_archive_keeps_confirmed_reliability_and_archive_time(tmp_path):
    acp = tmp_path / "acp"
    projects = tmp_path / "projects"
    _store(acp, SESSION, [_summary("from store"), _summary("latest store")])
    archive = projects / "slug" / "agent-transcripts" / SESSION / "compaction"
    archive.mkdir(parents=True)
    (archive / "INDEX.md").write_text(
        "| Segment | File | Turns | Approx bytes | Keywords |\n"
        "|---|---|---|---|---|\n"
        "| 000 | segment_000.md | 10 | 100 | a |\n"
        "| 001 | segment_001.md | 12 | 120 | b |\n",
        encoding="utf-8",
    )
    (archive / "segment_001.md").write_text(
        "## Segment metadata\n- Timestamp: 2026-12-20T16:38:26Z\n",
        encoding="utf-8",
    )
    result = read_compacted_context(SESSION, acp_root=acp, projects_root=projects)
    assert result["count"] == 2
    assert result["archive_segments"] == 2
    assert result["reliability"] == "confirmed"
    assert result["source"] == "cursor_acp_store+compaction_archive"
    expected = datetime(2026, 12, 20, 16, 38, 26, tzinfo=timezone.utc).timestamp()
    assert abs(result["last_at"] - expected) < 1
    assert "latest store" in result["summary"]
    assert "blobEncryptionKey" not in json.dumps(result)
