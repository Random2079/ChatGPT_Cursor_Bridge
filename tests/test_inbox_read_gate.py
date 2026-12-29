"""BRIDGE.CONTEXT.03 - an old unresolved incoming command must not block reads.

Incident reproduction: Helpdesk command #684 stayed ``uncertain``
(``execution_outcome_unconfirmed``) after a Bridge restart. Every later capture,
including ``bridge: list_agents``, was refused with the opaque
``pending_or_uncertain``. Only a manual closure unblocked it.

Guarantees kept here: the original task is never replayed, unknown or ambiguous
syntax stays blocked, and the refusal now names the blocking record.
"""
import hashlib
import json
import time

import pytest

from experiments.chrome_handoff.command_format import management_action, read_only_command
from experiments.chrome_handoff.native_store import (
    IncomingBlocked, NativeStore, blocker_view, event_result,
)

PIN = '0000c003-0000-4000-8000-00000000c003'
OTHER_PIN = '11111111-2222-4333-8444-555555555555'
NOW = 1798446400000
TASK = '@bridge\ntarget: Helpdesk\ngo\n@endbridge'
TASK_DOCS = '@bridge\ntarget: BridgeDocs\ntwo\n@endbridge'
READ = '@bridge\nbridge: list_agents\n@endbridge'


def _block(line):
    return '@bridge\n' + line + '\n@endbridge'


def _store(tmp_path, *, pin=PIN, name='inbox.sqlite3'):
    return NativeStore(tmp_path / name, pin)


def _hello(store, pin=PIN, document='doc-a'):
    return store.receive(dict(kind='hello', chat_id=pin, document_id=document))['lease']


def _capture(store, lease, *, response_id, text, pin=PIN, document='doc-a', age_ms=600):
    now = int(time.time() * 1000)
    return store.receive(dict(kind='candidate', chat_id=pin, document_id=document, lease=lease,
                              response_id=response_id, anchor_id='anchor', text=text, complete=True,
                              transition='streaming_to_complete', completed_at_ms=now - age_ms - 300,
                              detected_at_ms=now - age_ms,
                              sha256=hashlib.sha256(text.encode()).hexdigest()), binding_id='b1')


def _wedge(store, *, event_id, target='Helpdesk', reason='execution_outcome_unconfirmed',
           binding='b1', epoch=None, at_ms=NOW):
    """Turn one captured row into the state incident #684 was found in."""
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT result FROM events WHERE id=?', (event_id,)).fetchone()
        meta = event_result(row['result'])
        meta.update(target=target, project_id=target, executor='cursor_cli', gpt_binding=binding,
                    result='uncertain', reason=reason, bridge_received_at_ms=at_ms,
                    route_task_id='task-684')
        if epoch is not None:
            meta['binding_epoch'] = epoch
        db.execute("UPDATE events SET state='uncertain',result=? WHERE id=?",
                   (json.dumps(meta), event_id))
    return event_id


def _states(store):
    with store.connect() as db:
        return [(row['id'], row['state']) for row in
                db.execute('SELECT id,state FROM events ORDER BY id')]


@pytest.mark.parametrize('text', [
    'bridge: list_agents', 'bridge: list_projects', 'bridge: catalog',
    'bridge: list_models CursorCLI', 'bridge: models ACP',
    'bridge: list_sessions CursorCLI Helpdesk', 'bridge: sessions Codex p 2',
])
def test_management_reads_are_classified(text):
    assert management_action(text) is not None


@pytest.mark.parametrize('text', [
    'bridge: transfer_agent Helpdesk', 'bridge: rollback_agent Helpdesk',
    'bridge: update_agent Helpdesk model=auto', 'bridge: select_agent Helpdesk',
    'bridge: create_agent CursorCLI A p', 'bridge: create Codex p',
    'bridge: select Codex p 11111111-2222-4333-8444-555555555555',
    'bridge: list_agents extra', 'bridge: list_models Bad', 'bridge: sessions Codex p 0',
    'bridge: unknown_action', 'bridge: list_agents\nmodel: auto', 'just text',
])
def test_everything_else_is_not_a_proven_read(text):
    assert management_action(text) is None


def test_whole_message_must_be_one_management_line():
    assert read_only_command(READ) == 'list_agents'
    assert read_only_command(_block('bridge: list_projects')) == 'list_projects'
    assert read_only_command(TASK) is None
    assert read_only_command('@bridge\ntarget: Helpdesk\nbridge: list_agents\n@endbridge') is None
    assert read_only_command('@bridge\nbridge: list_agents\nmodel: auto\n@endbridge') is None
    assert read_only_command('@bridge\nbridge: transfer_agent Helpdesk\n@endbridge') is None


def test_old_uncertain_helpdesk_no_longer_blocks_list_agents(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    old = _wedge(store, event_id=_capture(store, lease, response_id='resp-684', text=TASK)['event_id'])
    read = _capture(store, lease, response_id='resp-703', text=READ)
    assert read['ok'] is True
    states = dict(_states(store))
    assert states[old] == 'uncertain'
    assert states[read['event_id']] == 'captured'


def test_every_allowlisted_read_passes_an_old_uncertain(tmp_path):
    reads = ('bridge: list_projects', 'bridge: list_models ACP', 'bridge: catalog',
             'bridge: list_sessions CursorCLI Helpdesk', 'bridge: models Codex')
    for index, line in enumerate(reads):
        folder = tmp_path / str(index)
        store = _store(folder)
        lease = _hello(store)
        _wedge(store, event_id=_capture(store, lease, response_id='old', text=TASK)['event_id'])
        _capture(store, lease, response_id='new', text=_block(line))


def test_original_task_is_never_replayed(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    old = _wedge(store, event_id=_capture(store, lease, response_id='resp-684', text=TASK)['event_id'])
    with pytest.raises(ValueError, match='duplicate_response_id'):
        _capture(store, lease, response_id='resp-684', text=TASK)
    with pytest.raises(IncomingBlocked) as error:
        _capture(store, lease, response_id='resp-900', text=TASK)
    assert [row['id'] for row in error.value.blockers] == [old]


def test_conflicting_request_to_the_same_executor_stays_blocked(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    _wedge(store, event_id=_capture(store, lease, response_id='old', text=TASK)['event_id'])
    with pytest.raises(IncomingBlocked):
        _capture(store, lease, response_id='new', text='@bridge\ntarget: Helpdesk\nother work\n@endbridge')


def test_unknown_or_ambiguous_target_stays_blocked(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    _wedge(store, event_id=_capture(store, lease, response_id='old', text=TASK)['event_id'])
    for index, text in enumerate(('@bridge\ntarget: NoSuchAgent\ngo\n@endbridge',
                                  _block('bridge: transfer_agent Helpdesk'),
                                  _block('bridge: update_agent Helpdesk model=auto'))):
        with pytest.raises(IncomingBlocked):
            _capture(store, lease, response_id=f'r{index}', text=text)
    # Malformed syntax is rejected by the grammar itself, before the gate.
    with pytest.raises(ValueError, match='incomplete_or_invalid_command'):
        _capture(store, lease, response_id='bad', text='@bridge\nno target at all\n@endbridge')


def test_two_uncertain_records_are_reported_together(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    # Both captures happen before either is marked uncertain.
    first_id = _capture(store, lease, response_id='r1', text=TASK)['event_id']
    second_id = _capture(store, lease, response_id='r2', text=TASK_DOCS)['event_id']
    first = _wedge(store, event_id=first_id, target='Helpdesk')
    second = _wedge(store, event_id=second_id, target='BridgeDocs')
    with pytest.raises(IncomingBlocked) as error:
        _capture(store, lease, response_id='r3', text=TASK)
    ids = [row['id'] for row in error.value.blockers]
    assert ids == sorted([first, second])
    assert {row['target'] for row in error.value.blockers} == {'Helpdesk', 'BridgeDocs'}


def test_foreign_binding_does_not_block_this_chat(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    _wedge(store, event_id=_capture(store, lease, response_id='old', text=TASK)['event_id'],
           binding='foreign-binding')
    _capture(store, lease, response_id='new', text='@bridge\ntarget: Helpdesk\nother\n@endbridge')


def test_manual_closure_keeps_working_without_replay(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    old = _wedge(store, event_id=_capture(store, lease, response_id='old', text=TASK)['event_id'])
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("UPDATE events SET state='abandoned' WHERE id=?", (old,))
    _capture(store, lease, response_id='new', text='@bridge\ntarget: Helpdesk\nother\n@endbridge')
    with store.connect() as db:
        archived = db.execute('SELECT state FROM events_archive WHERE id=?', (old,)).fetchone()
    # The closed row is either still active as abandoned or archived as abandoned;
    # in both cases it was never replayed.
    states = dict(_states(store))
    assert states.get(old, 'abandoned') == 'abandoned'
    assert archived is None or archived['state'] == 'abandoned'


def test_blocker_view_carries_no_task_text_or_secrets(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    secret_text = '@bridge\ntarget: Helpdesk\nTOKEN=super-secret-value\n@endbridge'
    old = _capture(store, lease, response_id='old', text=secret_text)
    _wedge(store, event_id=old['event_id'])
    with pytest.raises(IncomingBlocked) as error:
        _capture(store, lease, response_id='new', text='@bridge\ntarget: Helpdesk\nother\n@endbridge')
    payload = json.dumps(error.value.blockers, ensure_ascii=False)
    assert 'super-secret-value' not in payload and 'TOKEN' not in payload
    assert set(error.value.blockers[0]) == {'id', 'target', 'at_ms', 'age_ms', 'reason', 'state'}


def test_blocker_view_reports_age_and_reason():
    view = blocker_view(684, dict(target='Helpdesk', bridge_received_at_ms=NOW - 60_000,
                                  reason='execution_outcome_unconfirmed'), now_ms=NOW)
    assert view == dict(id=684, target='Helpdesk', at_ms=NOW - 60_000, age_ms=60_000,
                        reason='execution_outcome_unconfirmed', state='uncertain')


def test_concurrent_captures_accept_one_and_refuse_the_duplicate(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    first = _capture(store, lease, response_id='r1', text=READ)
    with pytest.raises(ValueError, match='duplicate_response_id'):
        _capture(store, lease, response_id='r1', text=READ)
    assert first['ok'] is True


def test_restart_keeps_the_block_and_the_read_passes(tmp_path):
    path = tmp_path / 'inbox.sqlite3'
    store = NativeStore(path, PIN)
    lease = _hello(store)
    _wedge(store, event_id=_capture(store, lease, response_id='old', text=TASK)['event_id'])
    reopened = NativeStore(path, PIN)
    with pytest.raises(IncomingBlocked):
        _capture(reopened, lease, response_id='new-task',
                 text='@bridge\ntarget: Helpdesk\nother\n@endbridge')
    _capture(reopened, lease, response_id='new-read', text=READ)


def _strict_store(tmp_path, *, epoch=5):
    store = NativeStore(tmp_path / 'inbox.sqlite3', PIN, epoch_enabled=True)
    lease = _hello(store)
    channel = dict(strict=True, epoch=epoch, binding_id='b1')
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT OR REPLACE INTO source_epoch(id,lease_hash,binding_id,epoch) VALUES(1,?,?,?)',
                   (hashlib.sha256(lease.encode()).hexdigest(), 'b1', epoch))
    return store, lease, channel


def _strict_capture(store, lease, channel, *, response_id, text, epoch=5):
    now = int(time.time() * 1000)
    return store.receive(dict(kind='candidate', chat_id=PIN, document_id='doc-a', lease=lease,
                              response_id=response_id, anchor_id='anchor', text=text, complete=True,
                              transition='streaming_to_complete', completed_at_ms=now - 900,
                              detected_at_ms=now - 600, binding_id='b1', binding_epoch=epoch,
                              sha256=hashlib.sha256(text.encode()).hexdigest()),
                         binding_id='b1', current_binding=lambda: (PIN, 'b1', channel))


def test_epoch_mismatch_is_not_treated_as_ours(tmp_path):
    store, lease, channel = _strict_store(tmp_path)
    old = _wedge(store, event_id=_strict_capture(store, lease, channel, response_id='old',
                                                 text=TASK)['event_id'], binding='b1', epoch=4)
    # Same chat but an older binding epoch: this record is not the live generation,
    # so it neither blocks a read nor a new task.
    _strict_capture(store, lease, channel, response_id='read', text=READ)
    _strict_capture(store, lease, channel, response_id='task',
                    text='@bridge\ntarget: Helpdesk\nother\n@endbridge')
    with store.connect() as db:
        state = db.execute('SELECT state FROM events WHERE id=?', (old,)).fetchone()['state']
    assert state == 'uncertain'


def test_same_epoch_still_blocks_a_task_but_not_a_read(tmp_path):
    store, lease, channel = _strict_store(tmp_path)
    _wedge(store, event_id=_strict_capture(store, lease, channel, response_id='old',
                                           text=TASK)['event_id'], binding='b1', epoch=5)
    _strict_capture(store, lease, channel, response_id='read', text=READ)
    with pytest.raises(IncomingBlocked):
        _strict_capture(store, lease, channel, response_id='task',
                        text='@bridge\ntarget: Helpdesk\nother\n@endbridge')


def test_uncertain_from_another_pin_is_ignored(tmp_path):
    store = _store(tmp_path)
    lease = _hello(store)
    other = NativeStore(tmp_path / 'other.sqlite3', OTHER_PIN)
    other_lease = _hello(other, pin=OTHER_PIN, document='doc-b')
    _wedge(other, event_id=_capture(other, other_lease, response_id='x', text=TASK,
                                    pin=OTHER_PIN, document='doc-b')['event_id'], binding='b1')
    _capture(store, lease, response_id='fine', text='@bridge\ntarget: Helpdesk\nother\n@endbridge')
