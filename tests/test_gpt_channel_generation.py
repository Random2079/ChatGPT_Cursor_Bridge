"""MULTICHAT.04.1-R1 — lease TTL plus live Bridge generation."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from cli_dispatcher import gpt_channels
from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
from cli_dispatcher.native_channel import (
    CHANNEL_LEASE_NAME,
    channel_owner,
    read_live_bridge_generation,
)
from tests.gpt_channel_fixtures import GenerationHolder

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'


@pytest.fixture
def clock():
    now = {'t': 1_000_000.0}
    gpt_channels.set_clock(lambda: now['t'])
    yield now
    gpt_channels.set_clock(None)


@pytest.fixture
def owned(tmp_path, clock):
    holder = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    try:
        yield tmp_path, holder, registry
    finally:
        holder.close()


def test_short_lived_confirm_survives_in_another_process(tmp_path):
    holder = GenerationHolder(tmp_path)
    path = tmp_path / 'gpt-channels.json'
    registry = GptChannelRegistry(path)
    channel = registry.register(PIN_A)
    marker = tmp_path / 'grant.json'
    script = (
        'from pathlib import Path\n'
        'import json, sys\n'
        f'sys.path.insert(0, r"{Path(__file__).resolve().parents[1]}")\n'
        'from cli_dispatcher.gpt_channels import GptChannelRegistry\n'
        f'registry = GptChannelRegistry(Path(r"{path}"))\n'
        f'owned = registry.confirm_document("{channel["binding_id"]}", pin="{PIN_A}", '
        'tab_id=1, document_id="docA")\n'
        f'Path(r"{marker}").write_text(json.dumps(dict(lease=owned["document"]["lease"], '
        f'epoch=owned["binding_epoch"], binding_id="{channel["binding_id"]}")), encoding="utf-8")\n'
    )
    try:
        completed = subprocess.run([sys.executable, '-c', script], check=False,
                                   capture_output=True, text=True)
        assert completed.returncode == 0, completed.stderr
        grant = json.loads(marker.read_text(encoding='utf-8'))
        verify = (
            'from pathlib import Path\n'
            'import sys\n'
            f'sys.path.insert(0, r"{Path(__file__).resolve().parents[1]}")\n'
            'from cli_dispatcher.gpt_channels import GptChannelRegistry\n'
            f'registry = GptChannelRegistry(Path(r"{path}"))\n'
            f'registry.verify_owner("{grant["binding_id"]}", pin="{PIN_A}", '
            f'document_id="docA", lease="{grant["lease"]}", epoch={grant["epoch"]})\n'
            'print("ok")\n'
        )
        checked = subprocess.run([sys.executable, '-c', verify], check=False,
                                 capture_output=True, text=True)
        assert checked.returncode == 0, checked.stderr
        assert checked.stdout.strip() == 'ok'
        kept = registry.get(channel['binding_id'])
        assert kept['binding_id'] == channel['binding_id']
        assert kept['state'] == 'connected'
        assert channel_owner(tmp_path)['leased'] is True
        assert read_live_bridge_generation(tmp_path) == holder.generation
    finally:
        holder.close()


def test_generation_restart_rejects_old_lease(tmp_path):
    path = tmp_path / 'gpt-channels.json'
    first = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(path)
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=2, document_id='docA')
    old_generation = first.generation
    first.close()
    second = GenerationHolder(tmp_path)
    try:
        assert second.generation != old_generation
        with pytest.raises(ChannelRegistryError, match='generation_stale|generation_missing|owner_missing|lease_stale'):
            registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                                  lease=owned['document']['lease'], epoch=channel['binding_epoch'])
        restored = registry.get(channel['binding_id'])
        assert restored['binding_id'] == channel['binding_id']
        assert restored['pin'] == PIN_A
        assert restored['binding_epoch'] == channel['binding_epoch']
        assert restored['state'] == 'waiting_document'
        assert restored['document'] is None
    finally:
        second.close()


def test_leftover_generation_file_is_not_a_live_generation(tmp_path):
    holder = GenerationHolder(tmp_path)
    token = holder.generation
    path = tmp_path / 'gpt-channels.json'
    registry = GptChannelRegistry(path)
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=3, document_id='docA')
    holder.lease.release()
    (tmp_path / 'native-channel.generation').write_text(
        json.dumps(dict(generation=token)), encoding='utf-8')
    (tmp_path / CHANNEL_LEASE_NAME).write_bytes(b'0')
    assert channel_owner(tmp_path)['leased'] is False
    assert read_live_bridge_generation(tmp_path) is None
    with pytest.raises(ChannelRegistryError, match='generation_missing|owner_missing'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=owned['document']['lease'], epoch=channel['binding_epoch'])
    kept = registry.get(channel['binding_id'])
    assert kept['binding_id'] == channel['binding_id']
    assert kept['pin'] == PIN_A
    assert kept['binding_epoch'] == channel['binding_epoch']
    assert kept['state'] == 'waiting_document'
    with pytest.raises(ChannelRegistryError, match='generation_missing'):
        registry.confirm_document(
            channel['binding_id'], pin=PIN_A, tab_id=3, document_id='docA')


def test_ttl_expiry_and_renew_require_confirmed_owner(owned, clock):
    _root, _holder, registry = owned
    channel = registry.register(PIN_A)
    grant = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=4, document_id='docA', ttl_s=10)
    clock['t'] += 4
    renewed = registry.renew_owner(
        channel['binding_id'], pin=PIN_A, document_id='docA',
        lease=grant['document']['lease'], epoch=channel['binding_epoch'], ttl_s=10)
    clock['t'] += 8
    registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                          lease=renewed['document']['lease'], epoch=channel['binding_epoch'])
    clock['t'] += 3
    with pytest.raises(ChannelRegistryError, match='lease_expired|owner_missing'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=renewed['document']['lease'], epoch=channel['binding_epoch'])
    kept = registry.get(channel['binding_id'])
    assert kept['binding_id'] == channel['binding_id']
    assert kept['binding_epoch'] == channel['binding_epoch']
    assert kept['state'] == 'waiting_document'
    with pytest.raises(ChannelRegistryError, match='lease_expired|owner_missing|lease_stale'):
        registry.renew_owner(
            channel['binding_id'], pin=PIN_A, document_id='docA',
            lease=renewed['document']['lease'], epoch=channel['binding_epoch'], ttl_s=10)


def test_renew_refuses_foreign_revoked_or_stale_permission(owned):
    _root, _holder, registry = owned
    first = registry.register(PIN_A)
    second = registry.register(PIN_B)
    grant = registry.confirm_document(
        first['binding_id'], pin=PIN_A, tab_id=5, document_id='docA')
    other = registry.confirm_document(
        second['binding_id'], pin=PIN_B, tab_id=6, document_id='docB')
    with pytest.raises(ChannelRegistryError, match='lease_stale|pin_mismatch|document_mismatch'):
        registry.renew_owner(first['binding_id'], pin=PIN_A, document_id='docA',
                             lease=other['document']['lease'], epoch=first['binding_epoch'])
    registry.revoke_owner(first['binding_id'])
    with pytest.raises(ChannelRegistryError, match='owner_missing|lease_stale'):
        registry.renew_owner(first['binding_id'], pin=PIN_A, document_id='docA',
                             lease=grant['document']['lease'], epoch=first['binding_epoch'])
    fresh = registry.confirm_document(
        first['binding_id'], pin=PIN_A, tab_id=5, document_id='docA')
    registry.verify_owner(second['binding_id'], pin=PIN_B, document_id='docB',
                          lease=other['document']['lease'], epoch=second['binding_epoch'])
    with pytest.raises(ChannelRegistryError, match='lease_stale'):
        registry.renew_owner(first['binding_id'], pin=PIN_A, document_id='docA',
                             lease=grant['document']['lease'], epoch=first['binding_epoch'])
    registry.verify_owner(first['binding_id'], pin=PIN_A, document_id='docA',
                          lease=fresh['document']['lease'], epoch=first['binding_epoch'])


def test_channels_a_and_b_stay_independent_after_generation_rules(owned):
    _root, _holder, registry = owned
    first = registry.register(PIN_A)
    second = registry.register(PIN_B)
    owned_a = registry.confirm_document(
        first['binding_id'], pin=PIN_A, tab_id=7, document_id='docA')
    owned_b = registry.confirm_document(
        second['binding_id'], pin=PIN_B, tab_id=8, document_id='docB')
    registry.revoke_owner(first['binding_id'])
    registry.verify_owner(second['binding_id'], pin=PIN_B, document_id='docB',
                          lease=owned_b['document']['lease'], epoch=second['binding_epoch'])
    assert registry.get(first['binding_id'])['binding_id'] == first['binding_id']
    assert owned_a['document']['lease'] != owned_b['document']['lease']
