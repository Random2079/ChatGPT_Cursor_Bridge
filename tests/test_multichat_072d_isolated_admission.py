"""MULTICHAT.07.2-D1 — isolated admission by the channel that owns the stamp."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import GptChannelRegistry, screen_channel_stamp
from tests.gpt_channel_fixtures import GenerationHolder

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'


@pytest.fixture
def channels(tmp_path):
    root = tmp_path / 'channel'
    root.mkdir()
    holder = GenerationHolder(root)
    registry = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root)
    channel_a = registry.register(PIN_A)
    channel_b = registry.register(PIN_B)
    try:
        yield dict(root=root, registry=registry, a=channel_a, b=channel_b)
    finally:
        holder.close()


def test_both_channels_admit_their_own_stamp(channels):
    """The defect: isolated admission compared every chat with one config binding."""
    root = channels['root']
    for name in ('a', 'b'):
        channel = channels[name]
        verdict = screen_channel_stamp(root, binding_id=channel['binding_id'],
                                       binding_epoch=channel['binding_epoch'],
                                       pin=channel['pin'])
        assert verdict['allowed'] is True, (name, verdict)
        assert verdict['reason'] == 'current'
        assert verdict['binding_id'] == channel['binding_id']


def test_foreign_binding_is_refused(channels):
    verdict = screen_channel_stamp(
        channels['root'], binding_id='c' * 32, binding_epoch=1, pin=PIN_A)
    assert verdict == dict(allowed=False, reason='channel_missing')


def test_spoofed_binding_under_a_live_pin_is_refused(channels):
    """A command in chat A cannot claim chat B's channel."""
    verdict = screen_channel_stamp(
        channels['root'], binding_id=channels['b']['binding_id'],
        binding_epoch=channels['b']['binding_epoch'], pin=PIN_A)
    assert verdict == dict(allowed=False, reason='pin_mismatch')


def test_stale_epoch_is_refused(channels):
    channel = channels['a']
    verdict = screen_channel_stamp(
        channels['root'], binding_id=channel['binding_id'],
        binding_epoch=channel['binding_epoch'] + 1, pin=channel['pin'])
    assert verdict == dict(allowed=False, reason='epoch_stale')


@pytest.mark.parametrize('stamp', [dict(binding_epoch=0), dict(binding_epoch='1'),
                                   dict(binding_epoch=None), dict(binding_epoch=-1)])
def test_unstamped_or_untyped_epoch_is_refused(channels, stamp):
    channel = channels['a']
    verdict = screen_channel_stamp(
        channels['root'], binding_id=channel['binding_id'],
        binding_epoch=stamp['binding_epoch'], pin=channel['pin'])
    assert verdict == dict(allowed=False, reason='unstamped_after_rebind')


def test_missing_binding_is_refused(channels):
    assert screen_channel_stamp(channels['root'], binding_id='',
                                binding_epoch=1) == dict(
        allowed=False, reason='binding_missing')


def test_disconnected_channel_is_refused(channels):
    channel = channels['a']
    channels['registry'].disconnect(channel['binding_id'])
    verdict = screen_channel_stamp(
        channels['root'], binding_id=channel['binding_id'],
        binding_epoch=channel['binding_epoch'], pin=channel['pin'])
    assert verdict == dict(allowed=False, reason='channel_disconnected')


def test_unreadable_store_refuses_closed(channels):
    (channels['root'] / 'gpt-channels.json').write_text('{', encoding='utf-8')
    verdict = screen_channel_stamp(channels['root'], binding_id=channels['a']['binding_id'],
                                   binding_epoch=1)
    assert verdict == dict(allowed=False, reason='channel_unavailable')


def test_epoch_bump_makes_the_old_stamp_stale(channels):
    channel = channels['a']
    channels['registry'].bump_epoch(channel['binding_id'])
    old = screen_channel_stamp(channels['root'], binding_id=channel['binding_id'],
                               binding_epoch=channel['binding_epoch'], pin=channel['pin'])
    assert old == dict(allowed=False, reason='epoch_stale')
    fresh = screen_channel_stamp(channels['root'], binding_id=channel['binding_id'],
                                 binding_epoch=channel['binding_epoch'] + 1,
                                 pin=channel['pin'])
    assert fresh['allowed'] is True


class _Task:
    def __init__(self, *, binding, epoch, chat_id):
        self.gpt_binding = binding
        self.binding_epoch = epoch
        self.chat_id = chat_id
        self.manual_permit = None


def _service(channels):
    from cli_dispatcher.desktop_service import DesktopService

    root = channels['root']
    config = root / 'config.json'
    config.write_text(json.dumps(dict(
        extension_id='a' * 32, pin=PIN_A, binding_id=channels['a']['binding_id'],
        inbox=str(root / 'experimental-inbox.sqlite3'),
        binding_epoch=channels['a']['binding_epoch'],
        gpt_channel_registry='isolated')), encoding='utf-8')
    service = DesktopService(root / 'state', [], lambda *_: pytest.fail('provider'),
                             '', is_fixture=False, chrome_session_id=PIN_A,
                             extension_config_dir=root)
    return service


def test_production_task_check_admits_both_isolated_channels(channels):
    service = _service(channels)
    try:
        for name in ('a', 'b'):
            channel = channels[name]
            task = _Task(binding=channel['binding_id'],
                         epoch=channel['binding_epoch'], chat_id=channel['pin'])
            assert service._check_production_task(task) == ''
    finally:
        service.close()


def test_production_task_check_refuses_spoofed_and_stale(channels):
    service = _service(channels)
    channel_a, channel_b = channels['a'], channels['b']
    try:
        spoofed = _Task(binding=channel_b['binding_id'],
                        epoch=channel_b['binding_epoch'], chat_id=PIN_A)
        assert service._check_production_task(spoofed) == 'pin_mismatch'
        stale = _Task(binding=channel_a['binding_id'],
                      epoch=channel_a['binding_epoch'] + 5, chat_id=PIN_A)
        assert service._check_production_task(stale) == 'epoch_stale'
        unknown = _Task(binding='c' * 32, epoch=1, chat_id=PIN_A)
        assert service._check_production_task(unknown) == 'channel_missing'
    finally:
        service.close()


def test_single_channel_still_uses_the_config_binding(tmp_path):
    """No isolated flag: the original one-channel rule is unchanged."""
    from cli_dispatcher.desktop_service import DesktopService
    from cli_dispatcher.native_channel import _write_epoch, commit_recreation

    source = tmp_path / 'source'
    source.mkdir()
    (source / 'config.json').write_text(json.dumps(dict(
        extension_id='a' * 32, pin=PIN_A, inbox=str(source / 'unused.sqlite3'))),
        encoding='utf-8')
    root = tmp_path / 'channel'
    root.mkdir()
    created = commit_recreation(source / 'config.json', root, binding_id='d' * 32)
    config = json.loads((root / 'config.json').read_text(encoding='utf-8'))
    config['inbox'] = str(root / 'experimental-inbox.sqlite3')
    (root / 'config.json').write_text(json.dumps(config), encoding='utf-8')
    _write_epoch(root, dict(epoch=config['binding_epoch'], binding_id=config['binding_id'],
                            pin=PIN_A, retired=[]))
    service = DesktopService(root / 'state', [], lambda *_: pytest.fail('provider'),
                             '', is_fixture=False, chrome_session_id=PIN_A,
                             extension_config_dir=root)
    try:
        assert service._check_production_task(_Task(
            binding=created['binding_id'], epoch=created['epoch'], chat_id=PIN_A)) == ''
        assert service._check_production_task(_Task(
            binding='e' * 32, epoch=created['epoch'], chat_id=PIN_A)) == 'binding_mismatch'
    finally:
        service.close()
