"""One delivery gate for a captured extension event. No service Chrome and no old listener.

The native host never imports this module. DesktopService calls it while the
auto-send switch is on, or while a leftover one-shot permit is armed. Without
that permit the function returns before Cursor is touched.
"""
import hashlib
import json
import time

from cli_dispatcher.auto_transfer import addressed_command
from cli_dispatcher.automatic_send_auth import claim, status, stopped
from cli_dispatcher.delivery_dedupe import remember, seen


def dispatch_once(store, event_id, cursor, *, journal, ledger, owner_live_go=False, approved_event_id=None):
    if not owner_live_go:
        return 'offline_only'
    if approved_event_id != event_id:
        return 'exact_event_approval_required'
    if stopped():
        return 'source_conflict_or_stop'
    if status()['mode'] not in ('once', 'on'):
        return 'one_shot_required'
    if journal is None:
        return 'journal_unavailable'
    if journal.find_blocking_operation():
        return 'journal_pending_or_uncertain'
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM events WHERE id=?', (event_id,)).fetchone()
        if not row or row['state'] != 'captured':
            return 'duplicate_or_uncertain'
        event = json.loads(row['envelope'])
        if seen(ledger, store.pin, event['response_id']):
            return 'already_seen_by_other_source'
        source = db.execute('SELECT * FROM source WHERE id=1').fetchone()
        if (event['chat_id'] != store.pin
                or not source or source['doc'] != event['document_id']
                or hashlib.sha256(source['lease'].encode()).hexdigest() != event['lease_hash']
                or row['digest'] != hashlib.sha256(event['text'].encode('utf-8')).hexdigest()
                or event.get('complete') is not True
                or event.get('transition') != 'streaming_to_complete'
                or abs(time.time() * 1000 - event['native_received_at_ms']) > 15000):
            return 'pin_content_or_age_unproven'
        if not cursor.verify():
            return 'cursor_unverified'
        body = addressed_command(event['text'])
        if not body:
            return 'invalid_command'
        if not remember(ledger, store.pin, event['response_id']):
            return 'already_seen_by_other_source'
        received_at = int(time.time() * 1000)
        db.execute("UPDATE events SET state='pending',result=? WHERE id=?",
                   (json.dumps(dict(bridge_received_at_ms=received_at)), event_id))
    permit = claim()
    result = 'uncertain'
    try:
        if permit is None or stopped():
            result = 'stopped'
        else:
            cursor.deliver_auto(body, permit=permit, trace_id=event['response_id'])
            result = cursor.last_result if cursor.last_result in ('sent', 'refused', 'stopped', 'disarmed') else 'uncertain'
    finally:
        with store.connect() as db:
            db.execute('UPDATE events SET state=?,result=? WHERE id=?',
                       (result, json.dumps(dict(result=result, bridge_received_at_ms=received_at,
                            delivery_returned_at_ms=int(time.time() * 1000),
                            reason=str(getattr(cursor, 'refusal_reason', '') or ''))), event_id))
    return result
