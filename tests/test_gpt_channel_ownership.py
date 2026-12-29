"""MULTICHAT.03.3 — isolated document ownership for GPT channels."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
from tests.gpt_channel_fixtures import GenerationHolder

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'


@pytest.fixture
def registry(tmp_path):
    holder = GenerationHolder(tmp_path)
    try:
        yield GptChannelRegistry(tmp_path / 'gpt-channels.json')
    finally:
        holder.close()


def test_channels_a_and_b_own_documents_at_once(registry):
    first = registry.register(PIN_A)
    second = registry.register(PIN_B)
    owned_a = registry.confirm_document(
        first['binding_id'], pin=PIN_A, tab_id=11, document_id='docA')
    owned_b = registry.confirm_document(
        second['binding_id'], pin=PIN_B, tab_id=22, document_id='docB')
    assert owned_a['document']['lease'] != owned_b['document']['lease']
    registry.verify_owner(first['binding_id'], pin=PIN_A, document_id='docA',
                          lease=owned_a['document']['lease'], epoch=first['binding_epoch'])
    registry.verify_owner(second['binding_id'], pin=PIN_B, document_id='docB',
                          lease=owned_b['document']['lease'], epoch=second['binding_epoch'])
    assert registry.get(first['binding_id'])['state'] == 'connected'
    assert registry.get(second['binding_id'])['state'] == 'connected'


def test_second_document_of_same_channel_cannot_steal_owner(registry):
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=1, document_id='docA')
    with pytest.raises(ChannelRegistryError, match='document_owner_busy'):
        registry.confirm_document(
            channel['binding_id'], pin=PIN_A, tab_id=2, document_id='docB')
    registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                          lease=owned['document']['lease'], epoch=channel['binding_epoch'])


def test_reload_rejects_old_document_without_bumping_binding_epoch(registry):
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=3, document_id='docOld')
    reloaded = registry.reload_document(
        channel['binding_id'], pin=PIN_A, tab_id=3,
        old_document_id='docOld', new_document_id='docNew')
    assert reloaded['binding_id'] == channel['binding_id']
    assert reloaded['binding_epoch'] == channel['binding_epoch']
    assert reloaded['document']['document_id'] == 'docNew'
    assert reloaded['document']['lease'] != owned['document']['lease']
    with pytest.raises(ChannelRegistryError, match='lease_stale|document_mismatch|owner_stale'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docOld',
                              lease=owned['document']['lease'], epoch=channel['binding_epoch'])
    registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docNew',
                          lease=reloaded['document']['lease'], epoch=channel['binding_epoch'])


def test_spa_same_document_id_releases_channel_a_and_does_not_claim_b(registry):
    first = registry.register(PIN_A)
    second = registry.register(PIN_B)
    owned = registry.confirm_document(
        first['binding_id'], pin=PIN_A, tab_id=7, document_id='docSame')
    moved = registry.observe_document(
        pin=PIN_B, tab_id=7, document_id='docSame')
    assert moved['released_binding_id'] == first['binding_id']
    assert registry.get(first['binding_id'])['state'] == 'waiting_document'
    assert registry.get(first['binding_id'])['document'] is None
    assert registry.get(second['binding_id'])['document'] is None
    with pytest.raises(ChannelRegistryError, match='lease_stale|owner_missing|document_mismatch'):
        registry.verify_owner(first['binding_id'], pin=PIN_A, document_id='docSame',
                              lease=owned['document']['lease'], epoch=first['binding_epoch'])
    with pytest.raises(ChannelRegistryError, match='owner_missing|lease_stale|channel_missing'):
        registry.verify_owner(second['binding_id'], pin=PIN_B, document_id='docSame',
                              lease=owned['document']['lease'], epoch=second['binding_epoch'])


def test_close_and_reconnect_keeps_binding_and_waiting_results_identity(registry):
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=4, document_id='docA')
    registry.release_document(
        channel['binding_id'], document_id='docA', lease=owned['document']['lease'])
    waiting = registry.get(channel['binding_id'])
    assert waiting['binding_id'] == channel['binding_id']
    assert waiting['pin'] == PIN_A
    assert waiting['binding_epoch'] == channel['binding_epoch']
    assert waiting['state'] == 'waiting_document'
    again = registry.register(PIN_A)
    assert again['binding_id'] == channel['binding_id']
    reconnected = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=5, document_id='docA2')
    assert reconnected['binding_id'] == channel['binding_id']
    assert reconnected['binding_epoch'] == channel['binding_epoch']
    with pytest.raises(ChannelRegistryError, match='lease_stale|document_mismatch|owner_stale'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=owned['document']['lease'], epoch=channel['binding_epoch'])


def test_expired_and_revoked_lease_are_rejected(registry):
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=8, document_id='docA', ttl_s=0.05)
    time.sleep(0.08)
    with pytest.raises(ChannelRegistryError, match='lease_expired|lease_stale|owner_stale|owner_missing'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=owned['document']['lease'], epoch=channel['binding_epoch'])
    fresh = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=8, document_id='docA')
    registry.revoke_owner(channel['binding_id'])
    with pytest.raises(ChannelRegistryError, match='lease_stale|owner_missing|owner_stale'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=fresh['document']['lease'], epoch=channel['binding_epoch'])


def test_late_release_of_old_document_does_not_drop_new_owner(registry):
    channel = registry.register(PIN_A)
    old = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=1, document_id='docOld')
    new = registry.reload_document(
        channel['binding_id'], pin=PIN_A, tab_id=1,
        old_document_id='docOld', new_document_id='docNew')
    registry.release_document(
        channel['binding_id'], document_id='docOld', lease=old['document']['lease'])
    registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docNew',
                          lease=new['document']['lease'], epoch=channel['binding_epoch'])
    assert registry.get(channel['binding_id'])['document']['document_id'] == 'docNew'


def test_concurrent_confirm_grants_only_one_owner(tmp_path):
    holder = GenerationHolder(tmp_path)
    path = tmp_path / 'gpt-channels.json'
    registry = GptChannelRegistry(path)
    channel = registry.register(PIN_A)
    results: list[tuple[str, str]] = []
    errors: list[str] = []

    def worker(document_id, tab_id):
        try:
            owned = GptChannelRegistry(path).confirm_document(
                channel['binding_id'], pin=PIN_A, tab_id=tab_id, document_id=document_id)
            results.append((document_id, owned['document']['lease']))
        except ChannelRegistryError as exc:
            errors.append(str(exc))

    threads = [
        threading.Thread(target=worker, args=('docA', 1)),
        threading.Thread(target=worker, args=('docB', 2)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 1
    assert errors == ['document_owner_busy']
    winner_doc, winner_lease = results[0]
    GptChannelRegistry(path).verify_owner(
        channel['binding_id'], pin=PIN_A, document_id=winner_doc,
        lease=winner_lease, epoch=channel['binding_epoch'])
    holder.close()


def test_one_shot_confirm_process_keeps_permission_while_generation_lives(tmp_path):
    holder = GenerationHolder(tmp_path)
    path = tmp_path / 'gpt-channels.json'
    registry = GptChannelRegistry(path)
    channel = registry.register(PIN_A)
    marker = tmp_path / 'grant.json'
    script = (
        'from pathlib import Path\n'
        'import json\n'
        'from cli_dispatcher.gpt_channels import GptChannelRegistry\n'
        f'registry = GptChannelRegistry(Path(r"{path}"))\n'
        f'owned = registry.confirm_document("{channel["binding_id"]}", pin="{PIN_A}", '
        'tab_id=9, document_id="docA")\n'
        f'Path(r"{marker}").write_text(json.dumps(dict(binding_id="{channel["binding_id"]}", '
        f'epoch={channel["binding_epoch"]}, lease=owned["document"]["lease"])), encoding="utf-8")\n'
    )
    try:
        completed = subprocess.run([sys.executable, '-c', script], check=False,
                                   capture_output=True, text=True)
        assert completed.returncode == 0, completed.stderr
        grant = json.loads(marker.read_text(encoding='utf-8'))
        restored = GptChannelRegistry(path)
        loaded = restored.get(grant['binding_id'])
        assert loaded['binding_id'] == grant['binding_id']
        assert loaded['state'] == 'connected'
        restored.verify_owner(grant['binding_id'], pin=PIN_A, document_id='docA',
                              lease=grant['lease'], epoch=grant['epoch'])
    finally:
        holder.close()


def test_generation_restart_does_not_restore_stale_permissions(tmp_path):
    path = tmp_path / 'gpt-channels.json'
    first = GenerationHolder(tmp_path)
    registry = GptChannelRegistry(path)
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=9, document_id='docA')
    first.close()
    second = GenerationHolder(tmp_path)
    try:
        restored = GptChannelRegistry(path)
        loaded = restored.get(channel['binding_id'])
        assert loaded['binding_id'] == channel['binding_id']
        assert loaded['state'] == 'waiting_document'
        assert loaded['document'] is None
        with pytest.raises(ChannelRegistryError, match='lease_stale|owner_missing|generation_stale|generation_missing'):
            restored.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                                  lease=owned['document']['lease'], epoch=channel['binding_epoch'])
    finally:
        second.close()


def test_second_live_process_can_verify_without_dropping_owner(tmp_path):
    holder = GenerationHolder(tmp_path)
    path = tmp_path / 'gpt-channels.json'
    registry = GptChannelRegistry(path)
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=6, document_id='docA')
    marker = tmp_path / 'verify.json'
    script = (
        'from pathlib import Path\n'
        'import json\n'
        'from cli_dispatcher.gpt_channels import GptChannelRegistry\n'
        f'registry = GptChannelRegistry(Path(r"{path}"))\n'
        f'registry.verify_owner("{channel["binding_id"]}", pin="{PIN_A}", '
        f'document_id="docA", lease="{owned["document"]["lease"]}", epoch={channel["binding_epoch"]})\n'
        f'Path(r"{marker}").write_text(json.dumps(registry.get("{channel["binding_id"]}")), encoding="utf-8")\n'
    )
    completed = subprocess.run([sys.executable, '-c', script], check=False,
                               capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    seen = json.loads(marker.read_text(encoding='utf-8'))
    assert seen['state'] == 'connected'
    assert seen['document']['document_id'] == 'docA'
    registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                          lease=owned['document']['lease'], epoch=channel['binding_epoch'])
    holder.close()


def test_channel_a_changes_do_not_affect_channel_b(registry):
    first = registry.register(PIN_A)
    second = registry.register(PIN_B)
    owned_a = registry.confirm_document(
        first['binding_id'], pin=PIN_A, tab_id=1, document_id='docA')
    owned_b = registry.confirm_document(
        second['binding_id'], pin=PIN_B, tab_id=2, document_id='docB')
    registry.reload_document(
        first['binding_id'], pin=PIN_A, tab_id=1,
        old_document_id='docA', new_document_id='docA2')
    registry.verify_owner(second['binding_id'], pin=PIN_B, document_id='docB',
                          lease=owned_b['document']['lease'], epoch=second['binding_epoch'])
    live_b = registry.get(second['binding_id'])
    assert live_b['binding_epoch'] == second['binding_epoch']
    assert live_b['document']['document_id'] == 'docB'
    assert owned_a['binding_id'] != owned_b['binding_id']


def test_ambiguous_document_or_channel_refuses_permission(registry):
    first = registry.register(PIN_A)
    registry.register(PIN_B)
    with pytest.raises(ChannelRegistryError, match='pin_invalid|conversation_unidentified'):
        registry.confirm_document(first['binding_id'], pin='not-a-pin', tab_id=1, document_id='docA')
    with pytest.raises(ChannelRegistryError, match='document_invalid'):
        registry.confirm_document(first['binding_id'], pin=PIN_A, tab_id=1, document_id='')
    owned = registry.confirm_document(
        first['binding_id'], pin=PIN_A, tab_id=1, document_id='docShared')
    with pytest.raises(ChannelRegistryError, match='document_ambiguous|document_owner_busy|pin_mismatch'):
        registry.confirm_document(
            registry.get_by_pin(PIN_B)['binding_id'], pin=PIN_B, tab_id=2, document_id='docShared')
    registry.verify_owner(first['binding_id'], pin=PIN_A, document_id='docShared',
                          lease=owned['document']['lease'], epoch=first['binding_epoch'])


def test_legacy_epoch_zero_cannot_authorize(registry):
    channel = registry.register(PIN_A)
    owned = registry.confirm_document(
        channel['binding_id'], pin=PIN_A, tab_id=1, document_id='docA')
    with pytest.raises(ChannelRegistryError, match='epoch_stale|epoch_invalid'):
        registry.require_epoch(channel['binding_id'], 0)
    with pytest.raises(ChannelRegistryError, match='epoch_stale|epoch_invalid'):
        registry.verify_owner(channel['binding_id'], pin=PIN_A, document_id='docA',
                              lease=owned['document']['lease'], epoch=0)
    view = dict(binding_id=channel['binding_id'], pin=PIN_A, binding_epoch=0,
                source='legacy_single_channel')
    with pytest.raises(ChannelRegistryError, match='epoch_stale|epoch_invalid|legacy_epoch'):
        registry.resolve_with_legacy(PIN_A, view)
