"""MULTICHAT.04.1-R2 — generation must not revive across crash restart."""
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
    ChannelLease,
    channel_owner,
    publish_bridge_generation,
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


def _start_paused_acquirer(root: Path, *, publish: bool) -> subprocess.Popen:
    ready = root / 'b_acquired'
    go = root / 'b_continue'
    script = root / 'bridge_b.py'
    script.write_text(
        'import os, sys, time\n'
        f'sys.path.insert(0, r"{REPO}")\n'
        'from pathlib import Path\n'
        'from cli_dispatcher.native_channel import ChannelLease, publish_bridge_generation\n'
        f'root = Path(r"{root}")\n'
        'lease = ChannelLease(root).acquire()\n'
        f'Path(r"{ready}").write_text(str(os.getpid()), encoding="utf-8")\n'
        f'while not Path(r"{go}").is_file():\n'
        '    time.sleep(0.02)\n'
        + ('token = publish_bridge_generation(root)\n'
           'print(token, flush=True)\n' if publish else
           'print("unpublished", flush=True)\n')
        + 'time.sleep(30)\n',
        encoding='utf-8',
    )
    proc = subprocess.Popen([sys.executable, str(script)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    _wait_file(ready)
    return proc


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()
        proc.wait(timeout=10)


def test_paused_restart_does_not_revive_old_generation_or_lease(tmp_path):
    holder = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=1, document_id='docA')
    old_generation = holder.generation
    holder.lease.release()
    assert (tmp_path / CHANNEL_GENERATION_NAME).is_file()
    proc = _start_paused_acquirer(tmp_path, publish=False)
    marker = tmp_path / 'gap.json'
    reader = (
        'from pathlib import Path\n'
        'import json, sys\n'
        f'sys.path.insert(0, r"{REPO}")\n'
        'from cli_dispatcher.native_channel import read_live_bridge_generation, channel_owner\n'
        'from cli_dispatcher.gpt_channels import GptChannelRegistry, ChannelRegistryError\n'
        f'root = Path(r"{tmp_path}")\n'
        'live = read_live_bridge_generation(root)\n'
        'result = dict(live=live, leased=channel_owner(root)["leased"])\n'
        'registry = GptChannelRegistry(root / "gpt-channels.json")\n'
        'try:\n'
        f'    registry.verify_owner("{channel["binding_id"]}", pin="{PIN_A}", '
        f'document_id="docA", lease="{owned["document"]["lease"]}", epoch={channel["binding_epoch"]})\n'
        '    result["verify"] = "authorized"\n'
        'except ChannelRegistryError as exc:\n'
        '    result["verify"] = str(exc)\n'
        'try:\n'
        f'    registry.renew_owner("{channel["binding_id"]}", pin="{PIN_A}", '
        f'document_id="docA", lease="{owned["document"]["lease"]}", epoch={channel["binding_epoch"]})\n'
        '    result["renew"] = "authorized"\n'
        'except ChannelRegistryError as exc:\n'
        '    result["renew"] = str(exc)\n'
        f'Path(r"{marker}").write_text(json.dumps(result), encoding="utf-8")\n'
    )
    try:
        assert channel_owner(tmp_path)['leased'] is True
        checked = subprocess.run([sys.executable, '-c', reader], check=False,
                                 capture_output=True, text=True)
        assert checked.returncode == 0, checked.stderr
        gap = json.loads(marker.read_text(encoding='utf-8'))
        assert gap['leased'] is True
        assert gap['live'] != old_generation
        assert gap['live'] is None
        assert gap['verify'] != 'authorized'
        assert gap['renew'] != 'authorized'
        kept = GptChannelRegistry(tmp_path / 'gpt-channels.json').get(channel['binding_id'])
        assert kept['binding_id'] == channel['binding_id']
        assert kept['pin'] == PIN_A
        assert kept['binding_epoch'] == channel['binding_epoch']
    finally:
        _stop(proc)


def test_failed_publish_after_restart_does_not_authorize_old_lease(tmp_path, monkeypatch):
    holder = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=2, document_id='docA')
    old_generation = holder.generation
    holder.lease.release()
    lease = ChannelLease(tmp_path).acquire()
    try:
        def boom(*_args, **_kwargs):
            raise OSError('simulated_publish_failure')

        monkeypatch.setattr('cli_dispatcher.native_channel.write_state', boom, raising=False)
        monkeypatch.setattr('cli_dispatcher.atomic_state.write_state', boom)
        with pytest.raises(OSError, match='simulated_publish_failure'):
            publish_bridge_generation(tmp_path)
        assert channel_owner(tmp_path)['leased'] is True
        live = read_live_bridge_generation(tmp_path)
        assert live != old_generation
        assert live is None
        with pytest.raises(ChannelRegistryError, match='generation_missing|owner_missing|generation_stale'):
            registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                                  lease=owned['document']['lease'], epoch=channel['binding_epoch'])
        with pytest.raises(ChannelRegistryError, match='generation_missing|owner_missing|generation_stale'):
            registry.renew_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                                 lease=owned['document']['lease'], epoch=channel['binding_epoch'])
        kept = registry.get(channel['binding_id'])
        assert kept['binding_id'] == channel['binding_id']
        assert kept['binding_epoch'] == channel['binding_epoch']
    finally:
        lease.release()


def test_owner_switch_between_token_read_and_lock_check_refuses(tmp_path):
    holder = GenerationHolder(tmp_path)
    old_generation = holder.generation
    seen = tmp_path / 'token_seen'
    go = tmp_path / 'continue_lock'
    out = tmp_path / 'toctou.json'
    b_started = tmp_path / 'b_started'
    b_ready = tmp_path / 'b_acquired'
    script = tmp_path / 'toctou_reader.py'
    script.write_text(
        'import json, sys, time\n'
        f'sys.path.insert(0, r"{REPO}")\n'
        'from pathlib import Path\n'
        'from cli_dispatcher import native_channel\n'
        f'root = Path(r"{tmp_path}")\n'
        'real_read = Path.read_text\n'
        'def hooked(self, *args, **kwargs):\n'
        '    text = real_read(self, *args, **kwargs)\n'
        '    if self.name == native_channel.CHANNEL_GENERATION_NAME:\n'
        f'        Path(r"{seen}").write_text(text, encoding="utf-8")\n'
        f'        while not Path(r"{go}").is_file():\n'
        '            time.sleep(0.02)\n'
        '    return text\n'
        'Path.read_text = hooked\n'
        'live = native_channel.read_live_bridge_generation(root)\n'
        f'Path(r"{out}").write_text(json.dumps(dict(live=live)), encoding="utf-8")\n',
        encoding='utf-8',
    )
    b_script = tmp_path / 'bridge_b.py'
    b_script.write_text(
        'import os, sys, time\n'
        f'sys.path.insert(0, r"{REPO}")\n'
        'from pathlib import Path\n'
        'from cli_dispatcher.native_channel import ChannelLease\n'
        f'root = Path(r"{tmp_path}")\n'
        f'Path(r"{b_started}").write_text(str(os.getpid()), encoding="utf-8")\n'
        'lease = ChannelLease(root).acquire()\n'
        f'Path(r"{b_ready}").write_text(str(os.getpid()), encoding="utf-8")\n'
        'time.sleep(30)\n',
        encoding='utf-8',
    )
    proc = subprocess.Popen([sys.executable, str(script)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    proc_b = None
    try:
        _wait_file(seen)
        holder.lease.release()
        proc_b = subprocess.Popen([sys.executable, str(b_script)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        _wait_file(b_started)
        assert not b_ready.is_file()
        go.write_text('1', encoding='utf-8')
        proc.wait(timeout=10)
        assert proc.returncode == 0, proc.stderr.read() if proc.stderr else ''
        result = json.loads(out.read_text(encoding='utf-8'))
        # Reader held the guard, so B could not take ownership mid-read.
        # A had already released the catalog lock, so the token is not live.
        assert result['live'] != old_generation
        assert result['live'] is None
        _wait_file(b_ready)
    finally:
        _stop(proc)
        if proc_b is not None:
            _stop(proc_b)
        holder.lease.release()


def test_successful_publish_after_restart_allows_confirm_and_renew(tmp_path):
    holder = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=3, document_id='docA')
    old_lease = owned['document']['lease']
    holder.lease.release()
    restarted = GenerationHolder(tmp_path)
    try:
        assert restarted.generation != owned['document'].get('bridge_generation')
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
        assert kept['binding_id'] == channel['binding_id']
        assert kept['state'] == 'connected'
    finally:
        restarted.close()
