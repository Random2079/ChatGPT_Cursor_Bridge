"""Owner closure of an unresolved pending inbox row, without replay or fake success."""
import json
from pathlib import Path

import pytest

from cli_dispatcher.delivery_dedupe import remember, seen
from cli_dispatcher.inbox_recovery import close_pending, main
from experiments.chrome_handoff.native_store import NativeStore

PIN = '0000c001-0000-4000-8000-00000000c001'
RESPONSE = 'pending-legacy-469'
ENVELOPE = json.dumps({'text': 'original command body', 'response_id': RESPONSE})
META = dict(owner_pid=12480, target='Helpdesk', route_task_id='task-469',
            result='pending', reason='queued_on_agent', executor='cursor_cli')


@pytest.fixture
def pending_inbox(tmp_path):
    inbox = tmp_path / 'inbox'
    inbox.mkdir()
    store = NativeStore(inbox / 'experimental-inbox.sqlite3', PIN)
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32,
                                      inbox=str(store.path))), encoding='utf-8')
    ledger = tmp_path / 'delivery_seen.json'
    original = json.dumps(META, ensure_ascii=False)
    with store.connect() as db:
        db.execute("INSERT INTO events VALUES(469,?,?,?,?,?,?)",
                   (PIN, RESPONSE, 'digest-469', ENVELOPE, 'pending', original))
        db.execute("INSERT INTO events VALUES(470,?,?,?,?,?,?)",
                   (PIN, 'other-pending', 'digest-470', ENVELOPE, 'pending', original))
    return dict(config=config, store=store, ledger=ledger, original=original, inbox=inbox)


def _row(store, event_id):
    with store.connect() as db:
        return dict(db.execute('SELECT id,response_id,digest,envelope,state,result FROM events WHERE id=?',
                               (event_id,)).fetchone())


def test_owner_closes_exact_pending_without_retry_or_fake_success(pending_inbox):
    box = pending_inbox
    calls = []

    def verify_inactive(result):
        calls.append(result['route_task_id'])

    close_pending(box['config'], box['ledger'], 469, RESPONSE,
                  reason='owner_closed_unresolved_pending', verify_inactive=verify_inactive)
    closed = _row(box['store'], 469)
    leftover = _row(box['store'], 470)
    saved = json.loads(closed['result'])
    assert closed['state'] == 'abandoned'
    assert closed['envelope'] == ENVELOPE
    assert closed['digest'] == 'digest-469'
    assert saved['original_result'] == json.loads(box['original'])
    assert saved['original_envelope'] == ENVELOPE
    assert saved['manual_resolution']['outcome'] == 'abandoned'
    assert saved['manual_resolution']['reason'] == 'owner_closed_unresolved_pending'
    assert saved.get('result') != 'sent'
    assert leftover['state'] == 'pending' and leftover['result'] == box['original']
    assert calls == ['task-469']
    assert seen(box['ledger'], PIN, RESPONSE)
    assert json.loads(closed['result'])['manual_resolution']['event_pin'] == PIN
    with pytest.raises(ValueError, match='уже закрыта'):
        close_pending(box['config'], box['ledger'], 469, RESPONSE,
                      reason='owner_closed_unresolved_pending', verify_inactive=verify_inactive)


def test_pending_close_refuses_wrong_id_live_owner_and_empty_reason(pending_inbox):
    box = pending_inbox
    with pytest.raises(ValueError, match='уже закрыта'):
        close_pending(box['config'], box['ledger'], 469, 'other-pending',
                      reason='owner_closed_unresolved_pending', verify_inactive=lambda _: None)
    with pytest.raises(ValueError, match='причин'):
        close_pending(box['config'], box['ledger'], 469, RESPONSE,
                      reason='  ', verify_inactive=lambda _: None)

    def live(_result):
        raise ValueError('Выход процесса исполнителя пока не подтверждён')

    with pytest.raises(ValueError, match='Выход процесса'):
        close_pending(box['config'], box['ledger'], 469, RESPONSE,
                      reason='owner_closed_unresolved_pending', verify_inactive=live)
    row = _row(box['store'], 469)
    assert row['state'] == 'pending' and row['result'] == box['original']
    assert not seen(box['ledger'], PIN, RESPONSE)


def test_pending_close_keeps_existing_ledger_entry(pending_inbox):
    box = pending_inbox
    remember(box['ledger'], PIN, RESPONSE)
    close_pending(box['config'], box['ledger'], 469, RESPONSE,
                  reason='owner_closed_unresolved_pending', verify_inactive=lambda _: None)
    assert seen(box['ledger'], PIN, RESPONSE)
    assert _row(box['store'], 469)['state'] == 'abandoned'


def test_owner_closes_pending_after_chat_rebind(pending_inbox):
    box = pending_inbox
    old_pin = '0000c005-0000-4000-8000-00000000c005'
    with box['store'].connect() as db:
        db.execute("UPDATE events SET pin=? WHERE id=469", (old_pin,))
    close_pending(box['config'], box['ledger'], 469, RESPONSE,
                  reason='owner_closed_unresolved_pending', verify_inactive=lambda _: None)
    closed = _row(box['store'], 469)
    saved = json.loads(closed['result'])
    assert closed['state'] == 'abandoned'
    assert saved['original_result'] == json.loads(box['original'])
    assert saved['manual_resolution']['event_pin'] == old_pin
    assert seen(box['ledger'], old_pin, RESPONSE)
    assert _row(box['store'], 470)['state'] == 'pending'


def test_cli_refuses_pending_close_without_owner_go(pending_inbox):
    box = pending_inbox
    with pytest.raises(SystemExit):
        main(['close-pending', '--config', str(box['config']), '--ledger', str(box['ledger']),
              '--event-id', '469', '--response-id', RESPONSE,
              '--reason', 'owner_closed_unresolved_pending'])
    assert _row(box['store'], 469)['state'] == 'pending'
