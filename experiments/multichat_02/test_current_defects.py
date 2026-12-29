"""Reproduce MULTICHAT.01 audit risks against live modules on temporary data."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from experiments.chrome_handoff.native_store import NativeStore
from experiments.chrome_handoff.native_host import rebind
from experiments.multichat_02.current_stand import (
    BIND_A, BIND_B, DOC_A, DOC_B, PIN_A, PIN_B, enqueue_return, hello,
    recover_decision, write_live_channel)
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.gpt_return_protocol import GptReturnProtocol
from cli_dispatcher import gpt_return_auth
from cli_dispatcher.native_channel import screen_return
from bridge.send_journal.store import SendJournal, SendJournalBlocked


@pytest.fixture
def live_root(tmp_path):
    write_live_channel(tmp_path, pin=PIN_A, binding_id=BIND_A, epoch=1)
    return tmp_path


def test_native_store_holds_only_one_source_row(live_root):
    store = NativeStore(live_root / 'experimental-inbox.sqlite3', PIN_A, epoch_enabled=True)
    first = hello(store, pin=PIN_A, binding_id=BIND_A, document_id=DOC_A)
    second = hello(store, pin=PIN_A, binding_id=BIND_A, document_id=DOC_B)
    assert first['lease'] != second['lease']
    with store.connect() as db:
        rows = db.execute('SELECT pin, doc, lease FROM source').fetchall()
    assert len(rows) == 1
    assert rows[0]['doc'] == DOC_B
    with pytest.raises(ValueError, match='source_unverified'):
        store.receive(
            dict(kind='candidate', chat_id=PIN_A, document_id=DOC_A, lease=first['lease'],
                 response_id='r1', anchor_id='a1', text='bridge: list_agents',
                 complete=True, transition='streaming_to_complete',
                 completed_at_ms=1, detected_at_ms=400, sha256='00'),
            binding_id=BIND_A,
            current_binding=lambda: (PIN_A, BIND_A, dict(strict=True, epoch=1, binding_id=BIND_A)),
        )


def test_native_store_rejects_second_pin_without_rebind(live_root):
    store = NativeStore(live_root / 'experimental-inbox.sqlite3', PIN_A, epoch_enabled=True)
    with pytest.raises(ValueError, match='pin_mismatch'):
        store.receive(dict(kind='hello', chat_id=PIN_B, document_id=DOC_B),
                      binding_id=BIND_A,
                      current_binding=lambda: (PIN_A, BIND_A, dict(strict=True, epoch=1)))


def test_rebind_to_another_chat_replaces_the_only_binding(live_root):
    config_path = live_root / 'config.json'
    config = json.loads(config_path.read_text(encoding='utf-8'))
    store = NativeStore(live_root / 'experimental-inbox.sqlite3', PIN_A, epoch_enabled=True)
    hello(store, pin=PIN_A, binding_id=BIND_A, document_id=DOC_A)
    updated = rebind(config, config_path, store, dict(kind='rebind', chat_id=PIN_B))
    assert updated['pin'] == PIN_B
    assert updated['binding_id'] != BIND_A
    live = json.loads(config_path.read_text(encoding='utf-8'))
    assert live['pin'] == PIN_B
    # The previous conversation is no longer the configured channel.
    store.pin = live['pin']
    with pytest.raises(ValueError, match='pin_mismatch'):
        store.receive(dict(kind='hello', chat_id=PIN_A, document_id=DOC_A),
                      binding_id=live['binding_id'],
                      current_binding=lambda: (live['pin'], live['binding_id'],
                                               dict(strict=True, epoch=live.get('binding_epoch', 2))))


def test_archive_stale_returns_when_current_channel_is_the_other_binding(live_root):
    queue = GptReturnQueue(live_root / 'gpt_return', extension=True)
    item_a = enqueue_return(queue, chat_id=PIN_A, binding=BIND_A, epoch=1,
                            task_id='task-a', text='answer A')
    item_b = enqueue_return(queue, chat_id=PIN_B, binding=BIND_B, epoch=2,
                            task_id='task-b', text='answer B')
    assert item_a['status'] == 'pending'
    queue.archive_stale_returns(dict(epoch=2, binding_id=BIND_B, strict=True, retired=[BIND_A]))
    snap = {row['item_id']: row for row in queue.snapshot()['items']}
    assert snap[item_a['item_id']]['status'] == 'archived'
    assert snap[item_a['item_id']]['detail'] in ('binding_mismatch', 'binding_retired', 'epoch_stale')
    assert snap[item_b['item_id']]['status'] == 'pending'


def test_poll_of_current_binding_archives_the_other_ready_return(live_root):
    queue = GptReturnQueue(live_root / 'gpt_return', extension=True)
    item_a = enqueue_return(queue, chat_id=PIN_A, binding=BIND_A, epoch=1,
                            task_id='task-a', text='answer A')
    item_b = enqueue_return(queue, chat_id=PIN_B, binding=BIND_B, epoch=1,
                            task_id='task-b', text='answer B')
    store = NativeStore(live_root / 'experimental-inbox.sqlite3', PIN_A, epoch_enabled=True)
    lease = hello(store, pin=PIN_A, binding_id=BIND_A, document_id=DOC_A)['lease']
    gpt_return_auth.reset_process_state()
    gpt_return_auth.arm_on()
    protocol = GptReturnProtocol(queue, live_root / 'config.json', require_binding_epoch=True)
    reply = protocol.handle(dict(kind='return_poll', chat_id=PIN_A, document_id=DOC_A,
                                 lease=lease, insert_guard=True, binding_id=BIND_A,
                                 binding_epoch=1))
    assert reply.get('ok') is True
    snap = {row['item_id']: row for row in queue.snapshot()['items']}
    # Exact bound: polling the live binding archives every ready item that
    # screen_return rejects against THIS single current channel.
    assert snap[item_b['item_id']]['status'] == 'archived'
    assert snap[item_a['item_id']]['status'] == 'pending'
    gpt_return_auth.reset_process_state()


def test_single_self_offer_is_replaced_by_the_next_poll_identity(live_root):
    queue = GptReturnQueue(live_root / 'gpt_return', extension=True)
    enqueue_return(queue, chat_id=PIN_A, binding=BIND_A, epoch=1,
                   task_id='task-a', text='answer A')
    store = NativeStore(live_root / 'experimental-inbox.sqlite3', PIN_A, epoch_enabled=True)
    lease_a = hello(store, pin=PIN_A, binding_id=BIND_A, document_id=DOC_A)['lease']
    gpt_return_auth.reset_process_state()
    gpt_return_auth.arm_on()
    protocol = GptReturnProtocol(queue, live_root / 'config.json', require_binding_epoch=True)
    first = protocol.handle(dict(kind='return_poll', chat_id=PIN_A, document_id=DOC_A,
                                 lease=lease_a, insert_guard=True, binding_id=BIND_A,
                                 binding_epoch=1))
    grant_a = first['offer']['grant']
    assert protocol.offer is not None
    # Switch the only configured channel to conversation B, as a live rebind does.
    write_live_channel(live_root, pin=PIN_B, binding_id=BIND_B, epoch=1)
    store_b = NativeStore(live_root / 'experimental-inbox.sqlite3', PIN_B, epoch_enabled=True)
    lease_b = hello(store_b, pin=PIN_B, binding_id=BIND_B, document_id=DOC_B)['lease']
    enqueue_return(queue, chat_id=PIN_B, binding=BIND_B, epoch=1,
                   task_id='task-b', text='answer B')
    protocol.config_path = live_root / 'config.json'
    second = protocol.handle(dict(kind='return_poll', chat_id=PIN_B, document_id=DOC_B,
                                  lease=lease_b, insert_guard=True, binding_id=BIND_B,
                                  binding_epoch=1))
    assert second.get('ok') is True
    assert protocol.offer is not None
    assert protocol.offer['grant'] != grant_a
    stale = protocol.handle(dict(
        kind='return_prepare', chat_id=PIN_A, document_id=DOC_A, lease=lease_a,
        item_id=first['offer']['item_id'], binding_id=BIND_A, grant=grant_a,
        payload_sha256=first['offer']['payload_sha256'], binding_epoch=1))
    assert stale.get('ok') is False
    gpt_return_auth.reset_process_state()


def test_recover_saved_return_uses_the_single_current_binding(live_root):
    item_a = dict(gpt_binding=BIND_A, binding_epoch=1, task_id='task-a')
    current_b = dict(epoch=2, binding_id=BIND_B, strict=True, retired=[BIND_A], pin=PIN_B)
    verdict = recover_decision(item_a, current_b)
    assert verdict['allowed'] is False
    assert verdict['reason'] in ('epoch_stale', 'binding_retired', 'binding_mismatch')
    current_a = dict(epoch=1, binding_id=BIND_A, strict=True, retired=[], pin=PIN_A)
    assert screen_return(item_a, current_a)['allowed'] is True


def test_journal_blocking_operation_is_global(tmp_path):
    journal = SendJournal(tmp_path / 'send.sqlite3')
    src_a = SimpleNamespace(journal_identity='chatgpt|pin=' + PIN_A)
    dst_a = SimpleNamespace(journal_identity='cursor|alias=A')
    src_b = SimpleNamespace(journal_identity='chatgpt|pin=' + PIN_B)
    dst_b = SimpleNamespace(journal_identity='cursor|alias=B')
    op = journal.begin_send(source=src_a, recipient=dst_a,
                            raw_source_response='raw-A', send_payload='payload-A')
    blocker = journal.find_blocking_operation()
    assert blocker is not None
    assert blocker.operation_id == op
    with pytest.raises(SendJournalBlocked):
        journal.begin_send(source=src_b, recipient=dst_b,
                           raw_source_response='raw-B', send_payload='payload-B')
    journal.close()


def test_uncertain_inbox_blocks_only_same_pin_and_binding(live_root):
    store = NativeStore(live_root / 'experimental-inbox.sqlite3', PIN_A, epoch_enabled=True)
    lease = hello(store, pin=PIN_A, binding_id=BIND_A, document_id=DOC_A)['lease']
    with store.connect() as db:
        db.execute("INSERT INTO events(id,pin,response_id,digest,envelope,state,result) "
                   "VALUES(1,?,?,?,?, 'uncertain', ?)",
                   (PIN_A, 'oldresp', 'd', '{}',
                    json.dumps(dict(gpt_binding=BIND_A, binding_epoch=1, target='Helpdesk',
                                    reason='execution_outcome_unconfirmed',
                                    bridge_received_at_ms=1))))
    from experiments.chrome_handoff.command_format import parse_command
    text = '@bridge\ntarget: ProbeAgent\nhello\n@endbridge'
    assert parse_command(text)
    import hashlib, time
    now = int(time.time() * 1000)
    digest = hashlib.sha256(text.encode()).hexdigest()
    with pytest.raises(Exception) as caught:
        store.receive(
            dict(kind='candidate', chat_id=PIN_A, document_id=DOC_A, lease=lease,
                 response_id='newresp', anchor_id='anchor1', text=text, complete=True,
                 transition='streaming_to_complete', completed_at_ms=now - 600,
                 detected_at_ms=now, sha256=digest, binding_id=BIND_A, binding_epoch=1),
            binding_id=BIND_A,
            current_binding=lambda: (PIN_A, BIND_A, dict(strict=True, epoch=1, binding_id=BIND_A,
                                                         retired=[])),
        )
    assert 'pending_or_uncertain' in str(caught.value)
    # Bound: a different pin never reaches this store at all.
    with pytest.raises(ValueError, match='pin_mismatch'):
        store.receive(dict(kind='hello', chat_id=PIN_B, document_id=DOC_B),
                      binding_id=BIND_B,
                      current_binding=lambda: (PIN_B, BIND_B, dict(strict=True, epoch=1)))
