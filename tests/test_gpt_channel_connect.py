"""MULTICHAT.06.2-A — explicit isolated connect registers a channel; hello still cannot."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
from tests.test_gpt_channel_hello import (
    PIN_A, PIN_B, PIN_UNKNOWN, IsolatedRig, _hello, _host,
)

HOST = Path(__file__).resolve().parents[1] / 'experiments' / 'chrome_handoff' / 'native_host.py'


@pytest.fixture
def rig(tmp_path):
    env = IsolatedRig(tmp_path)
    try:
        yield env
    finally:
        env.close()


def _channels(rig) -> list[dict]:
    return GptChannelRegistry(rig.root / 'gpt-channels.json').list_channels()


def test_arbitrary_hello_still_cannot_create_unknown_channel(rig):
    refused = _host(rig.config, _hello(PIN_UNKNOWN, 'docC', 33))
    assert refused['ok'] is False
    assert refused['error'] in ('channel_missing', 'pin_mismatch')
    assert {row['pin'] for row in _channels(rig)} == {PIN_A, PIN_B}


def test_connect_channel_registers_new_pin_without_granting_lease(rig):
    reply = _host(rig.config, dict(kind='connect_channel', chat_id=PIN_UNKNOWN))
    assert reply['ok'] is True
    assert reply['pin'] == PIN_UNKNOWN
    assert isinstance(reply['binding_id'], str) and reply['binding_id']
    assert 'lease' not in reply
    listed = {row['pin']: row for row in _channels(rig)}
    assert PIN_UNKNOWN in listed
    assert listed[PIN_A]['binding_id'] == rig.channel_a['binding_id']
    assert listed[PIN_B]['binding_id'] == rig.channel_b['binding_id']
    hello = _host(rig.config, _hello(PIN_UNKNOWN, 'docC', 33))
    assert hello['ok'] is True
    assert hello['binding_id'] == reply['binding_id']


def test_reconnect_same_pin_keeps_binding_and_settings(rig):
    GptChannelRegistry(rig.root / 'gpt-channels.json').set_automation(
        rig.channel_a['binding_id'], auto_send=True, auto_return=True)
    before = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_a['binding_id'])
    first = _host(rig.config, dict(kind='connect_channel', chat_id=PIN_A))
    again = _host(rig.config, dict(kind='connect_channel', chat_id=PIN_A))
    assert first['ok'] is True and again['ok'] is True
    assert first['binding_id'] == again['binding_id'] == rig.channel_a['binding_id']
    listed = [row for row in _channels(rig) if row['pin'] == PIN_A]
    assert len(listed) == 1
    kept = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_a['binding_id'])
    assert kept['auto_send'] == 'on'
    assert kept['auto_return'] == 'on'
    assert kept['binding_epoch'] == before['binding_epoch']
    assert len(kept.get('history') or []) >= len(before.get('history') or [])


def test_connect_b_preserves_a_settings(rig):
    GptChannelRegistry(rig.root / 'gpt-channels.json').set_automation(
        rig.channel_a['binding_id'], auto_send=True, auto_return=False, channel_stopped=False)
    connected = _host(rig.config, dict(kind='connect_channel', chat_id=PIN_B))
    assert connected['ok'] is True
    kept_a = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_a['binding_id'])
    assert kept_a['auto_send'] == 'on'
    assert kept_a['auto_return'] == 'disarmed'
    assert kept_a['channel_stopped'] is False


def test_disconnect_releases_document_without_deleting_history(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    stopped = _host(rig.config, dict(
        kind='stop', chat_id=PIN_A, document_id='docA', lease=hello_a['lease'],
        binding_id=rig.channel_a['binding_id'],
        binding_epoch=rig.channel_a['binding_epoch']))
    assert stopped['ok'] is True
    kept_a = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_a['binding_id'])
    assert kept_a['state'] == 'waiting_document'
    assert kept_a['pin'] == PIN_A
    assert kept_a.get('history')
    rig.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])
    again = _host(rig.config, dict(kind='connect_channel', chat_id=PIN_A))
    assert again['ok'] is True
    assert again['binding_id'] == rig.channel_a['binding_id']
    listed = [row for row in _channels(rig) if row['pin'] == PIN_A]
    assert len(listed) == 1


def test_connect_channel_refuses_unconfirmed_identity_and_missing_generation(rig, tmp_path):
    bad = _host(rig.config, dict(kind='connect_channel', chat_id=''))
    assert bad['ok'] is False
    assert bad['error'] in ('pin_mismatch', 'pin_invalid')
    missing = _host(rig.config, dict(kind='connect_channel'))
    assert missing['ok'] is False
    rig.stop_holder()
    stale = _host(rig.config, dict(kind='connect_channel', chat_id=PIN_UNKNOWN))
    assert stale['ok'] is False
    assert stale['error'] in ('generation_missing', 'generation_unavailable')
    assert PIN_UNKNOWN not in {row['pin'] for row in _channels(rig)}


def test_connect_channel_refused_without_isolated_flag(tmp_path):
    env = IsolatedRig(tmp_path, isolated=False)
    try:
        refused = _host(env.config, dict(kind='connect_channel', chat_id=PIN_UNKNOWN))
        assert refused['ok'] is False
        listed = json.loads((env.root / 'gpt-channels.json').read_text(encoding='utf-8'))
        pins = {row['pin'] for row in listed.get('channels', [])}
        assert PIN_UNKNOWN not in pins
        hello = _host(env.config, _hello(PIN_A, 'docA', 11))
        assert hello['ok'] is True
        assert 'binding_epoch' not in hello
    finally:
        env.close()


def test_hello_after_disconnect_needs_explicit_connect_if_channel_disconnected(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    assert hello_a['ok'] is True
    GptChannelRegistry(rig.root / 'gpt-channels.json').disconnect(rig.channel_a['binding_id'])
    refused = _host(rig.config, _hello(PIN_A, 'docA', 11))
    assert refused['ok'] is False
    connected = _host(rig.config, dict(kind='connect_channel', chat_id=PIN_A))
    assert connected['ok'] is True
    assert connected['binding_id'] == rig.channel_a['binding_id']
    revived = _host(rig.config, _hello(PIN_A, 'docA', 11))
    assert revived['ok'] is True
    listed = [row for row in _channels(rig) if row['pin'] == PIN_A]
    assert len(listed) == 1
    with pytest.raises(ChannelRegistryError, match='owner_missing|lease_stale|document'):
        if hello_a.get('lease'):
            rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
