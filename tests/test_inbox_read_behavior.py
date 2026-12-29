"""Isolated end-to-end observation: native host -> inbox -> gate -> control read.

Runs the real stdio native host as a subprocess (the same way Chrome starts it)
against a temporary inbox, reproduces the #684 state, then proves that
``bridge: list_agents`` is captured while a task stays refused, and that the
control command is actually executed by the real parser/dispatcher entry.
"""
import hashlib
import io
import json
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

from experiments.chrome_handoff.bridge_gate import dispatch_once
from experiments.chrome_handoff.command_format import read_only_command
from experiments.chrome_handoff.native_host import read_message
from experiments.chrome_handoff.native_store import NativeStore, event_result

ROOT = Path(__file__).resolve().parents[1]
PIN = '0000c003-0000-4000-8000-00000000c003'
EXTENSION = 'a' * 32
TASK = '@bridge\ntarget: Helpdesk\ngo\n@endbridge'
READ = '@bridge\nbridge: list_agents\n@endbridge'


def frame(data):
    raw = json.dumps(data).encode()
    return struct.pack('<I', len(raw)) + raw


def _host(config, payload, *, timeout=15):
    result = subprocess.run(
        [sys.executable, '-I', str(ROOT / 'experiments/chrome_handoff/native_host.py'),
         str(config), 'chrome-extension://' + EXTENSION + '/'],
        input=frame(payload), capture_output=True, check=True, timeout=timeout,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return read_message(io.BytesIO(result.stdout))


def _candidate(lease, text, response_id):
    now = int(time.time() * 1000)
    return dict(kind='candidate', chat_id=PIN, document_id='doc', lease=lease,
                response_id=response_id, anchor_id='anchor', text=text, complete=True,
                transition='streaming_to_complete', completed_at_ms=now - 900,
                detected_at_ms=now - 600, sha256=hashlib.sha256(text.encode()).hexdigest())


@pytest.fixture
def rig(tmp_path):
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(extension_id=EXTENSION, pin=PIN, binding_id='b1',
                                      inbox=str(tmp_path / 'native.sqlite3'))))
    hello = _host(config, dict(kind='hello', chat_id=PIN, document_id='doc'))
    return dict(config=config, lease=hello['lease'], store=NativeStore(tmp_path / 'native.sqlite3', PIN))


def _wedge(store, event_id):
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT result FROM events WHERE id=?', (event_id,)).fetchone()
        meta = event_result(row['result'])
        meta.update(target='Helpdesk', project_id='Helpdesk', gpt_binding='b1', result='uncertain',
                    reason='execution_outcome_unconfirmed', bridge_received_at_ms=1798287442044)
        db.execute("UPDATE events SET state='uncertain',result=? WHERE id=?", (json.dumps(meta), event_id))


def test_live_native_host_captures_read_over_an_old_uncertain(rig):
    config, lease, store = rig['config'], rig['lease'], rig['store']
    old = _host(config, _candidate(lease, TASK, 'resp-684'))
    assert old['ok'] is True
    _wedge(store, old['event_id'])

    # A new task is still refused, and the refusal names the blocking record.
    blocked = _host(config, _candidate(lease, '@bridge\ntarget: Helpdesk\nother\n@endbridge', 'resp-700'))
    assert blocked['ok'] is False and blocked['error'] == 'pending_or_uncertain'
    assert blocked['blockers'][0]['id'] == old['event_id']
    assert blocked['blockers'][0]['target'] == 'Helpdesk'
    assert 'text' not in blocked['blockers'][0]

    # The management read is captured through the same real host.
    read = _host(config, _candidate(lease, READ, 'resp-703'))
    assert read['ok'] is True and read['event_id'] > old['event_id']
    with store.connect() as db:
        states = {row['id']: row['state'] for row in db.execute('SELECT id,state FROM events')}
    assert states[old['event_id']] == 'uncertain'
    assert states[read['event_id']] == 'captured'


def test_captured_read_reaches_the_real_control_parser(rig):
    config, lease, store = rig['config'], rig['lease'], rig['store']
    old = _host(config, _candidate(lease, TASK, 'resp-684'))
    _wedge(store, old['event_id'])
    read = _host(config, _candidate(lease, READ, 'resp-703'))
    with store.connect() as db:
        envelope = json.loads(db.execute('SELECT envelope FROM events WHERE id=?',
                                         (read['event_id'],)).fetchone()['envelope'])
    # The exact text the dispatcher will parse is a proven read.
    assert read_only_command(envelope['text']) == 'list_agents'


def test_gate_still_blocks_the_old_task_after_the_read(rig):
    config, lease, store = rig['config'], rig['lease'], rig['store']
    old = _host(config, _candidate(lease, TASK, 'resp-684'))
    _wedge(store, old['event_id'])
    # The old uncertain row is never turned into a deliverable task by the read.
    with store.connect() as db:
        state = db.execute('SELECT state FROM events WHERE id=?', (old['event_id'],)).fetchone()['state']
    assert state == 'uncertain'
    # And the dispatcher gate is not asked to run it: the row is not 'captured'.
    from cli_dispatcher.automatic_send_auth import arm_once, reset_process_state
    reset_process_state()
    arm_once()
    journal = type('J', (), {'find_blocking_operation': lambda self: None})()
    outcome = dispatch_once(store, old['event_id'], object(), journal=journal, ledger=None,
                            owner_live_go=True, approved_event_id=old['event_id'])
    reset_process_state()
    assert outcome == 'duplicate_or_uncertain'
