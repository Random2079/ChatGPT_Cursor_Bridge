"""MULTICHAT.04.1-R4 — isolated hello confirms documents through the channel registry."""
from __future__ import annotations

import io
import json
import sqlite3
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
from experiments.chrome_handoff.native_host import read_message

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
PIN_UNKNOWN = 'cccccccc-cccc-cccc-cccc-cccccccccccc'
EXTENSION = 'a' * 32
REPO = Path(__file__).resolve().parents[1]
HOST = REPO / 'experiments' / 'chrome_handoff' / 'native_host.py'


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


class IsolatedRig:
    def __init__(self, root: Path, *, generation: bool = True, isolated: bool = True):
        self.root = Path(root)
        self.config = self.root / 'config.json'
        self.inbox = self.root / 'native.sqlite3'
        payload = dict(
            extension_id=EXTENSION,
            pin=PIN_A,
            binding_id='a' * 32,
            inbox=str(self.inbox),
        )
        if isolated:
            payload['gpt_channel_registry'] = 'isolated'
        self.config.write_text(json.dumps(payload), encoding='utf-8')
        self.registry = GptChannelRegistry(self.root / 'gpt-channels.json')
        self.channel_a = self.registry.register(PIN_A)
        self.channel_b = self.registry.register(PIN_B)
        self.holder = None
        if generation:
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

    def verify(self, channel: dict, *, pin: str, document_id: str, lease: str) -> dict:
        return GptChannelRegistry(self.root / 'gpt-channels.json').verify_owner(
            channel['binding_id'], pin=pin, document_id=document_id,
            lease=lease, epoch=channel['binding_epoch'])


@pytest.fixture
def rig(tmp_path):
    env = IsolatedRig(tmp_path)
    try:
        yield env
    finally:
        env.close()


def test_hello_a_survives_short_lived_native_host(rig):
    reply = _host(rig.config, _hello(PIN_A, 'docA', 11))
    assert reply['ok'] is True
    assert reply['lease']
    assert reply['binding_id'] == rig.channel_a['binding_id']
    assert reply['binding_epoch'] == rig.channel_a['binding_epoch']
    kept = rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=reply['lease'])
    assert kept['state'] == 'connected'
    assert kept['binding_id'] == rig.channel_a['binding_id']


def test_hello_b_does_not_disconnect_a(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    assert hello_a['ok'] is True and hello_b['ok'] is True
    rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
    rig.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])
    assert GptChannelRegistry(rig.root / 'gpt-channels.json').get(
        rig.channel_a['binding_id'])['state'] == 'connected'
    assert GptChannelRegistry(rig.root / 'gpt-channels.json').get(
        rig.channel_b['binding_id'])['state'] == 'connected'


def test_repeat_hello_a_does_not_affect_b(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    again = _host(rig.config, _hello(
        PIN_A, 'docA', 11, binding_id=rig.channel_a['binding_id'],
        binding_epoch=rig.channel_a['binding_epoch']))
    assert again['ok'] is True
    assert again['binding_id'] == rig.channel_a['binding_id']
    assert again['lease'] != hello_a['lease']
    with pytest.raises(ChannelRegistryError, match='lease_stale'):
        rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
    rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=again['lease'])
    rig.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])


def test_unknown_channel_and_wrong_epoch_are_rejected(rig):
    unknown = _host(rig.config, _hello(PIN_UNKNOWN, 'docX', 3))
    assert unknown['ok'] is False
    assert unknown['error'] in ('channel_missing', 'pin_mismatch')
    listed = GptChannelRegistry(rig.root / 'gpt-channels.json').list_channels()
    assert {row['pin'] for row in listed} == {PIN_A, PIN_B}
    stale = _host(rig.config, _hello(
        PIN_A, 'docA', 11, binding_id=rig.channel_a['binding_id'], binding_epoch=99))
    assert stale['ok'] is False
    assert stale['error'] == 'epoch_stale'
    missing = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_a['binding_id'])
    assert missing['state'] == 'waiting_document'


def test_duplicate_tab_does_not_steal_owner(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    busy = _host(rig.config, _hello(PIN_A, 'docOther', 12))
    assert busy['ok'] is False
    assert busy['error'] == 'document_owner_busy'
    rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])


def test_old_document_after_reload_is_not_authorized(rig):
    hello_old = _host(rig.config, _hello(PIN_A, 'docOld', 11))
    registry = GptChannelRegistry(rig.root / 'gpt-channels.json')
    reloaded = registry.reload_document(
        rig.channel_a['binding_id'], pin=PIN_A, tab_id=11,
        old_document_id='docOld', new_document_id='docNew')
    with pytest.raises(ChannelRegistryError, match='lease_stale|document_mismatch|owner_missing|owner_stale'):
        registry.verify_owner(
            rig.channel_a['binding_id'], pin=PIN_A, document_id='docOld',
            lease=hello_old['lease'], epoch=rig.channel_a['binding_epoch'])
    hello_new = _host(rig.config, _hello(PIN_A, 'docNew', 11))
    assert hello_new['ok'] is True
    assert hello_new['binding_id'] == rig.channel_a['binding_id']
    assert hello_new['binding_epoch'] == rig.channel_a['binding_epoch']
    rig.verify(rig.channel_a, pin=PIN_A, document_id='docNew', lease=hello_new['lease'])
    assert reloaded['binding_id'] == rig.channel_a['binding_id']


def test_disconnect_a_does_not_break_b(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    GptChannelRegistry(rig.root / 'gpt-channels.json').disconnect(rig.channel_a['binding_id'])
    with pytest.raises(ChannelRegistryError, match='channel_disconnected|owner_missing'):
        rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
    rig.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])


def test_generation_restart_invalidates_both_channels(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    rig.stop_holder()
    restarted = IsolatedRig(rig.root, generation=True, isolated=True)
    try:
        with pytest.raises(ChannelRegistryError, match='generation_stale|generation_missing|owner_missing|lease_stale'):
            restarted.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
        with pytest.raises(ChannelRegistryError, match='generation_stale|generation_missing|owner_missing|lease_stale'):
            restarted.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])
        again_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
        again_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
        assert again_a['ok'] is True and again_b['ok'] is True
        assert again_a['binding_id'] == rig.channel_a['binding_id']
        assert again_b['binding_id'] == rig.channel_b['binding_id']
        restarted.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=again_a['lease'])
        restarted.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=again_b['lease'])
    finally:
        restarted.close()


def test_hello_without_generation_is_rejected(tmp_path):
    env = IsolatedRig(tmp_path, generation=False)
    try:
        reply = _host(env.config, _hello(PIN_A, 'docA', 11))
        assert reply['ok'] is False
        assert reply['error'] in ('generation_missing', 'generation_guard_busy')
        kept = GptChannelRegistry(tmp_path / 'gpt-channels.json').get(env.channel_a['binding_id'])
        assert kept['state'] == 'waiting_document'
        assert kept['binding_id'] == env.channel_a['binding_id']
    finally:
        env.close()


def test_source_row_does_not_authorize_isolated_owner(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    with sqlite3.connect(rig.inbox) as db:
        db.execute('CREATE TABLE IF NOT EXISTS source(id INTEGER PRIMARY KEY CHECK(id=1), pin TEXT, doc TEXT, lease TEXT)')
        db.execute('INSERT OR REPLACE INTO source VALUES(1,?,?,?)',
                   (PIN_A, 'docA', 'f' * 64))
        db.commit()
        source = db.execute('SELECT lease FROM source WHERE id=1').fetchone()
    assert source[0] == 'f' * 64
    with pytest.raises(ChannelRegistryError, match='lease_stale'):
        rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease='f' * 64)
    rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])


def test_default_single_channel_hello_still_uses_source(tmp_path):
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'native.sqlite3'
    config.write_text(json.dumps(dict(
        extension_id=EXTENSION, pin=PIN_A, binding_id='b1', inbox=str(inbox))),
        encoding='utf-8')
    reply = _host(config, dict(kind='hello', chat_id=PIN_A, document_id='doc'))
    assert reply['ok'] is True
    assert reply['lease']
    with sqlite3.connect(inbox) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT pin, doc, lease FROM source WHERE id=1').fetchone()
    assert row['pin'] == PIN_A
    assert row['doc'] == 'doc'
    assert row['lease'] == reply['lease']
    foreign = _host(config, dict(kind='hello', chat_id=PIN_B, document_id='docB'))
    assert foreign['ok'] is False
    assert foreign['error'] == 'pin_mismatch'
    assert not (tmp_path / 'gpt-channels.json').exists()


def test_hello_refuses_when_generation_guard_stays_busy(tmp_path):
    env = IsolatedRig(tmp_path, generation=False)
    ready = tmp_path / 'guard_held'
    go = tmp_path / 'guard_release'
    holder = tmp_path / 'hold_guard.py'
    holder.write_text(
        'import sys, time\n'
        f'sys.path.insert(0, r"{REPO}")\n'
        'from pathlib import Path\n'
        'from cli_dispatcher.native_channel import _GenerationGuard\n'
        f'root = Path(r"{tmp_path}")\n'
        'guard = _GenerationGuard(root).acquire()\n'
        f'Path(r"{ready}").write_text("1", encoding="utf-8")\n'
        f'while not Path(r"{go}").is_file():\n'
        '    time.sleep(0.02)\n'
        'guard.release()\n',
        encoding='utf-8',
    )
    proc = subprocess.Popen(
        [sys.executable, str(holder)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        _wait_file(ready)
        started = time.monotonic()
        reply = _host(env.config, _hello(PIN_A, 'docA', 11), timeout=16)
        elapsed = time.monotonic() - started
        assert elapsed < 15
        assert reply['ok'] is False
        assert reply['error'] in ('generation_guard_busy', 'generation_missing')
    finally:
        go.write_text('1', encoding='utf-8')
        _stop(proc)
        kept = GptChannelRegistry(tmp_path / 'gpt-channels.json').get(env.channel_a['binding_id'])
        assert kept['state'] == 'waiting_document'
        env.close()
