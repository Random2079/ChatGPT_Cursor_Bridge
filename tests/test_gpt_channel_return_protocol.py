"""MULTICHAT.05.2 — independent return prepare/commit/ack per isolated channel."""
from __future__ import annotations

import json

import pytest

from tests.test_gpt_channel_receive import PIN_A, PIN_B, _hello, _host
from tests.test_gpt_channel_return import (
    SECRET_A,
    SECRET_B,
    _offer_blob,
    _poll,
    _queue_items,
    _run_two_results,
    return_rig,
)
from tests.test_gpt_return_protocol import PIN, native


def _source(hello, pin, document, channel):
    return dict(
        chat_id=pin, document_id=document, lease=hello['lease'],
        binding_id=channel['binding_id'], binding_epoch=channel['binding_epoch'],
    )


def _step(env, source, offer, kind, **extra):
    message = dict(source, kind=kind, **{
        key: offer[key] for key in ('item_id', 'binding_id', 'grant', 'payload_sha256')
    })
    message.update(extra)
    return _host(env.config, message)


def _item(svc, text):
    return next(item for item in _queue_items(svc) if item.get('text') == text)


def test_two_simultaneous_offers_do_not_displace_each_other(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    assert offer_a and offer_b
    assert offer_a['grant'] != offer_b['grant']
    assert SECRET_A in offer_a['payload'] and SECRET_B not in offer_a['payload']
    assert SECRET_B in offer_b['payload'] and SECRET_A not in offer_b['payload']
    again_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    assert again_a['grant'] == offer_a['grant']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    prepared = _step(env, source_a, offer_a, 'return_prepare')
    assert prepared.get('prepared') is True, prepared
    assert SECRET_B not in _offer_blob(prepared)
    assert offer_b['item_id'] not in _offer_blob(prepared)


def test_prepare_refuses_foreign_text_and_grant(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    stolen = _step(env, source_a, offer_b, 'return_prepare')
    assert stolen.get('ok') is False
    blob = _offer_blob(stolen)
    assert SECRET_A not in blob and SECRET_B not in blob
    mixed = _step(env, source_a, dict(offer_a, grant=offer_b['grant']), 'return_prepare')
    assert mixed.get('ok') is False
    assert SECRET_B not in _offer_blob(mixed)
    assert _item(svc, SECRET_A)['status'] == 'pending'
    assert _item(svc, SECRET_B)['status'] == 'pending'


def test_reverse_ack_order_and_cross_commit_ack(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    assert _step(env, source_b, offer_b, 'return_prepare')['prepared']
    cross_commit = _step(env, source_a, offer_b, 'return_commit')
    assert cross_commit.get('ok') is False
    assert SECRET_B not in _offer_blob(cross_commit)
    assert _step(env, source_b, offer_b, 'return_commit')['committed']
    cross_ack = _step(env, source_a, offer_b, 'return_ack', outcome='sent', turn_id='turn-b')
    assert cross_ack.get('ok') is False
    assert _item(svc, SECRET_B)['status'] == 'sending'
    assert _step(env, source_b, offer_b, 'return_ack', outcome='sent', turn_id='turn-b')['recorded']
    assert _item(svc, SECRET_B)['status'] == 'sent'
    assert _item(svc, SECRET_A)['status'] == 'pending'
    assert _step(env, source_a, offer_a, 'return_prepare')['prepared']
    assert _step(env, source_a, offer_a, 'return_commit')['committed']
    assert _step(env, source_a, offer_a, 'return_ack', outcome='sent', turn_id='turn-a')['recorded']
    assert _item(svc, SECRET_A)['status'] == 'sent'


def test_repeat_ack_does_not_finish_the_other_attempt(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    for source, offer, turn in ((source_a, offer_a, 'turn-a'), (source_b, offer_b, 'turn-b')):
        assert _step(env, source, offer, 'return_prepare')['prepared']
        assert _step(env, source, offer, 'return_commit')['committed']
    assert _step(env, source_a, offer_a, 'return_ack', outcome='sent', turn_id='turn-a')['recorded']
    repeat = _step(env, source_a, offer_a, 'return_ack', outcome='sent', turn_id='turn-a')
    assert repeat.get('ok') is True
    late_on_b = _step(env, source_b, offer_a, 'return_ack', outcome='sent', turn_id='turn-a')
    assert late_on_b.get('ok') is False
    assert _item(svc, SECRET_A)['status'] == 'sent'
    assert _item(svc, SECRET_B)['status'] == 'sending'
    assert _step(env, source_b, offer_b, 'return_ack', outcome='sent', turn_id='turn-b')['recorded']


def test_lost_ack_keeps_uncertain_without_resend(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    assert _step(env, source_a, offer_a, 'return_prepare')['prepared']
    assert _step(env, source_a, offer_a, 'return_commit')['committed']
    svc.close()
    restored = return_rig['start']()
    item_a = _item(restored, SECRET_A)
    assert item_a['status'] == 'uncertain'
    poll_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)
    assert poll_a.get('ok') is True
    assert not poll_a.get('offer')
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    assert offer_b and SECRET_B in offer_b['payload']
    assert _step(env, source_b, offer_b, 'return_prepare')['prepared']
    assert _step(env, source_b, offer_b, 'return_commit')['committed']
    assert _step(env, source_b, offer_b, 'return_ack', outcome='sent', turn_id='turn-b')['recorded']
    assert _item(restored, SECRET_B)['status'] == 'sent'
    assert _item(restored, SECRET_A)['status'] == 'uncertain'


def test_stale_grant_and_revoked_document_do_not_send(return_rig):
    env = return_rig['env']
    hello_a, hello_b = env.connect()
    svc = return_rig['start']()
    _run_two_results(env, svc, hello_a, hello_b)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    env.registry.detach_document(env.channel_a['binding_id'])
    stale = _step(env, source_a, offer_a, 'return_prepare')
    assert stale.get('ok') is False
    assert SECRET_A not in _offer_blob(stale)
    assert _item(svc, SECRET_A)['status'] == 'pending'
    hello_a = _host(env.config, _hello(PIN_A, 'docA2', 11))
    assert hello_a['ok'] is True
    env.channel_a = env.registry.get(env.channel_a['binding_id'])
    source_new = _source(hello_a, PIN_A, 'docA2', env.channel_a)
    old_grant = _step(env, source_new, offer_a, 'return_prepare')
    assert old_grant.get('ok') is False
    offer_new = _poll(env, hello_a, PIN_A, 'docA2', env.channel_a)['offer']
    assert offer_new and offer_new['grant'] != offer_a['grant']
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    assert _step(env, source_b, offer_b, 'return_prepare')['prepared']
    assert _step(env, source_b, offer_b, 'return_commit')['committed']
    assert _step(env, source_b, offer_b, 'return_ack', outcome='sent', turn_id='turn-b')['recorded']
    assert _item(svc, SECRET_B)['status'] == 'sent'
    assert _item(svc, SECRET_A)['status'] == 'pending'


def test_single_channel_prepare_commit_ack_still_works(tmp_path):
    from cli_dispatcher import gpt_return_auth
    from cli_dispatcher.gpt_return import GptReturnQueue
    from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint
    from experiments.chrome_handoff.native_store import NativeStore

    gpt_return_auth.reset_process_state()
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'inbox.sqlite3'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32, binding_id='original',
                                      inbox=str(inbox))), encoding='utf-8')
    NativeStore(inbox, PIN)
    hello = dict(kind='hello', chat_id=PIN, document_id='doc-one')
    source = dict(chat_id=PIN, document_id=hello['document_id'], lease=native(config, hello)['lease'])
    queue = GptReturnQueue(tmp_path / 'return')
    queue.expect(project_id='test', chat_id='executor', task_id='task-1', gpt_binding='original')
    item = queue.match_answer('executor', 'offline answer')
    protocol = GptReturnProtocol(queue, config)
    gpt_return_auth.arm_on()
    try:
        with extension_return_endpoint(protocol):
            offer = native(config, dict(source, kind='return_poll', insert_guard=True))['offer']
            commit = dict(source, kind='return_commit', **{
                key: offer[key] for key in ('item_id', 'binding_id', 'grant', 'payload_sha256')})
            assert native(config, dict(commit, kind='return_prepare'))['prepared']
            assert native(config, commit)['committed']
            ack = dict(commit, kind='return_ack', outcome='sent', turn_id='single-turn')
            assert native(config, ack)['recorded']
        saved = queue.snapshot()['items'][0]
        assert saved['item_id'] == item['item_id'] and saved['status'] == 'sent'
    finally:
        gpt_return_auth.reset_process_state()
