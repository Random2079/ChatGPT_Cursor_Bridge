"""MULTICHAT.05.3 — isolated outgoing attachment chunks stay on the originating channel."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from cli_dispatcher import gpt_channel_auth, gpt_return_auth
from cli_dispatcher.gpt_return import GptReturnService
from cli_dispatcher import return_attachments as ra
from tests.test_gpt_channel_receive import PIN_A, PIN_B, IsolatedRig, _hello, _host
from tests.test_gpt_channel_return import _offer_blob, _poll

PNG_A = b'\x89PNG\r\n\x1a\n' + b'A' * (70 * 1024)
PNG_B = b'\x89PNG\r\n\x1a\n' + b'B' * (70 * 1024)
SHA_A = hashlib.sha256(PNG_A).hexdigest()
SHA_B = hashlib.sha256(PNG_B).hexdigest()


def _png(path: Path, payload: bytes) -> Path:
    path.write_bytes(payload)
    return path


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


def _chunk(env, source, offer, index, *, attachment=0):
    return _step(env, source, offer, 'return_chunk', attachment=attachment, index=index)


def _assemble(env, source, offer):
    parts = offer['attachments'][0]['parts']
    raw = b''
    for index in range(parts):
        reply = _chunk(env, source, offer, index)
        assert reply.get('ok') is True, reply
        raw += base64.b64decode(reply['data'])
    return raw


@pytest.fixture
def attach_rig(tmp_path):
    gpt_return_auth.reset_process_state()
    gpt_channel_auth.reset_process_state()
    channel_root = tmp_path / 'channel'
    channel_root.mkdir()
    env = IsolatedRig(channel_root)
    file_a = _png(tmp_path / 'alpha.png', PNG_A)
    file_b = _png(tmp_path / 'beta.png', PNG_B)
    att_a = ra.load_attachment(file_a)
    att_b = ra.load_attachment(file_b)
    services = []

    def start():
        service = GptReturnService(tmp_path / 'return', extension_config=env.config)
        services.append(service)
        gpt_return_auth.arm_on()
        env.arm_channels()
        service.poll()
        return service

    try:
        yield dict(env=env, start=start, att_a=att_a, att_b=att_b, file_a=file_a, file_b=file_b)
    finally:
        for service in reversed(services):
            service.close()
        env.close()
        gpt_return_auth.reset_process_state()
        gpt_channel_auth.reset_process_state()


def _queue_two(rig, service):
    env = rig['env']
    service.queue.record_completed_answer(
        project_id='p', chat_id='alpha', task_id='task-a', alias='Alpha',
        gpt_binding=env.channel_a['binding_id'], binding_epoch=env.channel_a['binding_epoch'],
        text='alpha-ready', attachments=[rig['att_a']])
    service.queue.record_completed_answer(
        project_id='p', chat_id='beta', task_id='task-b', alias='Beta',
        gpt_binding=env.channel_b['binding_id'], binding_epoch=env.channel_b['binding_epoch'],
        text='beta-ready', attachments=[rig['att_b']])


def test_two_offers_expose_only_own_attachment_metadata(attach_rig):
    env = attach_rig['env']
    hello_a, hello_b = env.connect()
    service = attach_rig['start']()
    _queue_two(attach_rig, service)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    blob_a, blob_b = _offer_blob(offer_a), _offer_blob(offer_b)
    assert offer_a['attachments'][0]['sha256'] == SHA_A
    assert offer_b['attachments'][0]['sha256'] == SHA_B
    assert SHA_B not in blob_a and SHA_A not in blob_b
    assert str(attach_rig['file_a']) not in blob_a and str(attach_rig['file_b']) not in blob_b
    assert 'attachment_paths' not in blob_a and 'attachment_paths' not in blob_b
    again_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    assert again_a['grant'] == offer_a['grant']
    assert again_a['attachments'][0]['sha256'] == SHA_A


def test_cross_chunk_requests_do_not_return_foreign_bytes(attach_rig):
    env = attach_rig['env']
    hello_a, hello_b = env.connect()
    service = attach_rig['start']()
    _queue_two(attach_rig, service)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    stolen = _chunk(env, source_a, offer_b, 0)
    mixed = _step(env, source_a, dict(offer_a, grant=offer_b['grant']), 'return_chunk',
                  attachment=0, index=0)
    swapped_item = _step(env, source_a, dict(offer_a, item_id=offer_b['item_id']),
                         'return_chunk', attachment=0, index=0)
    for reply in (stolen, mixed, swapped_item):
        assert reply.get('ok') is False
        blob = _offer_blob(reply)
        assert 'data' not in reply
        assert SHA_A not in blob and SHA_B not in blob
        assert base64.b64encode(PNG_A[:24]).decode('ascii') not in blob
        assert base64.b64encode(PNG_B[:24]).decode('ascii') not in blob
    own = _chunk(env, source_a, offer_a, 0)
    assert own.get('ok') is True
    assert base64.b64decode(own['data']).startswith(b'\x89PNG')
    assert b'B' * 16 not in base64.b64decode(own['data'])
    assert _chunk(env, source_b, offer_b, 0)['ok'] is True


def test_parallel_chunk_transfers_keep_file_integrity(attach_rig):
    env = attach_rig['env']
    hello_a, hello_b = env.connect()
    service = attach_rig['start']()
    _queue_two(attach_rig, service)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    assert offer_a['attachments'][0]['parts'] >= 2
    first_a = _chunk(env, source_a, offer_a, 0)
    first_b = _chunk(env, source_b, offer_b, 0)
    repeat_a = _chunk(env, source_a, offer_a, 0)
    assert first_a['data'] == repeat_a['data']
    rest_a = b''.join(
        base64.b64decode(_chunk(env, source_a, offer_a, index)['data'])
        for index in range(1, offer_a['attachments'][0]['parts']))
    rest_b = b''.join(
        base64.b64decode(_chunk(env, source_b, offer_b, index)['data'])
        for index in range(1, offer_b['attachments'][0]['parts']))
    assembled_a = base64.b64decode(first_a['data']) + rest_a
    assembled_b = base64.b64decode(first_b['data']) + rest_b
    assert assembled_a == PNG_A and hashlib.sha256(assembled_a).hexdigest() == SHA_A
    assert assembled_b == PNG_B and hashlib.sha256(assembled_b).hexdigest() == SHA_B
    foreign_repeat = _chunk(env, source_b, offer_a, 0)
    assert foreign_repeat.get('ok') is False
    assert 'data' not in foreign_repeat


def test_prepared_neighbor_poll_does_not_cancel_the_other_transfer(attach_rig):
    env = attach_rig['env']
    hello_a, hello_b = env.connect()
    service = attach_rig['start']()
    _queue_two(attach_rig, service)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    assert _step(env, source_a, offer_a, 'return_prepare')['prepared']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    assert offer_b and offer_b['attachments'][0]['sha256'] == SHA_B
    assert _chunk(env, source_a, offer_a, 0)['ok'] is True
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    assert _step(env, source_b, offer_b, 'return_prepare')['prepared']
    fail_a = _step(env, source_a, offer_a, 'return_fail', reason='preflight_send_button_missing')
    assert fail_a.get('ok') is True
    assert _chunk(env, source_b, offer_b, 0)['ok'] is True
    items = {item['gpt_binding']: item for item in service.queue.snapshot()['items']}
    assert items[env.channel_b['binding_id']]['status'] in (
        'pending', 'held_draft', 'held_streaming', 'held_pin', 'held_busy', 'not_attempted')


def test_revoked_document_stops_old_owner_chunks_only(attach_rig):
    env = attach_rig['env']
    hello_a, hello_b = env.connect()
    service = attach_rig['start']()
    _queue_two(attach_rig, service)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    env.registry.detach_document(env.channel_a['binding_id'])
    stale = _chunk(env, source_a, offer_a, 0)
    assert stale.get('ok') is False
    assert 'data' not in stale
    hello_a = _host(env.config, _hello(PIN_A, 'docA2', 11))
    assert hello_a['ok'] is True
    env.channel_a = env.registry.get(env.channel_a['binding_id'])
    source_new = _source(hello_a, PIN_A, 'docA2', env.channel_a)
    old_grant = _chunk(env, source_new, offer_a, 0)
    assert old_grant.get('ok') is False
    offer_new = _poll(env, hello_a, PIN_A, 'docA2', env.channel_a)['offer']
    assert offer_new and offer_new['grant'] != offer_a['grant']
    assert offer_new['attachments'][0]['sha256'] == SHA_A
    assert _chunk(env, source_b, offer_b, 0)['ok'] is True
    assembled = _assemble(env, source_new, offer_new)
    assert assembled == PNG_A


def test_missing_file_cancels_only_the_originating_transfer(attach_rig):
    env = attach_rig['env']
    hello_a, hello_b = env.connect()
    service = attach_rig['start']()
    _queue_two(attach_rig, service)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    assert _step(env, source_a, offer_a, 'return_prepare')['prepared']
    assert _step(env, source_b, offer_b, 'return_prepare')['prepared']
    attach_rig['file_a'].unlink()
    missing = _chunk(env, source_a, offer_a, 0)
    assert missing.get('ok') is False
    assert missing.get('error') == 'return_chunk_file_missing'
    assert 'data' not in missing
    assert _chunk(env, source_b, offer_b, 0)['ok'] is True
    items = {item['gpt_binding']: item for item in service.queue.snapshot()['items']}
    assert items[env.channel_a['binding_id']]['detail'] == 'return_chunk_file_missing'
    assert items[env.channel_b['binding_id']].get('detail') != 'return_chunk_file_missing'


def test_restart_invalidates_old_grants_and_restores_own_files(attach_rig):
    env = attach_rig['env']
    hello_a, hello_b = env.connect()
    service = attach_rig['start']()
    _queue_two(attach_rig, service)
    offer_a = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    source_a = _source(hello_a, PIN_A, 'docA', env.channel_a)
    assert _chunk(env, source_a, offer_a, 0)['ok'] is True
    service.close()
    restored = attach_rig['start']()
    stale_a = _chunk(env, source_a, offer_a, 1)
    assert stale_a.get('ok') is False
    assert 'data' not in stale_a
    offer_a2 = _poll(env, hello_a, PIN_A, 'docA', env.channel_a)['offer']
    offer_b2 = _poll(env, hello_b, PIN_B, 'docB', env.channel_b)['offer']
    assert offer_a2['grant'] != offer_a['grant']
    assert offer_b2['attachments'][0]['sha256'] == SHA_B
    source_b = _source(hello_b, PIN_B, 'docB', env.channel_b)
    assert _assemble(env, source_a, offer_a2) == PNG_A
    assert _assemble(env, source_b, offer_b2) == PNG_B
    assert restored.queue.snapshot()['items']


def test_single_channel_chunks_still_serve_the_live_grant(tmp_path):
    from cli_dispatcher.gpt_return import GptReturnQueue
    from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint
    from experiments.chrome_handoff.native_store import NativeStore
    from tests.test_gpt_return_protocol import PIN, native

    gpt_return_auth.reset_process_state()
    config = tmp_path / 'config.json'
    inbox = tmp_path / 'inbox.sqlite3'
    config.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32, binding_id='original',
                                      inbox=str(inbox))), encoding='utf-8')
    NativeStore(inbox, PIN)
    hello = dict(kind='hello', chat_id=PIN, document_id='doc-one')
    source = dict(chat_id=PIN, document_id=hello['document_id'], lease=native(config, hello)['lease'])
    png = _png(tmp_path / 'single.png', PNG_A)
    queue = GptReturnQueue(tmp_path / 'return', extension=True)
    queue.record_completed_answer(
        project_id='test', chat_id='executor', task_id='task-1', alias='Codex',
        gpt_binding='original', text='single', attachments=[ra.load_attachment(png)])
    protocol = GptReturnProtocol(queue, config)
    gpt_return_auth.arm_on()
    try:
        with extension_return_endpoint(protocol):
            offer = native(config, dict(source, kind='return_poll', insert_guard=True))['offer']
            chunk = dict(source, kind='return_chunk', attachment=0, index=0, **{
                key: offer[key] for key in ('item_id', 'binding_id', 'grant', 'payload_sha256')})
            reply = native(config, chunk)
            assert reply['ok'] is True
            assert base64.b64decode(reply['data'])[:8] == b'\x89PNG\r\n\x1a\n'
            assert offer['attachments'][0]['sha256'] == SHA_A
    finally:
        gpt_return_auth.reset_process_state()
