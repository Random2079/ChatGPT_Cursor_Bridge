"""MULTICHAT.03.1–03.2 — persistent GPT channel registry and legacy migration."""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import (
    FORMAT_NAME,
    FORMAT_VERSION,
    ChannelRegistryError,
    GptChannelRegistry,
    migrate_legacy_single_channel,
    read_legacy_single_channel,
)
from cli_dispatcher.native_channel import BINDING_RE, PIN_RE
from tests.gpt_channel_fixtures import GenerationHolder

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
PIN_C = 'cccccccc-cccc-cccc-cccc-cccccccccccc'


@pytest.fixture
def registry(tmp_path):
    holder = GenerationHolder(tmp_path)
    try:
        yield GptChannelRegistry(tmp_path / 'gpt-channels.json')
    finally:
        holder.close()


def test_register_two_independent_channels(registry):
    first = registry.register(PIN_A)
    second = registry.register(PIN_B)
    assert first['binding_id'] != second['binding_id']
    assert BINDING_RE.fullmatch(first['binding_id'])
    assert first['pin'] == PIN_A
    assert second['pin'] == PIN_B
    assert first['binding_epoch'] == 1
    assert second['binding_epoch'] == 1
    listed = {row['binding_id']: row for row in registry.list_channels()}
    assert set(listed) == {first['binding_id'], second['binding_id']}
    assert registry.get(first['binding_id'])['pin'] == PIN_A
    assert registry.get_by_pin(PIN_B)['binding_id'] == second['binding_id']


def test_reregister_same_conversation_does_not_duplicate(registry):
    first = registry.register(PIN_A, project_container='g-p-TEAM1')
    again = registry.register(PIN_A.upper(), project_container='g-p-TEAM1')
    assert again['binding_id'] == first['binding_id']
    assert again['pin'] == PIN_A
    assert len(registry.list_channels()) == 1


def test_change_and_disconnect_one_channel_leaves_the_other(registry):
    first = registry.register(PIN_A)
    second = registry.register(PIN_B)
    attached = registry.attach_document(
        first['binding_id'], pin=PIN_A, tab_id=11, document_id='docA', lease='a' * 64)
    registry.bump_epoch(first['binding_id'])
    registry.disconnect(first['binding_id'])
    live_b = registry.get(second['binding_id'])
    dead_a = registry.get(first['binding_id'])
    assert live_b['pin'] == PIN_B
    assert live_b['state'] != 'disconnected'
    assert live_b['binding_epoch'] == 1
    assert dead_a['state'] == 'disconnected'
    assert dead_a['document'] is None
    assert dead_a['binding_id'] == first['binding_id']
    assert dead_a['pin'] == PIN_A
    assert attached['document']['document_id'] == 'docA'
    assert len(registry.list_channels()) == 2


def test_registry_survives_restart_without_live_lease(tmp_path):
    path = tmp_path / 'gpt-channels.json'
    marker = tmp_path / 'owner.json'
    script = (
        'from pathlib import Path\n'
        'import json, sys\n'
        f'sys.path.insert(0, r"{Path(__file__).resolve().parents[1]}")\n'
        'from cli_dispatcher.gpt_channels import GptChannelRegistry\n'
        'from tests.gpt_channel_fixtures import GenerationHolder\n'
        f'path = Path(r"{path}")\n'
        'holder = GenerationHolder(path.parent)\n'
        'registry = GptChannelRegistry(path)\n'
        f'channel = registry.register("{PIN_A}")\n'
        'registry.attach_document(channel["binding_id"], pin=channel["pin"], '
        'tab_id=3, document_id="docA", lease="b"*64)\n'
        f'registry.register("{PIN_B}")\n'
        f'Path(r"{marker}").write_text(json.dumps(channel), encoding="utf-8")\n'
        'holder.close()\n'
    )
    import subprocess, sys
    completed = subprocess.run([sys.executable, '-c', script], check=False,
                               capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    channel = json.loads(marker.read_text(encoding='utf-8'))
    restored = GptChannelRegistry(path)
    loaded = restored.get(channel['binding_id'])
    assert loaded['pin'] == PIN_A
    assert loaded['binding_id'] == channel['binding_id']
    assert loaded['document'] is None
    assert loaded['state'] == 'waiting_document'
    assert restored.get_by_pin(PIN_B)['pin'] == PIN_B
    raw = json.loads(path.read_text(encoding='utf-8'))
    assert raw['format'] == FORMAT_NAME
    assert raw['version'] == FORMAT_VERSION


def test_stale_epoch_is_rejected(registry):
    channel = registry.register(PIN_A)
    registry.require_epoch(channel['binding_id'], 1)
    registry.bump_epoch(channel['binding_id'])
    with pytest.raises(ChannelRegistryError, match='epoch_stale'):
        registry.require_epoch(channel['binding_id'], 1)
    registry.require_epoch(channel['binding_id'], 2)


def test_ambiguous_pin_is_not_resolved_automatically(tmp_path):
    path = tmp_path / 'gpt-channels.json'
    path.write_text(json.dumps(dict(
        format=FORMAT_NAME, version=FORMAT_VERSION, channels=[
            dict(binding_id='a' * 32, pin=PIN_A, binding_epoch=1, state='waiting_document',
                 project_container=None, document=None, history=[]),
            dict(binding_id='b' * 32, pin=PIN_A, binding_epoch=1, state='waiting_document',
                 project_container=None, document=None, history=[]),
        ])), encoding='utf-8')
    registry = GptChannelRegistry(path)
    with pytest.raises(ChannelRegistryError, match='pin_ambiguous'):
        registry.get_by_pin(PIN_A)
    with pytest.raises(ChannelRegistryError, match='pin_ambiguous'):
        registry.register(PIN_A)


def test_document_pin_mismatch_and_second_document_are_refused(registry):
    channel = registry.register(PIN_A)
    registry.attach_document(channel['binding_id'], pin=PIN_A, tab_id=1,
                             document_id='docA', lease='c' * 64)
    with pytest.raises(ChannelRegistryError, match='pin_mismatch'):
        registry.attach_document(channel['binding_id'], pin=PIN_B, tab_id=1,
                                 document_id='docA', lease='c' * 64)
    with pytest.raises(ChannelRegistryError, match='document_owner_busy'):
        registry.attach_document(channel['binding_id'], pin=PIN_A, tab_id=2,
                                 document_id='docB', lease='d' * 64)


def test_unknown_or_invalid_pin_is_refused(registry):
    with pytest.raises(ChannelRegistryError, match='pin_invalid'):
        registry.register('not-a-conversation')
    with pytest.raises(ChannelRegistryError, match='channel_missing'):
        registry.get('0' * 32)


def test_legacy_single_channel_is_read_without_migration(tmp_path):
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'experimental-inbox.sqlite3'
    inbox.write_bytes(b'')
    config.write_text(json.dumps(dict(
        extension_id='a' * 32, pin=PIN_C, binding_id='c' * 32,
        binding_epoch=4, inbox=str(inbox))), encoding='utf-8')
    (tmp_path / 'native-channel.json').write_text(json.dumps(dict(
        epoch=4, binding_id='c' * 32, pin=PIN_C, retired=[])), encoding='utf-8')
    view = read_legacy_single_channel(config)
    assert view['binding_id'] == 'c' * 32
    assert view['pin'] == PIN_C
    assert view['binding_epoch'] == 4
    assert view['source'] == 'legacy_single_channel'
    assert not (tmp_path / 'gpt-channels.json').exists()
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    assert registry.list_channels() == []
    assert PIN_RE.fullmatch(view['pin'])


def test_legacy_and_registry_disagreement_is_ambiguous(tmp_path):
    registry = GptChannelRegistry(tmp_path / 'gpt-channels.json')
    registry.register(PIN_A)
    view = dict(binding_id='d' * 32, pin=PIN_A, binding_epoch=1,
                source='legacy_single_channel')
    with pytest.raises(ChannelRegistryError, match='channel_ambiguous'):
        registry.resolve_with_legacy(PIN_A, view)


def test_unknown_store_version_is_refused(tmp_path):
    path = tmp_path / 'gpt-channels.json'
    path.write_text(json.dumps(dict(format=FORMAT_NAME, version=99, channels=[])),
                    encoding='utf-8')
    with pytest.raises(ChannelRegistryError, match='store_version_unsupported'):
        GptChannelRegistry(path)


def _write_legacy(tmp_path, *, pin, binding_id, epoch=4, native=True):
    inbox = tmp_path / 'experimental-inbox.sqlite3'
    if not inbox.exists():
        inbox.write_bytes(b'')
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(
        extension_id='a' * 32, pin=pin, binding_id=binding_id,
        binding_epoch=epoch, inbox=str(inbox))), encoding='utf-8')
    native_path = tmp_path / 'native-channel.json'
    if native:
        native_path.write_text(json.dumps(dict(
            epoch=epoch, binding_id=binding_id, pin=pin, retired=[])), encoding='utf-8')
    elif native_path.exists():
        native_path.unlink()
    return config


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_stale_registry_instances_do_not_lose_a_channel(tmp_path):
    path = tmp_path / 'gpt-channels.json'
    first = GptChannelRegistry(path)
    second = GptChannelRegistry(path)
    first.register(PIN_A)
    second.register(PIN_B)
    pins = {row['pin'] for row in GptChannelRegistry(path).list_channels()}
    assert pins == {PIN_A, PIN_B}


def test_concurrent_register_keeps_both_channels(tmp_path):
    path = tmp_path / 'gpt-channels.json'
    errors: list[BaseException] = []

    def worker(pin):
        try:
            GptChannelRegistry(path).register(pin)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(pin,)) for pin in (PIN_A, PIN_B)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    pins = {row['pin'] for row in GptChannelRegistry(path).list_channels()}
    assert pins == {PIN_A, PIN_B}


def test_interrupted_save_keeps_previous_channels(tmp_path, monkeypatch):
    path = tmp_path / 'gpt-channels.json'
    registry = GptChannelRegistry(path)
    first = registry.register(PIN_A)

    def boom(*_args, **_kwargs):
        raise OSError('simulated_interrupt')

    monkeypatch.setattr('cli_dispatcher.gpt_channels.write_state', boom)
    with pytest.raises(OSError, match='simulated_interrupt'):
        registry.register(PIN_B)
    restored = GptChannelRegistry(path)
    listed = restored.list_channels()
    assert len(listed) == 1
    assert listed[0]['binding_id'] == first['binding_id']
    assert listed[0]['pin'] == PIN_A


def test_legacy_config_migrates_to_first_channel(tmp_path):
    config = _write_legacy(tmp_path, pin=PIN_C, binding_id='c' * 32, epoch=4)
    before = {name: _sha256(tmp_path / name) for name in ('config.json', 'native-channel.json')}
    channel = migrate_legacy_single_channel(tmp_path / 'gpt-channels.json', config)
    assert channel['binding_id'] == 'c' * 32
    assert channel['pin'] == PIN_C
    assert channel['binding_epoch'] == 4
    assert channel['state'] == 'waiting_document'
    listed = GptChannelRegistry(tmp_path / 'gpt-channels.json').list_channels()
    assert len(listed) == 1
    assert listed[0]['binding_id'] == 'c' * 32
    assert {name: _sha256(tmp_path / name) for name in before} == before


def test_repeat_migration_does_not_change_identifiers(tmp_path):
    config = _write_legacy(tmp_path, pin=PIN_C, binding_id='c' * 32, epoch=4)
    store = tmp_path / 'gpt-channels.json'
    first = migrate_legacy_single_channel(store, config)
    snapshot = store.read_bytes()
    again = migrate_legacy_single_channel(store, config)
    assert again['binding_id'] == first['binding_id']
    assert again['pin'] == first['pin']
    assert again['binding_epoch'] == first['binding_epoch']
    assert len(GptChannelRegistry(store).list_channels()) == 1
    assert store.read_bytes() == snapshot


def test_migration_keeps_a_second_registered_channel(tmp_path):
    config = _write_legacy(tmp_path, pin=PIN_C, binding_id='c' * 32, epoch=4)
    store = tmp_path / 'gpt-channels.json'
    registry = GptChannelRegistry(store)
    extra = registry.register(PIN_B)
    migrated = migrate_legacy_single_channel(store, config)
    listed = {row['binding_id']: row for row in GptChannelRegistry(store).list_channels()}
    assert extra['binding_id'] in listed
    assert migrated['binding_id'] in listed
    assert listed[extra['binding_id']]['pin'] == PIN_B
    assert listed[migrated['binding_id']]['pin'] == PIN_C
    assert len(listed) == 2


def test_damaged_or_incomplete_legacy_is_not_bound(tmp_path):
    store = tmp_path / 'gpt-channels.json'
    damaged = tmp_path / 'config.json'
    damaged.write_text('{not-json', encoding='utf-8')
    with pytest.raises(ChannelRegistryError, match='legacy_pin_invalid|legacy_incomplete|legacy_unreadable'):
        migrate_legacy_single_channel(store, damaged)
    incomplete = _write_legacy(tmp_path, pin=PIN_C, binding_id='c' * 32, epoch=4, native=False)
    with pytest.raises(ChannelRegistryError, match='legacy_incomplete'):
        migrate_legacy_single_channel(store, incomplete)
    zero = _write_legacy(tmp_path, pin=PIN_C, binding_id='c' * 32, epoch=0)
    with pytest.raises(ChannelRegistryError, match='legacy_incomplete|legacy_epoch'):
        migrate_legacy_single_channel(store, zero)
    assert not store.exists() or GptChannelRegistry(store).list_channels() == []


def test_identifier_and_epoch_conflict_are_refused(tmp_path):
    store = tmp_path / 'gpt-channels.json'
    config = _write_legacy(tmp_path, pin=PIN_A, binding_id='a' * 32, epoch=3)
    registry = GptChannelRegistry(store)
    registry.register(PIN_A)
    with pytest.raises(ChannelRegistryError, match='channel_ambiguous|binding_conflict|pin_conflict'):
        migrate_legacy_single_channel(store, config)
    other = tmp_path / 'other'
    other.mkdir()
    conflict = _write_legacy(other, pin=PIN_B, binding_id='b' * 32, epoch=2)
    (other / 'native-channel.json').write_text(json.dumps(dict(
        epoch=9, binding_id='b' * 32, pin=PIN_B, retired=[])), encoding='utf-8')
    with pytest.raises(ChannelRegistryError, match='legacy_epoch_mismatch|legacy_binding_mismatch|legacy_pin_mismatch'):
        migrate_legacy_single_channel(store, conflict)
    listed = GptChannelRegistry(store).list_channels()
    assert len(listed) == 1
    assert listed[0]['pin'] == PIN_A


def test_interrupted_migration_recovers_without_duplicates(tmp_path, monkeypatch):
    config = _write_legacy(tmp_path, pin=PIN_C, binding_id='c' * 32, epoch=4)
    store = tmp_path / 'gpt-channels.json'
    before = {name: _sha256(tmp_path / name) for name in ('config.json', 'native-channel.json')}
    real_write = __import__('cli_dispatcher.gpt_channels', fromlist=['write_state']).write_state
    interrupted = {'done': False}

    def flaky(path, text, **kwargs):
        if Path(path).name == 'gpt-channels.json' and not interrupted['done']:
            interrupted['done'] = True
            Path(str(path) + '.partial.tmp').write_text(text[:20], encoding='utf-8')
            raise OSError('simulated_migration_interrupt')
        return real_write(path, text, **kwargs)

    monkeypatch.setattr('cli_dispatcher.gpt_channels.write_state', flaky)
    with pytest.raises(OSError, match='simulated_migration_interrupt'):
        migrate_legacy_single_channel(store, config)
    monkeypatch.setattr('cli_dispatcher.gpt_channels.write_state', real_write)
    recovered = migrate_legacy_single_channel(store, config)
    assert recovered['binding_id'] == 'c' * 32
    assert recovered['binding_epoch'] == 4
    assert len(GptChannelRegistry(store).list_channels()) == 1
    again = migrate_legacy_single_channel(store, config)
    assert again['binding_id'] == recovered['binding_id']
    assert {name: _sha256(tmp_path / name) for name in before} == before


def test_unknown_store_version_blocks_migration(tmp_path):
    config = _write_legacy(tmp_path, pin=PIN_C, binding_id='c' * 32, epoch=4)
    store = tmp_path / 'gpt-channels.json'
    payload = json.dumps(dict(format=FORMAT_NAME, version=99, channels=[]))
    store.write_text(payload, encoding='utf-8')
    with pytest.raises(ChannelRegistryError, match='store_version_unsupported'):
        migrate_legacy_single_channel(store, config)
    assert store.read_text(encoding='utf-8') == payload
    assert json.loads(config.read_text(encoding='utf-8'))['binding_id'] == 'c' * 32
