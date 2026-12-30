"""MULTICHAT.07.2-A — isolated Production start publishes Bridge generation."""
from __future__ import annotations

import io
import json
import struct
import subprocess
import sys
from pathlib import Path

from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
from cli_dispatcher.native_channel import (
    ChannelError,
    commit_recreation,
    read_live_bridge_generation,
)
from cli_dispatcher.storage_root import ensure_production_root
from experiments.chrome_handoff.native_host import read_message

PIN = '0000c001-0000-4000-8000-00000000c001'
PIN_B = '0000c002-0000-4000-8000-00000000c002'
EXTENSION = 'a' * 32
REPO = Path(__file__).resolve().parents[1]
HOST = REPO / 'experiments' / 'chrome_handoff' / 'native_host.py'


def _frame(data):
    raw = json.dumps(data).encode()
    return struct.pack('<I', len(raw)) + raw


def _host(config: Path, payload: dict) -> dict:
    result = subprocess.run(
        [sys.executable, '-I', str(HOST), str(config),
         'chrome-extension://' + EXTENSION + '/'],
        input=_frame(payload), capture_output=True, check=True, timeout=15,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return read_message(io.BytesIO(result.stdout))


def _prepare_root(tmp_path: Path, *, isolated: bool) -> Path:
    root = ensure_production_root(tmp_path / 'production')
    source = tmp_path / 'source-config.json'
    source.write_text(json.dumps(dict(
        pin=PIN, extension_id=EXTENSION, inbox=str(tmp_path / 'unused.sqlite3'))),
        encoding='utf-8')
    commit_recreation(source, root, binding_id='c' * 32)
    config_path = root / 'config.json'
    if isolated:
        config = json.loads(config_path.read_text(encoding='utf-8'))
        config['gpt_channel_registry'] = 'isolated'
        config_path.write_text(json.dumps(config), encoding='utf-8')
        registry = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root)
        registry.register(PIN)
        registry.register(PIN_B)
    return root


def _start(root: Path):
    from cli_dispatcher.desktop_production import make_production_service
    return make_production_service(root)


def test_isolated_production_start_publishes_generation_and_hello(tmp_path):
    root = _prepare_root(tmp_path, isolated=True)
    svc = _start(root)
    try:
        live = read_live_bridge_generation(root)
        assert live
        hello = _host(root / 'config.json', dict(
            kind='hello', chat_id=PIN, document_id='docA', tab_id=11))
        assert hello.get('ok') is True
        assert hello.get('lease')
        hello_b = _host(root / 'config.json', dict(
            kind='hello', chat_id=PIN_B, document_id='docB', tab_id=22))
        assert hello_b.get('ok') is True
    finally:
        svc.close()


def test_isolated_restart_invalidates_old_hello_lease(tmp_path):
    root = _prepare_root(tmp_path, isolated=True)
    first = _start(root)
    try:
        old_generation = read_live_bridge_generation(root)
        hello = _host(root / 'config.json', dict(
            kind='hello', chat_id=PIN, document_id='docA', tab_id=11))
        assert hello.get('ok') is True
        old_lease = hello['lease']
        binding_id = hello['binding_id']
        epoch = hello['binding_epoch']
    finally:
        first.close()

    second = _start(root)
    try:
        new_generation = read_live_bridge_generation(root)
        assert new_generation and new_generation != old_generation
        registry = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root)
        try:
            registry.verify_owner(
                binding_id, pin=PIN, document_id='docA', lease=old_lease, epoch=epoch)
            raise AssertionError('old lease remained valid after restart')
        except (ChannelRegistryError, ChannelError) as exc:
            assert str(exc) in {
                'generation_stale', 'generation_missing', 'owner_missing',
                'lease_stale', 'lease_missing', 'document_missing',
            }
        hello = _host(root / 'config.json', dict(
            kind='hello', chat_id=PIN, document_id='docA', tab_id=11))
        assert hello.get('ok') is True
        assert hello.get('lease') != old_lease
    finally:
        second.close()


def test_single_channel_production_start_does_not_publish_generation(tmp_path):
    root = _prepare_root(tmp_path, isolated=False)
    svc = _start(root)
    try:
        assert read_live_bridge_generation(root) is None
        assert not (root / 'native-channel.generation').is_file()
        hello = _host(root / 'config.json', dict(
            kind='hello', chat_id=PIN, document_id='first'))
        assert hello.get('ok') is True
        mode = _host(root / 'config.json', dict(kind='channel_registry'))
        assert mode == dict(ok=True, mode='single')
    finally:
        svc.close()
