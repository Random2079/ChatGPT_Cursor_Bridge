"""MULTICHAT.04.1-R3 — generation switch must be atomic with lock ownership."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
from cli_dispatcher.native_channel import (
    CHANNEL_GENERATION_NAME,
    ChannelError,
    ChannelLease,
    channel_owner,
    read_live_bridge_generation,
)
from tests.gpt_channel_fixtures import GenerationHolder

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
REPO = Path(__file__).resolve().parents[1]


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


def test_reader_cannot_observe_generation_inside_acquire_before_invalidate(tmp_path):
    holder = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=1, document_id='docA')
    old_generation = holder.generation
    holder.lease.release()
    assert (tmp_path / CHANNEL_GENERATION_NAME).is_file()

    ready = tmp_path / 'b_locked_before_invalidate'
    go = tmp_path / 'b_continue'
    started = tmp_path / 'reader_started'
    result = tmp_path / 'reader.json'
    b_script = tmp_path / 'bridge_b.py'
    b_script.write_text(
        'import os, sys, time\n'
        f'sys.path.insert(0, r"{REPO}")\n'
        'from pathlib import Path\n'
        'from cli_dispatcher import native_channel\n'
        f'root = Path(r"{tmp_path}")\n'
        'real = native_channel.invalidate_bridge_generation\n'
        'def paused(path):\n'
        f'    Path(r"{ready}").write_text(str(os.getpid()), encoding="utf-8")\n'
        f'    while not Path(r"{go}").is_file():\n'
        '        time.sleep(0.02)\n'
        '    return real(path)\n'
        'native_channel.invalidate_bridge_generation = paused\n'
        'lease = native_channel.ChannelLease(root).acquire()\n'
        'time.sleep(30)\n',
        encoding='utf-8',
    )
    reader = tmp_path / 'reader.py'
    reader.write_text(
        'import json, sys\n'
        f'sys.path.insert(0, r"{REPO}")\n'
        'from pathlib import Path\n'
        'from cli_dispatcher.native_channel import read_live_bridge_generation, channel_owner\n'
        'from cli_dispatcher.gpt_channels import GptChannelRegistry, ChannelRegistryError\n'
        f'root = Path(r"{tmp_path}")\n'
        f'Path(r"{started}").write_text("1", encoding="utf-8")\n'
        'live = read_live_bridge_generation(root)\n'
        'out = dict(live=live, leased=channel_owner(root)["leased"])\n'
        'registry = GptChannelRegistry(root / "gpt-channels.json")\n'
        'try:\n'
        f'    registry.verify_owner("{channel["binding_id"]}", pin="{PIN_A}", '
        f'document_id="docA", lease="{owned["document"]["lease"]}", epoch={channel["binding_epoch"]})\n'
        '    out["verify"] = "authorized"\n'
        'except ChannelRegistryError as exc:\n'
        '    out["verify"] = str(exc)\n'
        'try:\n'
        f'    registry.renew_owner("{channel["binding_id"]}", pin="{PIN_A}", '
        f'document_id="docA", lease="{owned["document"]["lease"]}", epoch={channel["binding_epoch"]})\n'
        '    out["renew"] = "authorized"\n'
        'except ChannelRegistryError as exc:\n'
        '    out["renew"] = str(exc)\n'
        f'Path(r"{result}").write_text(json.dumps(out), encoding="utf-8")\n',
        encoding='utf-8',
    )
    proc_b = subprocess.Popen([sys.executable, str(b_script)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    proc_r = None
    try:
        _wait_file(ready)
        assert channel_owner(tmp_path)['leased'] is True
        assert json.loads((tmp_path / CHANNEL_GENERATION_NAME).read_text(encoding='utf-8'))[
            'generation'] == old_generation
        proc_r = subprocess.Popen([sys.executable, str(reader)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        _wait_file(started)
        # B is paused inside acquire and holds the generation guard.
        # A completed authorization here would mean the reader observed leftover A.
        if result.is_file():
            observed = json.loads(result.read_text(encoding='utf-8'))
            assert observed['live'] != old_generation
            assert observed['live'] is None
            assert observed['verify'] != 'authorized'
            assert observed['renew'] != 'authorized'
        go.write_text('1', encoding='utf-8')
        proc_r.wait(timeout=10)
        assert proc_r.returncode == 0, proc_r.stderr.read() if proc_r.stderr else ''
        observed = json.loads(result.read_text(encoding='utf-8'))
        assert observed['live'] != old_generation
        assert observed['verify'] != 'authorized'
        assert observed['renew'] != 'authorized'
        kept = GptChannelRegistry(tmp_path / 'gpt-channels.json').get(channel['binding_id'])
        assert kept['binding_id'] == channel['binding_id']
        assert kept['binding_epoch'] == channel['binding_epoch']
    finally:
        if proc_r is not None:
            _stop(proc_r)
        _stop(proc_b)


def test_generation_unlink_failure_does_not_authorize_old_lease(tmp_path, monkeypatch):
    holder = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=2, document_id='docA')
    holder.lease.release()

    def boom(_root):
        raise OSError('simulated_generation_unlink_failure')

    monkeypatch.setattr('cli_dispatcher.native_channel.invalidate_bridge_generation', boom)
    with pytest.raises(ChannelError, match='generation_invalidate_failed'):
        ChannelLease(tmp_path).acquire()
    assert channel_owner(tmp_path)['leased'] is False
    assert read_live_bridge_generation(tmp_path) is None
    with pytest.raises(ChannelRegistryError, match='generation_missing|owner_missing|generation_stale'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=owned['document']['lease'], epoch=channel['binding_epoch'])
    kept = registry.get(channel['binding_id'])
    assert kept['binding_id'] == channel['binding_id']
    assert kept['binding_epoch'] == channel['binding_epoch']


def test_publish_after_atomic_restart_allows_confirm_and_renew(tmp_path):
    holder = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=3, document_id='docA')
    old_lease = owned['document']['lease']
    holder.lease.release()
    restarted = GenerationHolder(tmp_path)
    try:
        with pytest.raises(ChannelRegistryError, match='generation_stale|generation_missing|owner_missing|lease_stale'):
            registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                                  lease=old_lease, epoch=channel['binding_epoch'])
        fresh = registry.confirm_document(
            channel['binding_id'], pin=PIN_A, tab_id=3, document_id='docA')
        renewed = registry.renew_owner(
            channel['binding_id'], pin=PIN_A, document_id='docA',
            lease=fresh['document']['lease'], epoch=channel['binding_epoch'])
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=renewed['document']['lease'], epoch=channel['binding_epoch'])
        kept = registry.get(channel['binding_id'])
        assert kept['state'] == 'connected'
        assert kept['binding_id'] == channel['binding_id']
    finally:
        restarted.close()
