"""B-IMG.7.1: the relay serves attachment chunks, bound to the live grant."""
from __future__ import annotations

import hashlib
import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher import gpt_return_auth
from cli_dispatcher import return_attachments as ra
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint
from experiments.chrome_handoff import native_host

EXTENSION = 'onmcilbboaceckohhpdkmhjlhndcdjea'
ORIGIN = 'chrome-extension://' + EXTENSION + '/'
PIN = '0000c023-0000-4000-8000-00000000c023'


def frame(message) -> bytes:
    import struct
    data = json.dumps(message).encode()
    return struct.pack('<I', len(data)) + data


def native(config_path: Path, message: dict) -> dict:
    output = io.BytesIO()
    native_host.serve(json.loads(config_path.read_text()), ORIGIN, io.BytesIO(frame(message)),
                      output, config_path)
    output.seek(0)
    return native_host.read_message(output)


def big_png(tmp_path: Path, size: int) -> Path:
    p = tmp_path / 'shot.png'
    p.write_bytes(b'\x89PNG\r\n\x1a\n' + b'\xa5' * (size - 8))
    return p


@pytest.fixture
def rig(tmp_path):
    gpt_return_auth.reset_process_state()
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(extension_id=EXTENSION, pin=PIN, binding_id='b1',
                                      inbox=str(tmp_path / 'inbox.sqlite3'))))
    hello = dict(kind='hello', chat_id=PIN, document_id='doc-one')
    source = dict(chat_id=PIN, document_id=hello['document_id'],
                  lease=native(config, hello)['lease'])

    queue = GptReturnQueue(tmp_path / 'return', extension=True)
    png = big_png(tmp_path, 200 * 1024)
    att = ra.load_attachment(png)
    queue.record_completed_answer(
        project_id='p', chat_id='executor', task_id='task-1', alias='Codex',
        gpt_binding='b1', text='готово', attachments=[att])
    clock = SimpleNamespace(now=100.0)
    protocol = GptReturnProtocol(queue, config, clock=lambda: clock.now)
    try:
        with extension_return_endpoint(protocol) as check_relay:
            yield SimpleNamespace(config=config, source=source, queue=queue, clock=clock,
                                  protocol=protocol, att=att, tmp=tmp_path)
    finally:
        gpt_return_auth.reset_process_state()


def poll(rig):
    return native(rig.config, dict(rig.source, kind='return_poll', insert_guard=True))


def offer_request(rig, offer, kind, **fields):
    return native(rig.config, dict(rig.source, kind=kind, **{
        key: offer[key] for key in ('item_id', 'binding_id', 'grant', 'payload_sha256')
    }, **fields))


def test_chunk_progress_extends_offer_but_idle_expiry_is_terminal(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    for index in range(offer['attachments'][0]['parts']):
        rig.clock.now += 20
        assert offer_request(rig, offer, 'return_chunk', attachment=0, index=index)['ok']
    rig.clock.now += 31
    rig.protocol.reconcile()
    row, = rig.queue.snapshot()['items']
    assert row['detail'] == 'return_attachment_offer_expired'
    assert row['status'] == 'not_attempted' and row['attachments'] == offer['attachments']


def test_chunks_cannot_extend_past_total_deadline(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    for _ in range(14):
        rig.clock.now += 20
        assert offer_request(rig, offer, 'return_chunk', attachment=0, index=0)['ok']
    rig.clock.now += 20
    assert offer_request(rig, offer, 'return_chunk', attachment=0, index=0)['error'] == 'return_grant_expired'


def test_slow_attachment_reaches_commit_only_once(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    for index in range(offer['attachments'][0]['parts']):
        rig.clock.now += 20
        assert offer_request(rig, offer, 'return_chunk', attachment=0, index=index)['ok']
    assert offer_request(rig, offer, 'return_commit')['committed']
    assert not offer_request(rig, offer, 'return_commit').get('committed')


def test_invalid_chunk_cannot_renew_offer(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    rig.clock.now += 29
    assert offer_request(rig, offer, 'return_chunk', attachment=0, index=-1)['error'] == 'invalid_return_chunk'
    rig.clock.now += 1
    assert offer_request(rig, offer, 'return_chunk', attachment=0, index=0)['error'] == 'return_grant_expired'


def test_chunk_stop_revokes_old_grant_even_after_rearm(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    assert offer_request(rig, offer, 'return_chunk', attachment=0, index=0)['ok']
    gpt_return_auth.stop()
    assert offer_request(rig, offer, 'return_chunk', attachment=0, index=1)['error'] == 'return_disarmed'
    failure = offer_request(rig, offer, 'return_fail', reason='preflight_send_button_missing')
    assert failure['recorded'] and not failure.get('deferred')
    gpt_return_auth.arm_on()
    assert not offer_request(rig, offer, 'return_chunk', attachment=0, index=1)['ok']
    assert poll(rig)['offer'] is None


def test_stop_can_revoke_while_attachment_read_is_in_progress(rig, monkeypatch):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    attachment_path = Path(rig.att.path)
    stat = Path.stat
    stopped = threading.Event()
    completed_during_read = []

    def stop():
        gpt_return_auth.stop()
        stopped.set()

    def stat_with_stop(path, *args, **kwargs):
        if path == attachment_path:
            threading.Thread(target=stop, daemon=True).start()
            completed_during_read.append(stopped.wait(1))
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'stat', stat_with_stop)
    reply = offer_request(rig, offer, 'return_chunk', attachment=0, index=0)
    assert stopped.wait(1) and completed_during_read == [True]
    assert reply['error'] == 'return_disarmed' and 'data' not in reply


def test_attachment_read_failure_keeps_original_reason_and_unblocks_next(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    Path(rig.att.path).unlink()
    assert offer_request(rig, offer, 'return_chunk', attachment=0, index=0)['error'] == 'return_chunk_file_missing'
    offer_request(rig, offer, 'return_fail', reason='insert_attachment_chunk_failed')
    next_item = rig.queue.record_completed_answer(project_id='p', chat_id='executor', task_id='task-2',
                                                 alias='Codex', gpt_binding='b1', text='second result')
    assert poll(rig)['offer']['item_id'] == next_item['item_id']
    first = rig.queue.snapshot()['items'][0]
    assert (first['status'], first['detail'], first['text'], first['attachments']) == (
        'not_attempted', 'return_chunk_file_missing', 'готово', offer['attachments'])


def test_deferred_retry_is_bounded_across_offers(rig):
    gpt_return_auth.arm_on()
    next_item = rig.queue.record_completed_answer(project_id='p', chat_id='executor', task_id='task-2',
                                                 alias='Codex', gpt_binding='b1', text='second result')
    for deferred in (True, True, False):
        offer = poll(rig)['offer']
        assert offer['item_id'] != next_item['item_id']
        assert offer_request(rig, offer, 'return_prepare')['prepared']
        reply = offer_request(rig, offer, 'return_fail', reason='preflight_send_button_missing')
        assert reply['recorded'] and bool(reply.get('deferred')) == deferred
    assert poll(rig)['offer']['item_id'] == next_item['item_id']
    assert rig.queue.snapshot()['items'][0]['detail'] == 'preflight_send_button_missing'


def test_unusable_attachment_input_is_terminal(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer_request(rig, offer, 'return_prepare')['prepared']
    reply = offer_request(rig, offer, 'return_fail', reason='insert_attachment_input_missing')
    assert reply['recorded'] and not reply.get('deferred')
    assert poll(rig)['offer'] is None
    assert rig.queue.snapshot()['items'][0]['detail'] == 'insert_attachment_input_missing'


def test_offer_carries_metadata_not_bytes(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    assert offer['attachments'], 'the agent attachment reaches the offer'
    meta = offer['attachments'][0]
    assert set(meta) == {'name', 'mime', 'sha256', 'bytes', 'parts'}
    assert meta['parts'] > 1, 'a 200 KB image spans several frames'
    assert 'data_url' not in json.dumps(offer), 'bytes never ride inside the offer'
    assert str(rig.tmp) not in json.dumps(offer), 'paths never ride inside the offer'


def test_chunks_reassemble_to_the_same_sha(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    meta = offer['attachments'][0]
    joined = b''
    for index in range(meta['parts']):
        reply = native(rig.config, dict(rig.source, kind='return_chunk', item_id=offer['item_id'],
                                        binding_id=offer['binding_id'], grant=offer['grant'],
                                        payload_sha256=offer['payload_sha256'],
                                        attachment=0, index=index))
        assert reply['ok'], reply
        assert reply['index'] == index and reply['total'] == meta['parts']
        joined += __import__('base64').b64decode(reply['data'])
    assert len(joined) == meta['bytes']
    assert hashlib.sha256(joined).hexdigest() == meta['sha256']


def test_chunk_requires_the_live_grant(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    forged = dict(rig.source, kind='return_chunk', item_id=offer['item_id'],
                  binding_id=offer['binding_id'], grant='0' * 64,
                  payload_sha256=offer['payload_sha256'], attachment=0, index=0)
    assert native(rig.config, forged)['error'] == 'return_grant_invalid'

    # Another item's id with the live grant is refused too.
    wrong_item = dict(forged, item_id='b' * 32, grant=offer['grant'])
    assert native(rig.config, wrong_item)['error'] == 'return_grant_invalid'


def test_chunk_index_bounds(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    meta = offer['attachments'][0]
    too_far = dict(rig.source, kind='return_chunk', item_id=offer['item_id'],
                   binding_id=offer['binding_id'], grant=offer['grant'],
                   payload_sha256=offer['payload_sha256'], attachment=0,
                   index=meta['parts'] + 5)
    assert native(rig.config, too_far)['error'] == 'return_chunk_out_of_range'

    bad_slot = dict(too_far, index=0, attachment=9)
    assert native(rig.config, bad_slot)['error'] == 'invalid_return_chunk'


def test_chunk_without_offer_is_refused(rig):
    """After a commit the offer is gone; stale chunk requests must not read files."""
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    rig.protocol.offer = None
    reply = native(rig.config, dict(rig.source, kind='return_chunk', item_id=offer['item_id'],
                                    binding_id=offer['binding_id'], grant=offer['grant'],
                                    payload_sha256=offer['payload_sha256'],
                                    attachment=0, index=0))
    assert reply['error'] == 'return_grant_invalid'


def test_text_only_item_has_no_attachment_paths(rig):
    rig.queue.record_completed_answer(project_id='p', chat_id='executor2', task_id='task-2',
                                      alias='Codex', gpt_binding='b1', text='просто текст')
    items = rig.queue.snapshot()['items']
    plain = next(row for row in items if row['task_id'] == 'task-2')
    assert 'attachments' not in plain and 'attachment_paths' not in plain
