"""Bounded capture metadata, isolated from the command inbox and its writer."""
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

MAX_EVENTS = 4096
BATCH_SIZE = 32
RETENTION_MS = 14 * 24 * 60 * 60 * 1000
STAGES = frozenset('source decision candidate transfer visual native inbox'.split())
REASONS = frozenset('''
    detected baseline_seeded source_verified source_rejected document_changed
    snapshot_unproven page_not_ready conversation_surface_ambiguous conversation_surface_missing
    conversation_scope_ambiguous conversation_scope_pin_mismatch message_pin_mismatch
    composer_missing composer_ambiguous message_id_missing message_id_duplicate message_id_ambiguous
    message_content_missing message_content_ambiguous assistant_state_missing no_turns
    generation_active not_at_latest pin_mismatch not_selected not_gpt_conversation
    baseline_or_DOM_unproven identity_or_order_unproven streaming state_pending stabilizing
    stabilizing_wait no_streaming_seen is_baseline_anchor marker_missing marker_incomplete
    marker_ambiguous marker_invalid anchor_unset emitted candidate_received capture_worker_rejected
    capture_native_error capture_native_rejected capture_visual_error capture_inbox_written
    candidate_forwarded visual_requested visual_ready visual_marker_missing visual_marker_ambiguous
    visual_required visual_sha_without_path invalid_visual_path invalid_visual_sha
    digest_mismatch timestamp_unproven unexpected_fields incomplete_or_invalid_command
    native_timeout native_channel_closed native_reply_invalid native_refused native_io_error
    native_config_unavailable native_binding_unconfirmed observation_stopped inbox_busy
    inbox_unavailable experimental_inbox_full pending_or_uncertain duplicate_response_id
    duplicate invalid_event session_missing document_missing binding_changed source_unverified
    witness_recovered
    source_mismatch:selection_missing source_mismatch:tab_id source_mismatch:frame_id
    source_mismatch:document_lifecycle source_mismatch:document_id source_mismatch:url_pin
    source_mismatch_url_pin not_GPT_conversation tab_response_timeout unknown_action
    block_taller_than_viewport screenshot_failed region_unverified debugger_attach_failed
    capture_visual_failed visual_marker_duplicate visual_markers_unavailable visual_markers_script_missing
    visual_scroll_failed visual_markers_lost_after_scroll visual_bounds_too_small visual_capture_empty
    visual_blank_frame visual_save_failed visual_block_taller_than_viewport unexpected_error
'''.split())
IDENTIFIER = re.compile(
    r'(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}|fallback-turn-[0-9]{1,8})\Z')


def identifier(value):
    return value.lower() if isinstance(value, str) and IDENTIFIER.fullmatch(value) else ''


def trace_path(inbox):
    return Path(inbox).with_name('capture-trace.sqlite3')


def save_trace(inbox, events):
    if not isinstance(events, list) or not 1 <= len(events) <= BATCH_SIZE:
        raise ValueError('invalid_capture_trace')
    now = time.time_ns() // 1_000_000
    rows = []
    for row in events:
        if not isinstance(row, dict):
            continue
        at = row.get('at_ms')
        stage, reason, cause = (row.get(key) for key in ('stage', 'reason', 'cause'))
        if (type(at) is not int or not now - RETENTION_MS <= at <= now + 60_000
                or not isinstance(stage, str) or stage not in STAGES):
            continue
        reason = reason if isinstance(reason, str) and reason in REASONS else 'unexpected_error'
        cause = cause if isinstance(cause, str) and cause in REASONS else ''
        response, doc, binding = (identifier(row.get(key)) for key in
                                  ('response_id', 'document_id', 'binding_id'))
        inbox_id = row.get('inbox_id')
        inbox_id = inbox_id if type(inbox_id) is int and 0 < inbox_id < 2**53 else 0
        # Collapse repeated decisions within a minute. Replaying a lost ACK remains idempotent.
        rows.append((at // 60_000, at, stage, reason, cause, response, doc, binding, inbox_id))
    with closing(sqlite3.connect(trace_path(inbox), timeout=.25)) as db, db:
        db.execute('PRAGMA max_page_count=2048')
        db.execute('''CREATE TABLE IF NOT EXISTS trace (
            bucket INTEGER NOT NULL, at_ms INTEGER NOT NULL, stage TEXT NOT NULL,
            reason TEXT NOT NULL, cause TEXT NOT NULL, response_id TEXT NOT NULL,
            document_id TEXT NOT NULL, binding_id TEXT NOT NULL, inbox_id INTEGER NOT NULL,
            UNIQUE(bucket, stage, reason, cause, response_id, document_id, binding_id, inbox_id))''')
        db.execute('DELETE FROM trace WHERE at_ms < ?', (now - RETENTION_MS,))
        db.executemany('INSERT OR IGNORE INTO trace VALUES (?,?,?,?,?,?,?,?,?)', rows)
        db.execute('''DELETE FROM trace WHERE rowid IN
            (SELECT rowid FROM trace ORDER BY rowid DESC LIMIT -1 OFFSET ?)''', (MAX_EVENTS,))


def read_trace(inbox, response='', *, limit=100, document='', binding='', inbox_id=0):
    path = trace_path(inbox).resolve()
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.25)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('''SELECT at_ms,stage,reason,cause,response_id,document_id,binding_id,inbox_id
            FROM trace WHERE at_ms >= ?
            AND ((? = '' AND ? = 0) OR (? <> '' AND response_id = ?) OR (? <> 0 AND inbox_id = ?))
            AND (? = '' OR document_id = ?) AND (? = '' OR binding_id IN ('', ?))
            ORDER BY at_ms DESC,rowid DESC LIMIT ?''',
            (time.time_ns() // 1_000_000 - RETENTION_MS, response, inbox_id, response, response, inbox_id, inbox_id,
             document, document, binding, binding, limit))
        return [dict(row) for row in rows]
