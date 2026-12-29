"""M9.13.25/BRIDGE.CONTEXT.02 — compaction counters after the Codex audit.

Covers the three audited defects: baseline taken before the effective session is
known, a bare zero reported as ``confirmed``, and the SQLite mtime used as the
last-compaction time. All fixtures are synthetic stores in the real CursorCLI
shape (blobs table, conversation_summary markers, compaction archive).
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from cli_dispatcher.cursor_acp_store import (
    compaction_metrics, public_compaction, read_compacted_context, read_summary_history,
)

SESSION = '00001001-0000-4000-8000-000000001001'
OTHER = '00001012-0000-4000-8000-000000001012'


def _store(root: Path, session_id: str, messages, *, wal=False):
    folder = root / session_id
    folder.mkdir(parents=True)
    db = folder / 'store.db'
    con = sqlite3.connect(db)
    con.execute('CREATE TABLE blobs(id TEXT PRIMARY KEY, data BLOB)')
    con.execute('CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)')
    con.execute('INSERT INTO meta VALUES(?, ?)', ('0', json.dumps({'agentId': session_id}).encode().hex()))
    for index, message in enumerate(messages):
        con.execute('INSERT INTO blobs VALUES(?, ?)', (f'{index:064x}', json.dumps(message).encode()))
    con.commit()
    con.close()
    if wal:
        con = sqlite3.connect(db)
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('INSERT INTO blobs VALUES(?, ?)', ('f' * 64, json.dumps({'role': 'assistant', 'content': 'w'}).encode()))
        con.commit()
        con.close()
    return folder


def _summary(text: str):
    return {'role': 'user', 'content': f'<conversation_summary>\n{text}\n</conversation_summary>'}


def _archive(projects: Path, session_id: str, segments: int, *, timestamp='2026-12-20T16:11:23Z'):
    folder = projects / 'slug' / 'agent-transcripts' / session_id / 'compaction'
    folder.mkdir(parents=True, exist_ok=True)
    for stale in folder.glob('segment_*.md'):
        stale.unlink()
    rows = ''.join(f'| {n:03d} | segment_{n:03d}.md | 10 | 100 | k |\n' for n in range(segments))
    (folder / 'INDEX.md').write_text(
        '| Segment | File | Turns | Approx bytes | Keywords |\n|---|---|---|---|---|\n' + rows, encoding='utf-8')
    if segments:
        body = '## Segment metadata\n' + (f'- Timestamp: {timestamp}\n' if timestamp else '')
        (folder / f'segment_{segments - 1:03d}.md').write_text(body, encoding='utf-8')
    return folder


def read(session_id=SESSION, *, acp, projects=None, include_summary=False):
    return read_compacted_context(session_id, acp_root=acp, projects_root=projects or acp.parent / 'projects',
                                  include_summary=include_summary)


# 1. Defect: zero summaries used to be reported as confirmed with the store mtime.
def test_zero_detected_is_observed_not_confirmed_and_has_no_fake_time(tmp_path):
    acp = tmp_path / 'acp'
    _store(acp, OTHER, [{'role': 'user', 'content': 'hello'}])
    result = read(OTHER, acp=acp)
    assert result['available'] is True
    assert result['count'] == 0
    assert result['reliability'] == 'observed'
    assert result['reason'] == 'format_unverified'
    assert result['last_at'] is None          # never the store.db mtime
    assert result['store_rows'] == 1


def test_archive_time_is_used_only_when_it_really_exists(tmp_path):
    acp, projects = tmp_path / 'acp', tmp_path / 'projects'
    _store(acp, SESSION, [_summary('one')])
    _archive(projects, SESSION, 1, timestamp='2026-12-20T16:38:26Z')
    result = read(SESSION, acp=acp, projects=projects)
    expected = datetime(2026, 12, 20, 16, 38, 26, tzinfo=timezone.utc).timestamp()
    assert abs(result['last_at'] - expected) < 1


def test_archive_without_timestamp_does_not_invent_a_date(tmp_path):
    acp, projects = tmp_path / 'acp', tmp_path / 'projects'
    _store(acp, SESSION, [_summary('one')])
    _archive(projects, SESSION, 1, timestamp=None)
    result = read(SESSION, acp=acp, projects=projects)
    assert result['count'] == 1
    assert result['last_at'] is None


# 2. Defect: reliability was "confirmed" without an archive to corroborate it.
def test_store_without_archive_is_observed_with_reason(tmp_path):
    acp = tmp_path / 'acp'
    _store(acp, SESSION, [_summary('a'), _summary('b')])
    result = read(SESSION, acp=acp)
    assert result['count'] == 2
    assert result['reliability'] == 'observed'
    assert result['reason'] == 'archive_missing'


def test_matching_archive_confirms_and_mismatch_is_partial(tmp_path):
    acp, projects = tmp_path / 'acp', tmp_path / 'projects'
    _store(acp, SESSION, [_summary('a'), _summary('b')])
    _archive(projects, SESSION, 2)
    matched = read(SESSION, acp=acp, projects=projects)
    assert (matched['count'], matched['reliability'], matched['reason']) == (2, 'confirmed', '')
    _archive(projects, SESSION, 5)
    mismatched = read(SESSION, acp=acp, projects=projects)
    assert mismatched['reliability'] == 'partial'
    assert mismatched['reason'] == 'archive_mismatch'
    assert mismatched['count'] == 2


def test_unavailable_store_keeps_count_unknown(tmp_path):
    acp = tmp_path / 'acp'
    folder = acp / SESSION
    folder.mkdir(parents=True)
    (folder / 'store.db').write_bytes(b'not sqlite')
    result = read(SESSION, acp=acp)
    assert result['available'] is False and result['count'] is None
    assert result['reason'] == 'store_unavailable'


# 3. Metrics: the delta of the same session, never a zero for a missing baseline.
def _record(count, reliability='observed', reason='format_unverified'):
    return dict(available=True, count=count, reliability=reliability, reason=reason,
                session_id=SESSION, store_summaries=count, store_rows=10, archive_segments=None, last_at=None)


def test_zero_to_zero_is_a_known_zero():
    metrics = compaction_metrics(_record(0), _record(0))
    assert metrics['total'] == 0 and metrics['during_task'] == 0
    assert metrics['reason'] == 'format_unverified'


def test_nine_to_ten_gives_one():
    metrics = compaction_metrics(_record(9), _record(10))
    assert (metrics['total'], metrics['during_task']) == (10, 1)
    assert metrics['during_state'] == 'known'


def test_several_compactions_in_one_task():
    assert compaction_metrics(_record(3), _record(7))['during_task'] == 4


def test_missing_baseline_is_unknown_not_zero():
    metrics = compaction_metrics(None, _record(5))
    assert metrics['total'] == 5
    assert metrics['during_task'] is None and metrics['during_state'] == 'unknown'
    assert metrics['reason'] == 'baseline_missing'


def test_baseline_without_effective_session_is_missing():
    metrics = compaction_metrics({'session_id': '', 'record': None, 'reason': 'baseline_missing'}, _record(5))
    assert metrics['during_task'] is None and metrics['reason'] == 'baseline_missing'


def test_session_change_keeps_total_and_drops_delta():
    metrics = compaction_metrics(_record(5), dict(_record(2), session_id=OTHER),
                                 same_session=False, session_replaced=True)
    assert metrics['total'] is None and metrics['during_task'] is None
    assert metrics['reason'] == 'session_changed'


def test_decreasing_count_is_not_a_negative_delta():
    metrics = compaction_metrics(_record(5), _record(4))
    assert metrics['during_task'] is None and metrics['reason'] == 'session_changed'


def test_repeated_reads_do_not_double_count(tmp_path):
    acp, projects = tmp_path / 'acp', tmp_path / 'projects'
    _store(acp, SESSION, [_summary('a'), _summary('b'), _summary('c')])
    _archive(projects, SESSION, 3)
    first = read(SESSION, acp=acp, projects=projects)
    second = read(SESSION, acp=acp, projects=projects)
    assert first['count'] == second['count'] == 3
    assert compaction_metrics(first, second)['during_task'] == 0


def test_accumulated_count_survives_a_new_process(tmp_path):
    acp, projects = tmp_path / 'acp', tmp_path / 'projects'
    _store(acp, SESSION, [_summary('a')])
    _archive(projects, SESSION, 1)
    before = read(SESSION, acp=acp, projects=projects)
    # A new task appends a summary; the reading is a fresh process (cache cleared).
    con = sqlite3.connect(acp / SESSION / 'store.db')
    con.execute('INSERT INTO blobs VALUES(?, ?)', ('a' * 64, json.dumps(_summary('b')).encode()))
    con.commit()
    con.close()
    _archive(projects, SESSION, 2)
    after = read(SESSION, acp=acp, projects=projects)
    assert after['count'] == 2
    assert compaction_metrics(before, after)['total'] == 2


# Public view: no fabricated time, caveat carried through.
def test_public_view_keeps_zero_without_time():
    view = public_compaction(_record(0))
    assert view['count'] == 0 and view['last_at'] is None
    assert view['reliability'] == 'observed' and view['reason'] == 'format_unverified'


def test_public_view_hides_unavailable_record():
    assert public_compaction(dict(available=False, count=None)) is None


# History reader keeps working with the new tuple return.
def test_summary_history_still_reads_bodies(tmp_path):
    acp = tmp_path / 'acp'
    _store(acp, SESSION, [_summary('first'), _summary('second TOKEN=secret-value')])
    history = read_summary_history(SESSION, acp_root=acp, projects_root=tmp_path / 'projects')
    assert history['available'] is True
    assert [row['number'] for row in history['summaries']] == [1, 2]
    assert 'secret-value' not in json.dumps(history)


def test_no_sensitive_content_in_metrics(tmp_path):
    acp = tmp_path / 'acp'
    _store(acp, SESSION, [_summary('private body'), {'role': 'user', 'content': 'raw prompt text'}])
    metrics = compaction_metrics(_record(0), read(SESSION, acp=acp))
    text = json.dumps(metrics)
    assert 'private body' not in text and 'raw prompt text' not in text
