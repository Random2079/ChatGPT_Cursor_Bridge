"""UTF-8 return frames, oversized HOL skip, and manual close of queued results."""
import io
import json
from types import SimpleNamespace

import pytest

from cli_dispatcher import gpt_return_auth
from cli_dispatcher.gpt_return import GptReturnQueue, format_return
from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint
from experiments.chrome_handoff.return_wire import MAX_FRAME, encode_return_frame, relay
from tests.test_gpt_return_protocol import PIN, native, poll


CYRILLIC = 'Ж'


def _queue_item(queue, *, task_id, text, binding='original', epoch=None):
    extra = {} if epoch is None else {'binding_epoch': epoch}
    queue.record_completed_answer(
        project_id='test', chat_id='executor', task_id=task_id, alias='cli',
        gpt_binding=binding, text=text, **extra)
    return next(item for item in queue.snapshot()['items'] if item['task_id'] == task_id)


def _offer_for(item):
    return dict(ok=True, offer=dict(
        item_id=item['item_id'], binding_id=item['gpt_binding'], payload=item['payload'],
        payload_sha256='a' * 64, grant='b' * 64, binding_epoch=item.get('binding_epoch')))


def _cyrillic_payload_over_ascii_limit():
    # Comparable to SKILLS.S1: UTF-8 fits MAX_FRAME, default ASCII JSON does not.
    text = CYRILLIC * 22000
    payload = format_return(project_id='test', chat_id='executor', task_id='cyr-1',
                            alias='cli', text=text)
    offer = dict(ok=True, offer=dict(item_id='item', binding_id='original', payload=payload,
                                     payload_sha256='a' * 64, grant='b' * 64))
    ascii_size = len(json.dumps(offer).encode('utf-8'))
    utf8_size = len(json.dumps(offer, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    assert ascii_size > MAX_FRAME
    assert utf8_size < MAX_FRAME
    return text, payload, ascii_size, utf8_size


@pytest.fixture
def framed(tmp_path):
    gpt_return_auth.reset_process_state()
    gpt_return_auth.arm_on()
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(extension_id='a' * 32, pin=PIN, binding_id='original',
                                      inbox=str(tmp_path / 'inbox.sqlite3'))))
    hello = dict(kind='hello', chat_id=PIN, document_id='doc-one')
    source = dict(chat_id=PIN, document_id=hello['document_id'], lease=native(config, hello)['lease'])
    queue = GptReturnQueue(tmp_path / 'return')
    protocol = GptReturnProtocol(queue, config)
    try:
        with extension_return_endpoint(protocol) as check_relay:
            yield SimpleNamespace(config=config, source=source, queue=queue,
                                  protocol=protocol, check_relay=check_relay)
    finally:
        gpt_return_auth.reset_process_state()


def test_cyrillic_offer_previously_over_ascii_limit_is_delivered(framed):
    text, payload, ascii_size, utf8_size = _cyrillic_payload_over_ascii_limit()
    item = _queue_item(framed.queue, task_id='cyr-1', text=text)
    assert item['payload'] == payload
    reply = poll(framed)
    assert reply.get('ok') is True
    offer = reply.get('offer') or {}
    assert offer.get('item_id') == item['item_id']
    assert offer.get('payload') == payload
    encoded = encode_return_frame(reply)
    assert len(encoded) <= MAX_FRAME
    assert len(encoded) == utf8_size or len(encoded) < MAX_FRAME
    assert ascii_size > MAX_FRAME
    native_bytes = encode_return_frame(reply)
    assert json.loads(native_bytes.decode('utf-8'))['offer']['payload'] == payload


def test_mixed_unicode_and_controls_round_trip_without_change(framed):
    text = 'Ёжик 😀 "quote" \\ slash\nline\tend\x01\x1f'
    item = _queue_item(framed.queue, task_id='uni-1', text=text)
    reply = poll(framed)
    payload = (reply.get('offer') or {}).get('payload')
    assert payload == item['payload']
    restored = json.loads(encode_return_frame(reply).decode('utf-8'))
    assert restored['offer']['payload'] == item['payload']
    assert '😀' in restored['offer']['payload']
    assert '\x01' in restored['offer']['payload']


def test_checked_frame_size_matches_transmitted_native_bytes(framed):
    text, _, _, _ = _cyrillic_payload_over_ascii_limit()
    _queue_item(framed.queue, task_id='cyr-1', text=text)
    reply = poll(framed)
    assert (reply.get('offer') or {}).get('payload')
    http = encode_return_frame(reply)
    native_out = encode_return_frame(reply)
    assert http == native_out
    assert len(http) <= MAX_FRAME
    relayed = relay(framed.config, dict(framed.source, kind='return_poll', insert_guard=True))
    assert (relayed.get('offer') or {}).get('payload') == (reply.get('offer') or {}).get('payload')


def test_frame_boundary_below_at_and_above_limit():
    base = dict(ok=True, offer=dict(item_id='item', binding_id='original', payload='',
                                    payload_sha256='a' * 64, grant='b' * 64))
    overhead = len(encode_return_frame(base))
    for delta, expect_ok in ((-1, True), (0, True), (1, False)):
        payload = 'a' * (MAX_FRAME - overhead + delta)
        frame = dict(base, offer=dict(base['offer'], payload=payload))
        size = len(encode_return_frame(frame))
        if delta < 0:
            assert size < MAX_FRAME and expect_ok
        elif delta == 0:
            assert size == MAX_FRAME and expect_ok
        else:
            assert size > MAX_FRAME and not expect_ok


def test_truly_oversized_result_gets_durable_reason_and_unblocks_next(framed):
    huge = 'я' * 70000
    small = 'короткий допустимый ответ'
    first = _queue_item(framed.queue, task_id='huge-1', text=huge)
    second = _queue_item(framed.queue, task_id='small-2', text=small)
    assert len(encode_return_frame(_offer_for(first))) > MAX_FRAME
    reply = poll(framed)
    offer = reply.get('offer') or {}
    assert offer.get('item_id') == second['item_id']
    stored = {item['task_id']: item for item in framed.queue.snapshot()['items']}
    assert stored['huge-1']['status'] == 'not_attempted'
    assert stored['huge-1']['detail'] == 'return_payload_too_large'
    assert stored['huge-1']['payload'] == first['payload']
    assert stored['huge-1'].get('payload_frame_bytes', 0) > MAX_FRAME
    assert stored['small-2']['status'] == 'pending'
    again = poll(framed)
    assert (again.get('offer') or {}).get('item_id') == second['item_id']


def test_several_oversized_results_do_not_stop_the_queue(framed):
    _queue_item(framed.queue, task_id='huge-a', text='я' * 70000)
    _queue_item(framed.queue, task_id='huge-b', text='ю' * 70000)
    small = _queue_item(framed.queue, task_id='small-c', text='ok')
    reply = poll(framed)
    assert (reply.get('offer') or {}).get('item_id') == small['item_id']
    statuses = {item['task_id']: (item['status'], item['detail']) for item in framed.queue.snapshot()['items']}
    assert statuses['huge-a'] == ('not_attempted', 'return_payload_too_large')
    assert statuses['huge-b'] == ('not_attempted', 'return_payload_too_large')


def test_manual_close_excludes_automatic_offer_and_is_idempotent(framed):
    item = _queue_item(framed.queue, task_id='manual-1', text='already pasted')
    framed.queue.confirm_owner_manual_return(item['item_id'], item['task_id'], item['digest'])
    framed.queue.confirm_owner_manual_return(item['item_id'], item['task_id'], item['digest'])
    closed = framed.queue.snapshot()['items'][0]
    assert (closed['status'], closed['detail']) == ('archived', 'manually_delivered')
    assert closed['payload'] == item['payload']
    assert poll(framed).get('offer') is None
    reloaded = GptReturnQueue(framed.queue.root)
    again = reloaded.snapshot()['items'][0]
    assert (again['status'], again['detail']) == ('archived', 'manually_delivered')
    assert again['text'] == item['text']


def test_restart_keeps_oversize_reason_and_manual_close(framed, tmp_path):
    _queue_item(framed.queue, task_id='huge-1', text='я' * 70000)
    kept = _queue_item(framed.queue, task_id='manual-2', text='manual text')
    poll(framed)
    framed.queue.confirm_owner_manual_return(kept['item_id'], kept['task_id'], kept['digest'])
    reloaded = GptReturnQueue(framed.queue.root)
    rows = {item['task_id']: item for item in reloaded.snapshot()['items']}
    assert rows['huge-1']['detail'] == 'return_payload_too_large'
    assert rows['manual-2']['detail'] == 'manually_delivered'
    assert reloaded.ready_items() == []


def test_legacy_queue_record_without_new_fields_still_loads(tmp_path):
    root = tmp_path / 'return'
    root.mkdir()
    (root / 'queue.json').write_text(json.dumps({
        'version': 1, 'expects': [], 'sent_digests': [],
        'items': [dict(item_id='legacy1', project_id='test', chat_id='executor', task_id='old',
                       alias='cli', gpt_binding='original', text='old', payload='old-payload',
                       digest='d' * 64, status='pending', detail='', created_at=1, updated_at=1,
                       return_transport='extension')],
    }), encoding='utf-8')
    queue = GptReturnQueue(root)
    item, = queue.snapshot()['items']
    assert item['status'] == 'pending' and item['payload'] == 'old-payload'


def test_sent_and_uncertain_are_not_offered_again(framed):
    sent = _queue_item(framed.queue, task_id='sent-1', text='done')
    framed.queue.mark(sent['item_id'], 'sent', 'extension_receipt')
    uncertain = _queue_item(framed.queue, task_id='unc-1', text='maybe')
    framed.queue.mark(uncertain['item_id'], 'uncertain', 'extension_receipt_missing')
    assert poll(framed).get('offer') is None


def test_stop_still_blocks_offer(framed):
    _queue_item(framed.queue, task_id='stop-1', text='answer')
    gpt_return_auth.stop()
    reply = poll(framed)
    assert reply.get('ok') is False
    assert reply.get('error') == 'return_disarmed'
    assert framed.queue.snapshot()['items'][-1]['status'] == 'pending'


def test_other_binding_is_not_blocked_by_oversize_on_current_binding(framed):
    _queue_item(framed.queue, task_id='huge-bind', text='я' * 70000, binding='original')
    other = _queue_item(framed.queue, task_id='other-bind', text='other chat', binding='foreign')
    reply = poll(framed)
    assert reply.get('offer') is None
    stored = {item['task_id']: item for item in framed.queue.snapshot()['items']}
    assert stored['huge-bind']['detail'] == 'return_payload_too_large'
    assert stored['other-bind']['status'] == 'pending'
    assert other['gpt_binding'] == 'foreign'


def test_history_fields_expose_wait_reason_without_inventing_success(tmp_path):
    from cli_dispatcher.desktop_service import DesktopService

    svc = DesktopService(tmp_path / 'state', [], lambda *_: None, '', is_fixture=True)
    hub = svc._multi_agent()
    hub.results.store(project_id='BridgeCursor', chat_id='executor', task_id='hist-1',
                      alias='BridgeCursor', status='answered', text='full answer',
                      gpt_binding='binding')
    queue = svc._gpt_return().queue
    item = queue.record_completed_answer(
        project_id='BridgeCursor', chat_id='executor', task_id='hist-1', alias='BridgeCursor',
        gpt_binding='binding', text='full answer')
    queue.mark_return_payload_too_large(item['item_id'], MAX_FRAME + 12)
    history = svc.list_multi_agent_history()['items']
    row = next(entry for entry in history if entry['task_id'] == 'hist-1')
    assert row['gpt_return_status'] == 'not_attempted'
    assert row['gpt_return_detail'] == 'return_payload_too_large'
    assert row['text'] == 'full answer'
    assert row.get('gpt_return_frame_bytes', 0) > MAX_FRAME
