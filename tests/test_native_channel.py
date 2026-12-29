"""BRIDGE.M0.3 — Native Messaging channel identity and safe binding recreation.

Isolated temporary trees only. No registry access, no live host, no real
binding is touched.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from cli_dispatcher.native_channel import (
    CHANNEL_LEASE_NAME,
    CHANNEL_STATE_NAME,
    ChannelError,
    ChannelIdentity,
    ChannelLease,
    channel_owner,
    commit_recreation,
    identity_of,
    is_stale,
    plan_recreation,
    read_config,
    read_epoch,
    reconnect_plan,
    registration_commands,
    registration_state,
    retire_binding,
    screen_capture,
    screen_return,
    validate_config,
)

PIN = '0000c006-0000-4000-8000-00000000c006'
OTHER_PIN = '0000c021-0000-4000-8000-00000000c021'
EXT = 'onmcilbboaceckohhpdkmhjlhndcdjea'
BINDING = '1cec271ef440456897b704c0ba6112c4'


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')


def _make_channel(root: Path, *, pin: str = PIN, binding: str = BINDING) -> Path:
    _write_json(root / 'config.json', {
        'extension_id': EXT,
        'pin': pin,
        'inbox': str(root / 'experimental-inbox.sqlite3'),
        'binding_id': binding,
    })
    (root / 'experimental-inbox.sqlite3').write_bytes(b'')
    _write_json(root / 'native-host.json', {'name': 'com.bridge.experimental_handoff'})
    (root / 'bridge_native.cmd').write_text('@echo off\n', encoding='utf-8')
    (root / 'register-host.reg').write_text('Windows Registry Editor\n', encoding='utf-8')
    _write_json(root / 'registration-before.json', {'previous': None})
    return root


# ---------------- config validation ----------------

def test_valid_config_has_no_problems(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    assert validate_config(read_config(root / 'config.json')) == []


def test_missing_config_is_reported(tmp_path):
    assert validate_config(read_config(tmp_path / 'absent.json')) == ['config_missing']


def test_invalid_pin_extension_and_inbox_are_reported(tmp_path):
    path = tmp_path / 'config.json'
    _write_json(path, {'extension_id': 'not-an-id', 'pin': 'nope', 'inbox': ''})
    problems = validate_config(read_config(path))
    assert 'extension_id_invalid' in problems
    assert 'pin_invalid' in problems
    assert 'inbox_missing' in problems


def test_invalid_binding_is_reported(tmp_path):
    path = tmp_path / 'config.json'
    _write_json(path, {'extension_id': EXT, 'pin': PIN,
                       'inbox': str(tmp_path / 'i.sqlite3'),
                       'binding_id': 'too-short'})
    assert 'binding_id_invalid' in validate_config(read_config(path))


# ---------------- channel identity ----------------

def test_identity_uses_directory_not_inbox_string(tmp_path):
    a = _make_channel(tmp_path / 'prod')
    b = _make_channel(tmp_path / 'sandbox')
    ida = identity_of(a / 'config.json', environment='production')
    idb = identity_of(b / 'config.json', environment='sandbox')
    assert ida.root != idb.root
    assert not ida.same_channel(idb), 'different roots are different channels'
    assert ida.environment == 'production' and idb.environment == 'sandbox'


def test_same_root_same_pin_is_one_channel(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    a = identity_of(root / 'config.json')
    b = identity_of(root / 'config.json')
    assert a.same_channel(b)
    assert a.same_binding(b)


def test_same_root_different_pin_is_a_different_chat(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    a = identity_of(root / 'config.json')
    _write_json(root / 'config.json', {'extension_id': EXT, 'pin': OTHER_PIN,
                                       'inbox': str(root / 'experimental-inbox.sqlite3'),
                                       'binding_id': BINDING})
    b = identity_of(root / 'config.json')
    assert not a.same_channel(b)


def test_same_pin_different_binding_is_not_the_same_binding(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    a = identity_of(root / 'config.json')
    b = ChannelIdentity(root=a.root, pin=a.pin, binding_id='f' * 32, epoch=1)
    assert a.same_channel(b)
    assert not a.same_binding(b)


# ---------------- binding epochs and staleness ----------------

def test_epoch_starts_at_zero_without_state(tmp_path):
    state = read_epoch(tmp_path / 'empty')
    assert state['epoch'] == 0 and state['binding_id'] == ''


def test_commit_recreation_preserves_pin_and_issues_new_binding(tmp_path):
    source = _make_channel(tmp_path / 'old')
    target = tmp_path / 'new'
    target.mkdir()
    result = commit_recreation(source / 'config.json', target, binding_id='a' * 32)
    assert result['pin'] == PIN
    assert result['binding_id'] == 'a' * 32
    assert result['previous_binding'] == BINDING
    assert BINDING in result['stale_bindings']
    assert result['epoch'] == 1

    new_config = read_config(target / 'config.json')
    assert new_config['pin'] == PIN, 'the owner-chosen chat must survive'
    assert new_config['binding_id'] == 'a' * 32
    assert new_config['inbox'] == str(target / 'experimental-inbox.sqlite3')
    # The old inbox path must not leak into the new config.
    assert str(source / 'experimental-inbox.sqlite3') != new_config['inbox']


def test_commit_recreation_bumps_epoch_and_accumulates_retired(tmp_path):
    source = _make_channel(tmp_path / 'old')
    target = tmp_path / 'new'
    target.mkdir()
    first = commit_recreation(source / 'config.json', target, binding_id='a' * 32)
    second = commit_recreation(source / 'config.json', target, binding_id='b' * 32)
    assert second['epoch'] == first['epoch'] + 1
    assert 'a' * 32 in second['retired']
    assert BINDING in second['retired']


def test_commit_recreation_refuses_same_directory(tmp_path):
    source = _make_channel(tmp_path / 'nm')
    with pytest.raises(ChannelError, match='same_environment'):
        commit_recreation(source / 'config.json', source)


def test_commit_recreation_refuses_broken_source(tmp_path):
    broken = tmp_path / 'broken'
    _write_json(broken / 'config.json', {'extension_id': 'bad'})
    with pytest.raises(ChannelError, match='source_config_invalid'):
        commit_recreation(broken / 'config.json', tmp_path / 'new')


def test_commit_recreation_refuses_invalid_binding(tmp_path):
    source = _make_channel(tmp_path / 'old')
    target = tmp_path / 'new'
    target.mkdir()
    with pytest.raises(ChannelError, match='binding_id_invalid'):
        commit_recreation(source / 'config.json', target, binding_id='nope')


def test_stale_detection_by_epoch(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    commit_recreation(root / 'config.json', tmp_path / 'new', binding_id='a' * 32)
    current = read_epoch(tmp_path / 'new')
    assert is_stale({'binding_epoch': 0, 'binding_id': BINDING}, current) is True
    assert is_stale({'binding_epoch': current['epoch'],
                     'binding_id': current['binding_id']}, current) is False
    # No stamp at all is "unknown", not stale — the caller decides.
    assert is_stale(None, current) is False
    assert is_stale({}, current) is False


def test_stale_detection_by_binding_id_only(tmp_path):
    current = dict(epoch=3, binding_id='a' * 32, retired=[BINDING])
    assert is_stale({'binding_id': BINDING}, current) is True
    assert is_stale({'binding_id': 'a' * 32}, current) is False


def test_retire_binding_clears_live_binding_and_keeps_history(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    _write_json(root / CHANNEL_STATE_NAME,
                {'epoch': 2, 'binding_id': 'a' * 32, 'pin': PIN, 'retired': [BINDING]})
    result = retire_binding(root, reason='stop')
    assert result['retired_binding'] == 'a' * 32
    assert result['epoch'] == 3
    state = read_epoch(root)
    assert state['binding_id'] == ''
    assert set(state['retired']) == {BINDING, 'a' * 32}


def test_retired_list_is_bounded(tmp_path):
    root = tmp_path / 'nm'
    root.mkdir()
    _write_json(root / CHANNEL_STATE_NAME,
                {'epoch': 1, 'binding_id': '', 'pin': PIN,
                 'retired': [f'{i:032x}' for i in range(40)]})
    result = retire_binding(root)
    assert len(result['retired']) <= 32


# ---------------- recreation plan ----------------

def test_recreation_plan_keeps_pin_and_drops_binding(tmp_path):
    root = _make_channel(tmp_path / 'old')
    plan = plan_recreation(root / 'config.json', tmp_path / 'new')
    assert plan['ready'] is True
    assert plan['pin'] == PIN
    assert plan['old_binding_id'] == BINDING
    assert plan['problems'] == []
    assert plan['command'][:2] == ['python', 'experiments/chrome_handoff/prepare_install.py']
    assert PIN in plan['command']
    assert str(root / 'experimental-inbox.sqlite3') not in plan['command']
    assert plan['registry_key'].endswith('com.bridge.experimental_handoff')


def test_recreation_plan_refuses_broken_source(tmp_path):
    broken = tmp_path / 'broken'
    _write_json(broken / 'config.json', {'extension_id': EXT})
    plan = plan_recreation(broken / 'config.json', tmp_path / 'new')
    assert plan['ready'] is False
    assert 'pin_invalid' in plan['problems']
    assert plan['command'] == []


# ---------------- single ownership ----------------

def test_channel_lease_is_exclusive(tmp_path):
    root = tmp_path / 'nm'
    root.mkdir()
    first = ChannelLease(root).acquire()
    try:
        with pytest.raises(ChannelError, match='channel_owned_by_another_instance'):
            ChannelLease(root).acquire()
        assert channel_owner(root)['leased'] is True
    finally:
        first.release()
    assert channel_owner(root)['leased'] is False
    # After release another instance may take it.
    second = ChannelLease(root).acquire()
    second.release()


def test_channel_owner_without_lock_file(tmp_path):
    assert channel_owner(tmp_path / 'empty') == dict(leased=False)


# ---------------- Windows registration restore ----------------

def test_registration_state_without_previous_value(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    state = registration_state(root)
    assert state['previous'] is None
    assert state['restore'] == 'delete_key'
    assert state['backup_present'] is True


def test_registration_state_with_previous_value(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    _write_json(root / 'registration-before.json',
                {'previous': r'C:\old\native-host.json'})
    state = registration_state(root)
    assert state['restore'] == 'restore_previous_value'


def test_registration_state_without_backup_is_unknown(tmp_path):
    root = tmp_path / 'nm'
    root.mkdir()
    assert registration_state(root)['restore'] == 'unknown_previous'


def test_registration_commands_full_restore(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    commands = registration_commands(root)
    assert commands['register'] == ['reg', 'import', str(root / 'register-host.reg')]
    assert commands['unregister'] == ['reg', 'delete', commands['registry_key'], '/f']
    assert commands['restore_previous'] == []
    assert commands['restore_mode'] == 'delete_key'
    assert commands['verify'] == ['reg', 'query', commands['registry_key']]


def test_registration_commands_restore_previous_value(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    _write_json(root / 'registration-before.json',
                {'previous': r'C:\old\native-host.json'})
    commands = registration_commands(root)
    assert commands['restore_mode'] == 'restore_previous_value'
    assert r'C:\old\native-host.json' in commands['restore_previous']


# ---------------- no side effects ----------------

def test_channel_module_does_not_import_or_call_delivery():
    """Channel identity must stay offline and never touch the transport."""
    import inspect

    from cli_dispatcher import native_channel

    source = inspect.getsource(native_channel)
    for forbidden in ('gpt_return_protocol', 'desktop_service', 'native_host',
                      'subprocess', 'Popen', 'urlopen', 'requests.', 'winreg'):
        assert forbidden not in source, f'channel module must not touch {forbidden}'


# ---------------- screening: stale captures and returns ----------------

def test_screen_capture_allows_legacy_before_any_epoch():
    """No epoch yet: historical data must not be retroactively invalidated."""
    assert screen_capture({}, {'epoch': 0, 'binding_id': ''}) == dict(
        allowed=True, reason='no_epoch')


def test_screen_capture_refuses_unstamped_after_rebind():
    current = {'epoch': 2, 'binding_id': 'a' * 32, 'retired': [BINDING]}
    result = screen_capture({}, current)
    assert result == dict(allowed=False, reason='unstamped_after_rebind')


def test_screen_capture_refuses_stale_epoch():
    current = {'epoch': 2, 'binding_id': 'a' * 32, 'retired': [BINDING]}
    result = screen_capture({'binding_epoch': 1, 'binding_id': 'a' * 32}, current)
    assert result['allowed'] is False
    assert result['reason'] == 'epoch_stale'


def test_screen_capture_refuses_retired_binding():
    current = {'epoch': 2, 'binding_id': 'a' * 32, 'retired': [BINDING]}
    result = screen_capture({'binding_epoch': 2, 'binding_id': BINDING}, current)
    assert result == dict(allowed=False, reason='binding_retired')


def test_screen_capture_refuses_unknown_binding():
    current = {'epoch': 2, 'binding_id': 'a' * 32, 'retired': []}
    result = screen_capture({'binding_epoch': 2, 'binding_id': 'b' * 32}, current)
    assert result == dict(allowed=False, reason='binding_mismatch')


def test_screen_capture_allows_current_binding():
    current = {'epoch': 2, 'binding_id': 'a' * 32, 'retired': [BINDING]}
    result = screen_capture({'binding_epoch': 2, 'binding_id': 'a' * 32}, current)
    assert result == dict(allowed=True, reason='current')


def test_screen_return_refuses_retired_binding():
    current = {'epoch': 3, 'binding_id': 'a' * 32, 'retired': [BINDING]}
    assert screen_return({'gpt_binding': BINDING}, current) == dict(
        allowed=False, reason='binding_retired')


def test_screen_return_allows_current_binding():
    current = {'epoch': 3, 'binding_id': 'a' * 32, 'retired': [BINDING]}
    assert screen_return({'gpt_binding': 'a' * 32}, current)['allowed'] is True


def test_screen_return_refuses_missing_binding_after_epoch():
    current = {'epoch': 3, 'binding_id': 'a' * 32, 'retired': []}
    assert screen_return({}, current) == dict(allowed=False, reason='binding_missing')


def test_screen_return_keeps_legacy_behaviour_without_epoch():
    assert screen_return({'gpt_binding': BINDING}, {'epoch': 0})['allowed'] is True


def test_reconnect_keeps_binding_but_voids_permits(tmp_path):
    root = _make_channel(tmp_path / 'nm')
    plan = reconnect_plan(root / 'config.json')
    assert plan['ready'] is True
    assert plan['pin'] == PIN
    assert plan['binding_id'] == BINDING
    assert 'pin' in plan['keep'] and 'binding_id' in plan['keep']
    assert plan['renew'] == ['document lease']
    assert 'return permits' in plan['void']
    assert 'insert grants' in plan['void']


def test_reconnect_plan_reports_broken_config(tmp_path):
    broken = tmp_path / 'broken'
    _write_json(broken / 'config.json', {'extension_id': EXT})
    plan = reconnect_plan(broken / 'config.json')
    assert plan['ready'] is False
    assert 'pin_invalid' in plan['problems']


def test_rebind_then_screen_makes_old_capture_stale(tmp_path):
    """End-to-end: recreate the binding, then the old stamp must be refused."""
    source = _make_channel(tmp_path / 'old')
    target = tmp_path / 'new'
    target.mkdir()
    commit_recreation(source / 'config.json', target, binding_id='c' * 32)
    current = read_epoch(target)
    old_capture = {'binding_epoch': 0, 'binding_id': BINDING}
    assert screen_capture(old_capture, current)['allowed'] is False
    new_capture = {'binding_epoch': current['epoch'],
                   'binding_id': current['binding_id']}
    assert screen_capture(new_capture, current)['allowed'] is True
    old_result = {'gpt_binding': BINDING}
    assert screen_return(old_result, current)['allowed'] is False
