"""MULTICHAT.06.1 — isolated native mode query, stop and lease refresh."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
from tests.test_gpt_channel_hello import (
    EXTENSION, PIN_A, PIN_B, IsolatedRig, _hello, _host,
)

HOST = Path(__file__).resolve().parents[1] / 'experiments' / 'chrome_handoff' / 'native_host.py'


@pytest.fixture
def rig(tmp_path):
    env = IsolatedRig(tmp_path)
    try:
        yield env
    finally:
        env.close()


def test_channel_registry_reports_single_without_flag(tmp_path):
    env = IsolatedRig(tmp_path, isolated=False)
    try:
        reply = _host(env.config, dict(kind='channel_registry'))
        assert reply['ok'] is True
        assert reply['mode'] == 'single'
        hello = _host(env.config, _hello(PIN_A, 'docA', 11))
        assert hello['ok'] is True
        assert 'binding_epoch' not in hello
    finally:
        env.close()


def test_channel_registry_reports_isolated(rig):
    reply = _host(rig.config, dict(kind='channel_registry'))
    assert reply == dict(ok=True, mode='isolated')


def test_isolated_stop_releases_only_that_channel(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    stopped = _host(rig.config, dict(
        kind='stop', chat_id=PIN_A, document_id='docA', lease=hello_a['lease'],
        binding_id=rig.channel_a['binding_id'],
        binding_epoch=rig.channel_a['binding_epoch']))
    assert stopped['ok'] is True
    with pytest.raises(ChannelRegistryError, match='owner_missing|lease_stale'):
        rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
    rig.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])
    kept_b = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_b['binding_id'])
    assert kept_b['state'] == 'connected'


def test_isolated_stop_stale_lease_does_not_drop_live_owner(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    refused = _host(rig.config, dict(
        kind='stop', chat_id=PIN_A, document_id='docA', lease='f' * 64,
        binding_id=rig.channel_a['binding_id']))
    assert refused['ok'] is False
    assert refused['error'] == 'lease_stale'
    rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])


def test_isolated_hello_refreshes_lease_without_touching_peer(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    renewed = _host(rig.config, _hello(
        PIN_A, 'docA', 11, binding_id=rig.channel_a['binding_id'],
        binding_epoch=rig.channel_a['binding_epoch']))
    assert renewed['ok'] is True
    assert renewed['lease'] != hello_a['lease']
    with pytest.raises(ChannelRegistryError, match='lease_stale'):
        rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
    rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=renewed['lease'])
    rig.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])


def test_default_stop_still_uses_single_source(tmp_path):
    env = IsolatedRig(tmp_path, isolated=False)
    try:
        hello = _host(env.config, _hello(PIN_A, 'docA', 11))
        assert hello['ok'] is True
        stopped = _host(env.config, dict(
            kind='stop', chat_id=PIN_A, document_id='docA', lease=hello['lease']))
        assert stopped['ok'] is True
        again = _host(env.config, dict(
            kind='stop', chat_id=PIN_A, document_id='docA', lease=hello['lease']))
        assert again['ok'] is False
    finally:
        env.close()


def test_isolated_observe_releases_spa_owner_without_claiming_neighbor(rig):
    hello_a = _host(rig.config, _hello(PIN_A, 'docA', 11))
    hello_b = _host(rig.config, _hello(PIN_B, 'docB', 22))
    observed = _host(rig.config, dict(
        kind='observe_document', chat_id=PIN_B, document_id='docA', tab_id=11))
    assert observed['ok'] is True
    with pytest.raises(ChannelRegistryError, match='owner_missing|document_mismatch|lease_stale'):
        rig.verify(rig.channel_a, pin=PIN_A, document_id='docA', lease=hello_a['lease'])
    rig.verify(rig.channel_b, pin=PIN_B, document_id='docB', lease=hello_b['lease'])
    claimed = GptChannelRegistry(rig.root / 'gpt-channels.json').get(rig.channel_b['binding_id'])
    assert claimed['document']['document_id'] == 'docB'
