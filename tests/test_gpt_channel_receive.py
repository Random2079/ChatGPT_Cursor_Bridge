"""MULTICHAT.04.2 — isolated inbox receive for two independent channels."""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import GptChannelRegistry
from experiments.chrome_handoff.native_host import read_message
from experiments.chrome_handoff.native_store import NativeStore, event_result

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
EXTENSION = 'a' * 32
REPO = Path(__file__).resolve().parents[1]
HOST = REPO / 'experiments' / 'chrome_handoff' / 'native_host.py'
TASK = '@bridge\ntarget: Helpdesk\ngo\n@endbridge'
TASK_B = '@bridge\ntarget: Helpdesk\nother\n@endbridge'
READ = '@bridge\nbridge: list_agents\n@endbridge'


def frame(data):
    raw = json.dumps(data).encode()
    return struct.pack('<I', len(raw)) + raw


def _wait_file(path: Path, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return
        time.sleep(0.02)
    raise AssertionError(f'timeout waiting for {path}')


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()
        proc.wait(timeout=10)


def _host(config: Path, payload: dict, *, timeout: float = 15) -> dict:
    result = subprocess.run(
        [sys.executable, '-I', str(HOST), str(config),
         'chrome-extension://' + EXTENSION + '/'],
        input=frame(payload), capture_output=True, check=True, timeout=timeout,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return read_message(io.BytesIO(result.stdout))


def _hello(pin: str, document_id: str, tab_id: int, **extra) -> dict:
    message = dict(kind='hello', chat_id=pin, document_id=document_id, tab_id=tab_id)
    message.update(extra)
    return message


def _candidate(pin: str, document_id: str, tab_id: int, lease: str, *,
               response_id: str, text: str, binding_id: str, epoch: int) -> dict:
    now = int(time.time() * 1000)
    return dict(
        kind='candidate', chat_id=pin, document_id=document_id, tab_id=tab_id,
        lease=lease, response_id=response_id, anchor_id='anchor-' + response_id,
        text=text, complete=True, transition='streaming_to_complete',
        completed_at_ms=now - 900, detected_at_ms=now - 600,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        binding_id=binding_id, binding_epoch=epoch,
    )


class IsolatedRig:
    def __init__(self, root: Path, *, isolated: bool = True):
        self.root = Path(root)
        self.config = self.root / 'config.json'
        self.inbox = self.root / 'native.sqlite3'
        payload = dict(
            extension_id=EXTENSION, pin=PIN_A, binding_id='a' * 32,
            inbox=str(self.inbox),
        )
        if isolated:
            payload['gpt_channel_registry'] = 'isolated'
        self.config.write_text(json.dumps(payload), encoding='utf-8')
        self.registry = GptChannelRegistry(self.root / 'gpt-channels.json')
        self.channel_a = self.registry.register(PIN_A)
        self.channel_b = self.registry.register(PIN_B)
        self.holder = self._start_holder()

    def _start_holder(self) -> subprocess.Popen:
        ready = self.root / 'generation_ready'
        stop = self.root / 'generation_stop'
        if ready.exists():
            ready.unlink()
        if stop.exists():
            stop.unlink()
        script = self.root / 'generation_holder.py'
        script.write_text(
            'import sys, time\n'
            f'sys.path.insert(0, r"{REPO}")\n'
            'from pathlib import Path\n'
            'from cli_dispatcher.native_channel import ChannelLease, publish_bridge_generation\n'
            f'root = Path(r"{self.root}")\n'
            'lease = ChannelLease(root).acquire()\n'
            'token = publish_bridge_generation(root)\n'
            f'Path(r"{ready}").write_text(token, encoding="utf-8")\n'
            f'while not Path(r"{stop}").is_file():\n'
            '    time.sleep(0.02)\n'
            'lease.release()\n',
            encoding='utf-8',
        )
        proc = subprocess.Popen(
            [sys.executable, str(script)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        _wait_file(ready)
        return proc

    def stop_holder(self) -> None:
        (self.root / 'generation_stop').write_text('1', encoding='utf-8')
        if self.holder is not None:
            self.holder.wait(timeout=10)
            self.holder = None

    def close(self) -> None:
        try:
            self.stop_holder()
        except Exception:
            if self.holder is not None:
                _stop(self.holder)
                self.holder = None

    def connect(self):
        hello_a = _host(self.config, _hello(PIN_A, 'docA', 11))
        hello_b = _host(self.config, _hello(PIN_B, 'docB', 22))
        assert hello_a['ok'] is True and hello_b['ok'] is True
        return hello_a, hello_b

    def arm_channels(self, svc=None):
        """Arm isolated send/return on both channels. Single-channel tests do not call this."""
        from cli_dispatcher import gpt_channel_auth
        if svc is not None:
            for channel in (self.channel_a, self.channel_b):
                svc.arm_channel_automatic_send(channel['binding_id'])
                svc.arm_channel_gpt_return(channel['binding_id'])
            return
        gpt_channel_auth.load_from_registry(self.root)
        for channel in (self.channel_a, self.channel_b):
            gpt_channel_auth.arm_send(self.root, channel['binding_id'])
            gpt_channel_auth.arm_return(self.root, channel['binding_id'])


@pytest.fixture
def rig(tmp_path):
    env = IsolatedRig(tmp_path)
    try:
        yield env
    finally:
        env.close()


def _events(inbox: Path):
    with sqlite3.connect(inbox) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT id, pin, response_id, envelope, state FROM events ORDER BY id').fetchall()
        source = db.execute('SELECT pin, doc, lease FROM source WHERE id=1').fetchone() if db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='source'").fetchone() else None
    return rows, source


def _envelope(row) -> dict:
    return json.loads(row['envelope'])


def test_hello_then_commands_from_both_channels(rig):
    hello_a, hello_b = rig.connect()
    reply_a = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='respA', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    reply_b = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_b['lease'], response_id='respB', text=TASK_B,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert reply_a['ok'] is True and reply_b['ok'] is True
    rows, source = _events(rig.inbox)
    assert source is None
    assert {row['pin'] for row in rows} == {PIN_A, PIN_B}
    env_a = _envelope(next(row for row in rows if row['pin'] == PIN_A))
    env_b = _envelope(next(row for row in rows if row['pin'] == PIN_B))
    assert env_a['binding_id'] == rig.channel_a['binding_id']
    assert env_b['binding_id'] == rig.channel_b['binding_id']
    assert env_a['binding_epoch'] == rig.channel_a['binding_epoch']
    assert 'lease' not in env_a and 'lease' not in env_b
    assert env_a['lease_hash'] == hashlib.sha256(hello_a['lease'].encode()).hexdigest()


def test_concurrent_commands_from_two_processes(rig):
    hello_a, hello_b = rig.connect()
    payloads = [
        _candidate(PIN_A, 'docA', 11, hello_a['lease'], response_id='concA', text=TASK,
                   binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']),
        _candidate(PIN_B, 'docB', 22, hello_b['lease'], response_id='concB', text=TASK_B,
                   binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']),
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda payload: _host(rig.config, payload), payloads))
    assert all(reply['ok'] is True for reply in replies)
    rows, _ = _events(rig.inbox)
    assert {row['response_id'] for row in rows} == {'concA', 'concB'}


def test_same_text_and_response_id_in_different_chats(rig):
    hello_a, hello_b = rig.connect()
    reply_a = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='same-id', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    reply_b = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_b['lease'], response_id='same-id', text=TASK,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert reply_a['ok'] is True and reply_b['ok'] is True
    rows, _ = _events(rig.inbox)
    assert len(rows) == 2
    assert {row['pin'] for row in rows} == {PIN_A, PIN_B}


def test_repeat_response_id_is_rejected_including_archive(rig):
    hello_a, _ = rig.connect()
    first = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='dupA', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    assert first['ok'] is True
    again = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='dupA', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    assert again['ok'] is False and again['error'] == 'duplicate_response_id'
    store = NativeStore(rig.inbox, PIN_A)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("UPDATE events SET state='sent' WHERE response_id='dupA'")
        store.archive_events(db, int(time.time() * 1000))
    archived = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='dupA', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    assert archived['ok'] is False and archived['error'] == 'duplicate_response_id'


@pytest.mark.parametrize('mutate,error', [
    (lambda msg, rig, hello: msg.update(chat_id=PIN_B), 'pin_mismatch|binding_mismatch'),
    (lambda msg, rig, hello: msg.update(binding_id=rig.channel_b['binding_id']), 'binding_mismatch'),
    (lambda msg, rig, hello: msg.update(binding_epoch=99), 'epoch_stale'),
    (lambda msg, rig, hello: msg.update(document_id='docOther'), 'document_mismatch'),
    (lambda msg, rig, hello: msg.update(tab_id=99), 'tab_mismatch'),
    (lambda msg, rig, hello: msg.update(lease='f' * 64), 'lease_stale'),
])
def test_spoofed_origin_fields_are_rejected(rig, mutate, error):
    hello_a, _ = rig.connect()
    message = _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='spoof', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch'])
    mutate(message, rig, hello_a)
    reply = _host(rig.config, message)
    assert reply['ok'] is False
    assert reply['error'] in error.split('|')
    rows, _ = _events(rig.inbox)
    assert rows == []


def test_command_text_cannot_retarget_origin(rig):
    hello_a, _ = rig.connect()
    spoof_text = '@bridge\ntarget: Helpdesk\npin: ' + PIN_B + '\n@endbridge'
    reply = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='text-spoof', text=spoof_text,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    # Invalid grammar is refused; a valid command still keeps A's verified origin.
    if reply['ok'] is False:
        valid = _host(rig.config, _candidate(
            PIN_A, 'docA', 11, hello_a['lease'], response_id='text-ok', text=TASK,
            binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
        assert valid['ok'] is True
        rows, _ = _events(rig.inbox)
        env = _envelope(rows[0])
        assert rows[0]['pin'] == PIN_A
        assert env['binding_id'] == rig.channel_a['binding_id']
        assert env['chat_id'] == PIN_A
    else:
        rows, _ = _events(rig.inbox)
        assert rows[0]['pin'] == PIN_A
        assert _envelope(rows[0])['binding_id'] == rig.channel_a['binding_id']


def test_legacy_source_row_cannot_bypass_registry(rig):
    hello_a, hello_b = rig.connect()
    with sqlite3.connect(rig.inbox) as db:
        db.execute('CREATE TABLE IF NOT EXISTS source(id INTEGER PRIMARY KEY CHECK(id=1), pin TEXT, doc TEXT, lease TEXT)')
        db.execute('INSERT OR REPLACE INTO source VALUES(1,?,?,?)', (PIN_A, 'docA', hello_a['lease']))
        db.commit()
    stolen = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_a['lease'], response_id='bypass', text=TASK,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert stolen['ok'] is False
    honest = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_b['lease'], response_id='honest-b', text=TASK_B,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert honest['ok'] is True
    rows, source = _events(rig.inbox)
    assert source['lease'] == hello_a['lease']
    assert [row['pin'] for row in rows] == [PIN_B]


def test_expired_lease_and_old_generation_are_rejected(rig):
    hello_a, hello_b = rig.connect()
    path = rig.root / 'gpt-channels.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    for channel in data['channels']:
        if channel['pin'] == PIN_A:
            channel['document']['expires_at'] = time.time() - 1
    path.write_text(json.dumps(data), encoding='utf-8')
    expired = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='expired', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    assert expired['ok'] is False
    assert expired['error'] in ('lease_expired', 'owner_missing')
    rig.stop_holder()
    restarted = IsolatedRig(rig.root)
    try:
        stale = _host(rig.config, _candidate(
            PIN_B, 'docB', 22, hello_b['lease'], response_id='old-gen', text=TASK_B,
            binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
        assert stale['ok'] is False
        assert stale['error'] in ('generation_stale', 'generation_missing', 'owner_missing', 'lease_stale')
    finally:
        restarted.close()


def test_revoke_during_receive_does_not_accept_stale_permission(rig):
    hello_a, _ = rig.connect()
    pause = rig.root / 'isolated_receive_pause'
    paused = rig.root / 'isolated_receive_paused'
    go = rig.root / 'isolated_receive_continue'
    pause.write_text('1', encoding='utf-8')
    payload = _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='revoke-race', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch'])
    proc = subprocess.Popen(
        [sys.executable, '-I', str(HOST), str(rig.config),
         'chrome-extension://' + EXTENSION + '/'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        proc.stdin.write(frame(payload))
        proc.stdin.close()
        _wait_file(paused)
        GptChannelRegistry(rig.root / 'gpt-channels.json').disconnect(rig.channel_a['binding_id'])
        go.write_text('1', encoding='utf-8')
        out, _ = proc.communicate(timeout=15)
        reply = read_message(io.BytesIO(out))
        assert reply['ok'] is False
        assert reply['error'] in (
            'channel_disconnected', 'channel_missing', 'owner_missing',
            'lease_stale', 'generation_missing')
        rows, _ = _events(rig.inbox)
        assert rows == []
    finally:
        _stop(proc)


def test_uncertain_a_does_not_block_independent_b(rig):
    hello_a, hello_b = rig.connect()
    first = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='uncA', text=TASK,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    assert first['ok'] is True
    store = NativeStore(rig.inbox, PIN_A)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT result FROM events WHERE id=?', (first['event_id'],)).fetchone()
        meta = event_result(row['result'])
        meta.update(target='Helpdesk', gpt_binding=rig.channel_a['binding_id'],
                    binding_epoch=rig.channel_a['binding_epoch'], result='uncertain',
                    reason='execution_outcome_unconfirmed')
        db.execute("UPDATE events SET state='uncertain',result=? WHERE id=?",
                   (json.dumps(meta), first['event_id']))
    blocked = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='uncA2', text=TASK_B,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    assert blocked['ok'] is False and blocked['error'] == 'pending_or_uncertain'
    accepted = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_b['lease'], response_id='freeB', text=TASK_B,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert accepted['ok'] is True
    read_a = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='readA', text=READ,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    assert read_a['ok'] is True


def test_list_agents_keeps_channel_origin(rig):
    hello_a, hello_b = rig.connect()
    reply_a = _host(rig.config, _candidate(
        PIN_A, 'docA', 11, hello_a['lease'], response_id='listA', text=READ,
        binding_id=rig.channel_a['binding_id'], epoch=rig.channel_a['binding_epoch']))
    reply_b = _host(rig.config, _candidate(
        PIN_B, 'docB', 22, hello_b['lease'], response_id='listB', text=READ,
        binding_id=rig.channel_b['binding_id'], epoch=rig.channel_b['binding_epoch']))
    assert reply_a['ok'] is True and reply_b['ok'] is True
    rows, _ = _events(rig.inbox)
    by_pin = {row['pin']: _envelope(row) for row in rows}
    assert by_pin[PIN_A]['binding_id'] == rig.channel_a['binding_id']
    assert by_pin[PIN_B]['binding_id'] == rig.channel_b['binding_id']
    assert by_pin[PIN_A]['response_id'] == 'listA'
    assert by_pin[PIN_B]['response_id'] == 'listB'
    assert 'lease' not in by_pin[PIN_A] and 'lease' not in by_pin[PIN_B]


def test_default_single_channel_receive_still_uses_source(tmp_path):
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'native.sqlite3'
    config.write_text(json.dumps(dict(
        extension_id=EXTENSION, pin=PIN_A, binding_id='b1', inbox=str(inbox))),
        encoding='utf-8')
    hello = _host(config, dict(kind='hello', chat_id=PIN_A, document_id='doc'))
    assert hello['ok'] is True
    now = int(time.time() * 1000)
    reply = _host(config, dict(
        kind='candidate', chat_id=PIN_A, document_id='doc', lease=hello['lease'],
        response_id='legacy', anchor_id='anchor', text=READ, complete=True,
        transition='streaming_to_complete', completed_at_ms=now - 900,
        detected_at_ms=now - 600, sha256=hashlib.sha256(READ.encode()).hexdigest()))
    assert reply['ok'] is True
    with sqlite3.connect(inbox) as db:
        db.row_factory = sqlite3.Row
        source = db.execute('SELECT pin, doc, lease FROM source WHERE id=1').fetchone()
        event = db.execute('SELECT pin, envelope FROM events WHERE id=?', (reply['event_id'],)).fetchone()
    assert source['lease'] == hello['lease']
    assert event['pin'] == PIN_A
    assert 'lease' not in json.loads(event['envelope'])
    assert not (tmp_path / 'gpt-channels.json').exists()
