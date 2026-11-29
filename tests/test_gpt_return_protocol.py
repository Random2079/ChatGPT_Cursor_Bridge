"""Offline Native Messaging frames, Bridge authority, and the durable return queue."""
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from cli_dispatcher import gpt_return_auth
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint
from experiments.chrome_handoff import native_host

PIN = '12345678-1234-4321-abcd-1234567890ab'
EXTENSION = 'a' * 32
ORIGIN = 'chrome-extension://' + EXTENSION + '/'


def frame(message):
    data = json.dumps(message).encode()
    return struct.pack('<I', len(data)) + data


def native(config_path, message, *, target=None):
    output = target if target is not None else io.BytesIO()
    native_host.serve(json.loads(config_path.read_text()), ORIGIN, io.BytesIO(frame(message)),
                      output, config_path)
    if target is None:
        output.seek(0)
        return native_host.read_message(output)


@pytest.fixture
def rig(tmp_path):
    gpt_return_auth.reset_process_state()
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(extension_id=EXTENSION, pin=PIN, binding_id='original',
                                      inbox=str(tmp_path / 'inbox.sqlite3'))))
    hello = dict(kind='hello', chat_id=PIN, document_id='doc-one')
    source = dict(chat_id=PIN, document_id=hello['document_id'], lease=native(config, hello)['lease'])
    queue = GptReturnQueue(tmp_path / 'return')
    queue.expect(project_id='test', chat_id='executor', task_id='task-1', gpt_binding='original')
    item = queue.match_answer('executor', 'offline answer')
    clock = SimpleNamespace(now=100.0)
    protocol = GptReturnProtocol(queue, config, clock=lambda: clock.now)
    try:
        with extension_return_endpoint(protocol):
            yield SimpleNamespace(config=config, hello=hello, source=source, queue=queue,
                                  item=item, clock=clock, protocol=protocol)
    finally:
        gpt_return_auth.reset_process_state()


def poll(rig):
    return native(rig.config, dict(rig.source, kind='return_poll', insert_guard=True))


def commit_request(rig, offer):
    fields = ('item_id', 'binding_id', 'grant', 'payload_sha256')
    return dict(rig.source, kind='return_commit', **{key: offer[key] for key in fields})


def state(rig):
    return GptReturnQueue(rig.queue.root).snapshot()['items'][0]


def prepare(rig, commit):
    return native(rig.config, dict(commit, kind='return_prepare'))


def test_native_host_process_relays_offer_and_durable_commit_once(rig):
    assert poll(rig)['error'] == 'return_disarmed'
    gpt_return_auth.arm_on()
    wire = Path(native_host.__file__).resolve()
    run = subprocess.run([sys.executable, '-I', str(wire), str(rig.config), ORIGIN],
                         input=frame(dict(rig.source, kind='return_poll', insert_guard=True)), capture_output=True, timeout=12)
    assert run.returncode == 0, run.stderr
    offer = native_host.read_message(io.BytesIO(run.stdout))['offer']
    assert offer['payload'] == rig.item['payload']
    assert poll(rig)['offer']['grant'] == offer['grant']
    commit = commit_request(rig, offer)
    assert not native(rig.config, commit)['ok']
    rig.clock.now = 101.0
    assert prepare(rig, commit)['record_insert_time']
    assert state(rig)['extension_timing_ms'] == dict(first_poll=100000, poll=100000, return_prepare=101000)
    rig.clock.now = 103.0
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: native(rig.config, dict(commit, insert_at_ms=102000)), range(2)))
    assert sum(reply.get('committed') is True for reply in replies) == 1
    assert state(rig)['status'] == 'sending'
    assert poll(rig)['offer'] is None
    ack = dict(commit, kind='return_ack', outcome='sent', turn_id='new-user-turn')
    assert native(rig.config, dict(ack, turn_id=''))['error'] == 'invalid_return_receipt'
    assert native(rig.config, ack)['recorded']
    assert native(rig.config, ack)['recorded']
    assert not native(rig.config, dict(ack, turn_id='different-turn'))['ok']
    assert state(rig)['status'] == 'sent'
    assert state(rig)['extension_timing_ms'] == dict(first_poll=100000, poll=100000, return_prepare=101000,
                                                     insert=102000, return_commit=103000, return_ack=103000)
    assert poll(rig)['offer'] is None


@pytest.mark.parametrize('changed', ['chat_id', 'document_id', 'lease', 'binding_id',
                                     'item_id', 'grant', 'payload_sha256'])
def test_exact_source_and_offer_required(rig, changed):
    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    replacement = 'b' * 64 if changed in ('lease', 'grant', 'payload_sha256') else 'different'
    assert not prepare(rig, dict(commit, **{changed: replacement}))['ok']
    assert state(rig)['status'] == 'pending'
    assert prepare(rig, commit)['prepared']
    assert native(rig.config, commit)['committed']


def test_stop_and_rearm_invalidate_old_offer(rig):
    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    gpt_return_auth.stop()
    assert native(rig.config, commit)['error'] == 'return_disarmed'
    gpt_return_auth.arm_on()
    assert native(rig.config, commit)['error'] == 'return_grant_invalid'
    new_commit = commit_request(rig, poll(rig)['offer'])
    assert new_commit['grant'] != commit['grant']
    assert prepare(rig, new_commit)['prepared']
    assert native(rig.config, new_commit)['committed']
    gpt_return_auth.stop()
    rig.queue.cancel_all()
    assert state(rig)['status'] == 'uncertain'
    assert rig.queue.ready_items() == []


def test_same_pin_rebind_and_document_replacement(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    commit = commit_request(rig, offer)
    replaced = native(rig.config, dict(rig.hello, document_id='doc-two'))
    assert replaced['binding_id'] == 'original'
    assert not native(rig.config, commit)['ok']
    rig.source.update(document_id='doc-two', lease=replaced['lease'])
    new_offer = poll(rig)['offer']
    assert new_offer['grant'] != offer['grant']
    assert native(rig.config, dict(kind='rebind', chat_id=PIN))['ok']
    rebound = native(rig.config, dict(rig.hello, document_id='doc-two'))
    assert rebound['binding_id'] != 'original'
    rig.source['lease'] = rebound['lease']
    assert not native(rig.config, commit_request(rig, new_offer))['ok']
    assert poll(rig)['offer'] is None
    assert state(rig)['status'] == 'pending'


def test_lost_commit_response_is_uncertain_and_survives_owner_restart(rig):
    class ClosedChromePipe:
        def write(self, _):
            raise BrokenPipeError('Chrome disconnected after commit')

    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, commit)['prepared']
    with pytest.raises(BrokenPipeError):
        native(rig.config, commit, target=ClosedChromePipe())
    assert state(rig)['status'] == 'sending'
    assert not native(rig.config, commit)['ok']
    assert poll(rig)['offer'] is None
    protocol = GptReturnProtocol(GptReturnQueue(rig.queue.root), rig.config, clock=lambda: rig.clock.now)
    assert state(rig)['status'] == 'uncertain'
    assert protocol.handle(dict(rig.source, kind='return_poll', insert_guard=True))['offer'] is None
    assert not protocol.handle(commit)['ok']


def test_expired_receipt_never_requeues_and_pre_click_decline_is_terminal(rig):
    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, commit)['prepared']
    assert native(rig.config, commit)['committed']
    rig.clock.now += 61
    assert poll(rig)['offer'] is None
    assert state(rig)['status'] == 'uncertain'
    assert native(rig.config, dict(commit, kind='return_ack', outcome='not_attempted', turn_id='',
                                  reason='send_permit_expired'))['recorded']
    assert state(rig)['status'] == 'not_attempted'
    assert state(rig)['detail'] == 'send_permit_expired'
    assert poll(rig)['offer'] is None


def test_expired_offer_can_be_replaced_before_any_attempt(rig):
    gpt_return_auth.arm_on()
    offer = poll(rig)['offer']
    rig.clock.now += 31
    assert not native(rig.config, commit_request(rig, offer))['ok']
    replacement = poll(rig)['offer']
    assert replacement['grant'] != offer['grant']
    commit = commit_request(rig, replacement)
    assert prepare(rig, commit)['prepared']
    assert native(rig.config, commit)['committed']


@pytest.mark.parametrize('reserved', [False, True])
def test_failed_write_never_grants_insert_or_send(rig, monkeypatch, reserved):
    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    if reserved:
        assert prepare(rig, commit)['prepared']

    def fail_write():
        raise OSError('write failed')

    monkeypatch.setattr(rig.queue, '_save', fail_write)
    operation = native(rig.config, commit) if reserved else prepare(rig, commit)
    assert operation['error'] == 'return_state_unavailable'
    assert state(rig)['status'] == ('not_attempted' if reserved else 'pending')
    assert bool(rig.queue.ready_items()) is not reserved


def test_reserved_insert_failure_is_retained_and_never_reoffered(rig):
    gpt_return_auth.arm_on()
    assert native(rig.config, dict(rig.source, kind='return_poll'))['error'] == 'return_extension_update_required'
    commit = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, commit)['prepared']
    assert poll(rig)['offer'] is None
    assert state(rig)['detail'] == 'insert_outcome_unreported'
    assert not prepare(rig, commit)['ok']
    failure = dict(commit, kind='return_fail', reason='preflight_send_button_disabled', insert_at_ms=100001)
    assert not native(rig.config, dict(failure, grant='b'*64))['ok']
    assert native(rig.config, failure)['recorded']
    assert not native(rig.config, commit)['ok']
    gpt_return_auth.stop()
    rig.queue.cancel_all()
    assert state(rig)['status'] == 'not_attempted'
    assert state(rig)['detail'] == failure['reason']
    assert state(rig)['extension_timing_ms'] == dict(first_poll=100000, poll=100000, return_prepare=100000,
                                                     insert=100001, return_fail=100000)
    assert state(rig)['payload'] == rig.item['payload']
    assert GptReturnQueue(rig.queue.root).ready_items() == []


def test_lost_prepare_reply_and_stop_never_release_reserved_result(rig):
    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, commit)['prepared']
    gpt_return_auth.stop()
    assert native(rig.config, commit)['error'] == 'return_disarmed'
    gpt_return_auth.arm_on()
    protocol = GptReturnProtocol(GptReturnQueue(rig.queue.root), rig.config, clock=lambda: rig.clock.now)
    assert protocol.handle(dict(rig.source, kind='return_poll', insert_guard=True))['offer'] is None
    assert not protocol.handle(commit)['ok']


def test_native_host_cannot_grant_when_bridge_endpoint_is_closed(tmp_path):
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(extension_id=EXTENSION, pin=PIN, binding_id='original',
                                      inbox=str(tmp_path / 'inbox.sqlite3'))))
    response = native(config, dict(kind='return_poll', chat_id=PIN, document_id='doc-one', lease='a' * 64))
    assert response == dict(ok=False, error='return_connection_lost')
