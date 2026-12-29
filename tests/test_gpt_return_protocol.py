"""Offline Native Messaging frames, Bridge authority, and the durable return queue."""
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from cli_dispatcher import gpt_return_auth
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint
from experiments.chrome_handoff import native_host
from experiments.chrome_handoff.return_wire import relay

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
        with extension_return_endpoint(protocol) as check_relay:
            yield SimpleNamespace(config=config, hello=hello, source=source, queue=queue,
                                  item=item, clock=clock, protocol=protocol, check_relay=check_relay)
    finally:
        gpt_return_auth.reset_process_state()


def poll(rig):
    return native(rig.config, dict(rig.source, kind='return_poll', insert_guard=True))


def test_relay_reports_lost_discovery_and_shutdown(rig, tmp_path):
    config = tmp_path / 'other' / 'config.json'
    config.parent.mkdir()
    protocol = GptReturnProtocol(rig.queue, config)
    observed = []
    with extension_return_endpoint(protocol, on_event=lambda event, **info: observed.append(event)) as check:
        check()
        discovery = config.with_name('return-endpoint.json')
        original = discovery.read_bytes()
        discovery.unlink()
        assert check() == 'ready'
        assert discovery.read_bytes() == original
        check()

    assert observed == ['started', 'discovery_missing', 'discovery_restored', 'closing', 'thread_stopped', 'closed']


def test_second_owner_cannot_take_over_missing_discovery(rig):
    discovery = rig.config.with_name('return-endpoint.json')
    discovery.unlink()
    competitor = GptReturnProtocol(rig.queue, rig.config)
    with pytest.raises(OSError, match='owner_conflict'):
        with extension_return_endpoint(competitor):
            pytest.fail('A second instance started while the first still owned the path')
    assert not discovery.exists()


def test_stale_descriptor_is_replaced_when_dead_pid_looks_alive(tmp_path, monkeypatch):
    """After reboot Windows may report ACCESS_DENIED for a PID that no longer exists."""
    import os
    import socket

    config = tmp_path / 'config.json'
    discovery = config.with_name('return-endpoint.json')
    protocol = GptReturnProtocol(GptReturnQueue(tmp_path / 'return'), config)
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        dead_port = probe.getsockname()[1]
    stale_pid = 1168
    discovery.write_text(json.dumps(dict(port=dead_port, key='a' * 64, pid=stale_pid)))
    monkeypatch.setattr('bridge.send_journal.store._pid_alive', lambda pid: True)
    monkeypatch.setattr('cli_dispatcher.gpt_return_protocol._pid_listed', lambda pid: False)
    with extension_return_endpoint(protocol):
        published = json.loads(discovery.read_text())
        assert published['pid'] == os.getpid()
        assert published['key'] != 'a' * 64


def test_live_listed_owner_is_not_replaced(tmp_path, monkeypatch):
    import os

    config = tmp_path / 'config.json'
    discovery = config.with_name('return-endpoint.json')
    protocol = GptReturnProtocol(GptReturnQueue(tmp_path / 'return'), config)
    published = json.dumps(dict(port=1, key='a' * 64, pid=os.getpid()))
    discovery.write_text(published)
    monkeypatch.setattr('cli_dispatcher.gpt_return_protocol._pid_listed', lambda pid: True)
    monkeypatch.setattr('bridge.send_journal.store._pid_alive', lambda pid: True)
    monkeypatch.setattr('cli_dispatcher.gpt_return_protocol._port_listening', lambda port: True)
    with pytest.raises(OSError, match='owner_conflict'):
        with extension_return_endpoint(protocol):
            pytest.fail('A listed live owner must keep its descriptor')
    assert discovery.read_text() == published


def test_active_legacy_owner_is_not_replaced(tmp_path):
    import socket

    config = tmp_path / 'config.json'
    discovery = config.with_name('return-endpoint.json')
    protocol = GptReturnProtocol(GptReturnQueue(tmp_path / 'return'), config)
    with socket.socket() as legacy:
        legacy.bind(('127.0.0.1', 0))
        legacy.listen()
        published = json.dumps(dict(port=legacy.getsockname()[1], key='a' * 64))
        discovery.write_text(published)
        with pytest.raises(OSError, match='owner_conflict'):
            with extension_return_endpoint(protocol):
                pytest.fail('A reachable legacy listener must retain its descriptor')
        assert discovery.read_text() == published
    with extension_return_endpoint(protocol):
        assert json.loads(discovery.read_text())['key'] != 'a' * 64


def test_live_owner_does_not_replace_or_remove_foreign_discovery(tmp_path):
    config = tmp_path / 'config.json'
    discovery = config.with_name('return-endpoint.json')
    protocol = GptReturnProtocol(GptReturnQueue(tmp_path / 'return'), config)
    with extension_return_endpoint(protocol) as check:
        foreign = json.dumps(dict(port=12345, key='a' * 64))
        discovery.write_text(foreign)
        assert check() == 'discovery_replaced'
        assert discovery.read_text() == foreign
    assert discovery.read_text() == foreign


def test_recovery_keeps_native_subscription_and_single_send(rig):
    gpt_return_auth.arm_on()
    discovery = rig.config.with_name('return-endpoint.json')
    discovery.unlink()
    assert poll(rig)['error'] == 'return_connection_lost'
    assert state(rig)['status'] == 'pending'
    assert rig.check_relay() == 'ready'
    signal = relay(rig.config, dict(rig.source, kind='return_watch', after=''))
    assert signal['ready']['item_id'] == rig.item['item_id']
    offer = poll(rig)['offer']
    request = commit_request(rig, offer)
    assert prepare(rig, request)['prepared']
    assert native(rig.config, request)['committed']
    assert not native(rig.config, request).get('committed')
    assert state(rig)['status'] == 'sending'
    ack = dict(request, kind='return_ack', outcome='sent', turn_id='fixture-receipt')
    assert native(rig.config, ack)['recorded']
    assert state(rig)['detail'] == 'extension_receipt'
    assert poll(rig)['offer'] is None


def test_owner_reported_manual_return_survives_reload_without_receipt(rig):
    queue = rig.queue
    with queue.path.with_name('owner-manual-returns.json').open('w', encoding='utf-8') as file:
        json.dump({'version': 1, 'items': [{key: rig.item[key] for key in ('task_id', 'item_id', 'digest')}]}, file)
    queue.apply_owner_manual_returns()
    reloaded = GptReturnQueue(queue.root)
    item, = reloaded.snapshot()['items']
    assert (item['status'], item['detail']) == ('archived', 'manually_delivered')
    assert item['payload'] == rig.item['payload']
    assert 'extension_attempt' not in item and reloaded.snapshot()['sent'] == 0
    assert not reloaded.ready_items()
    assert not json.loads(queue.path.read_text())['sent_digests']
    assert reloaded.record_completed_answer(
        project_id='test', chat_id='executor', task_id='task-1', alias='', gpt_binding='original',
        text=rig.item['text'])['duplicate']


def test_relay_reports_unexpected_thread_exit(rig, tmp_path, monkeypatch):
    from http.server import ThreadingHTTPServer

    def fail(_server):
        raise RuntimeError('simulated relay failure')

    monkeypatch.setattr(ThreadingHTTPServer, 'serve_forever', fail)
    config = tmp_path / 'other' / 'config.json'
    config.parent.mkdir()
    protocol = GptReturnProtocol(rig.queue, config)
    stopped = threading.Event()
    observed = {}

    def report(event, **details):
        observed[event] = details
        if event == 'thread_stopped':
            stopped.set()

    with extension_return_endpoint(protocol, on_event=report):
        assert stopped.wait(timeout=2)

    assert observed['thread_failed']['error'] == 'RuntimeError'
    assert observed['thread_stopped']['expected'] is False
    assert observed['closed']['discovery'] == 'removed'
    assert not config.with_name('return-endpoint.json').exists()


def test_native_watch_wakes_on_durable_result_without_exporting_text(rig):
    seen = rig.item['item_id']
    # A sending item holds the queue. An empty binding can wait independently
    # while normal polls and result persistence continue.
    rig.queue.mark(seen, 'sent')
    gpt_return_auth.arm_on()
    request = dict(rig.source, kind='return_watch', after=seen)
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(relay, rig.config, request)
        assert poll(rig)['offer'] is None
        assert not waiting.done()
        item = rig.queue.record_completed_answer(
            project_id='test', chat_id='executor', task_id='task-2',
            alias='Cursor', gpt_binding='original', text='new result')
        ready = waiting.result(timeout=2)['ready']
    assert ready == {'item_id': item['item_id'], 'queued_at_ms': int(item['created_at'] * 1000)}
    assert rig.protocol.watch(dict(request, lease='a' * 64))['error'] == 'return_source_unverified'
    assert poll(rig)['offer']['item_id'] == item['item_id']


def test_probe_records_wait_without_offer_and_keeps_scope(rig):
    stamp = int(rig.item['created_at'] * 1000) + 10
    probe = dict(at_ms=stamp, trigger='native', reason='draft_or_composition', hidden=True)
    req = dict(rig.source, kind='return_probe', probe=probe)
    assert native(rig.config, req)['ok']
    assert state(rig)['extension_diagnostics']['probes'][0]['reason'] == 'draft_or_composition'
    assert 'first_poll' not in state(rig).get('extension_timing_ms', {})
    assert not native(rig.config, dict(req, lease='a' * 64))['ok']


def test_native_port_recovers_ready_item_then_delivers_next_once(rig):
    gpt_return_auth.arm_on()
    request = frame(dict(rig.source, kind='return_subscribe'))
    wire = Path(native_host.__file__).resolve()
    for finish in (False, True):
        with subprocess.Popen([sys.executable, '-I', str(wire), str(rig.config), ORIGIN],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as port:
            try:
                port.stdin.write(request)
                port.stdin.flush()
                with ThreadPoolExecutor(max_workers=1) as reader:
                    def receive():
                        try:
                            return reader.submit(native_host.read_message, port.stdout).result(timeout=6)
                        except TimeoutError:
                            port.kill()
                            raise
                    assert receive()['kind'] == 'return_watch_open'
                    first = receive()
                    assert first['item_id'] == rig.item['item_id']
                    assert 'payload' not in first
                    if finish:
                        second = rig.queue.record_completed_answer(
                            project_id='test', chat_id='executor', task_id='task-2',
                            alias='Cursor', gpt_binding='original', text='second result')
                        offer = poll(rig)['offer']
                        commit = commit_request(rig, offer)
                        assert prepare(rig, commit)['prepared']
                        assert native(rig.config, commit)['committed']
                        started = time.monotonic()
                        assert native(rig.config, dict(commit, kind='return_ack',
                                                       outcome='sent', turn_id='new-turn'))['recorded']
                        assert receive()['item_id'] == second['item_id']
                        assert time.monotonic() - started < 2
            finally:
                port.stdin.close()
                try:
                    port.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    port.kill()
                    raise


def test_first_offer_retains_scoped_wait_diagnostics_only(rig):
    gpt_return_auth.arm_on()
    created = round(rig.item['created_at'] * 1000)
    rig.clock.now = (created + 2000) / 1000
    diagnostics = dict(build='b' * 64, events={
        'wait_dom': dict(at_ms=created + 100, hidden=True, reason='draft_or_composition'),
        'wait_poll': dict(at_ms=created - 1000, hidden=True, reason='return_bridge_busy'),
        'turn_isolation': dict(at_ms=created + 100, turn_id='old-turn', role='assistant',
                               reason='message_content_ambiguous', text='must not persist'),
        'click': dict(at_ms=created + 200),
    })
    result = native(rig.config, dict(rig.source, kind='return_poll', insert_guard=True, diagnostics=diagnostics))
    assert result['offer']['item_id'] == rig.item['item_id']
    saved = state(rig)
    assert saved['status'] == 'pending'
    expected = diagnostics['events']['turn_isolation'].copy()
    expected.pop('text')
    assert saved['extension_diagnostics']['events'] == {
        'wait_dom': diagnostics['events']['wait_dom'], 'turn_isolation': expected}
    assert saved['extension_timing_ms']['first_poll'] == created + 2000


def commit_request(rig, offer):
    fields = ('item_id', 'binding_id', 'grant', 'payload_sha256')
    return dict(rig.source, kind='return_commit', **{key: offer[key] for key in fields})


def state(rig):
    return GptReturnQueue(rig.queue.root).snapshot()['items'][0]


def prepare(rig, commit):
    return native(rig.config, dict(commit, kind='return_prepare'))


def test_unconfirmed_manual_return_is_held_without_marking_sent(rig):
    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, commit)['prepared']
    event = dict(at_ms=100_000, turn_id='manual-user', reason='manual_delivery_unconfirmed')
    failure = native(rig.config, dict(commit, kind='return_fail', reason=event['reason'],
                                     diagnostics=dict(events=dict(manual_candidate=event))))
    assert failure == {'ok': True, 'recorded': True}
    saved = state(rig)
    assert saved['status'] == 'not_attempted'
    assert saved['detail'] == event['reason']
    assert saved['extension_diagnostics']['events']['manual_candidate'] == event
    assert 'extension_attempt' not in saved
    assert not json.loads(rig.queue.path.read_text(encoding='utf-8'))['sent_digests']
    assert native(rig.config, commit)['ok'] is False
    assert poll(rig)['offer'] is None
    assert not GptReturnQueue(rig.queue.root).ready_items()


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
    assert rebound['binding_id'] == 'original'
    rig.source['lease'] = rebound['lease']
    assert not native(rig.config, commit_request(rig, new_offer))['ok']
    assert poll(rig)['offer']['grant'] != new_offer['grant']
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


def test_commit_trace_localizes_slow_durable_write_without_extending_permit(rig, monkeypatch):
    gpt_return_auth.arm_on()
    commit = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, commit)['prepared']
    begin = rig.queue.begin_extension_attempt

    def delayed_write(*args, **kwargs):
        stored = begin(*args, **kwargs)
        rig.clock.now += 3.397
        return stored

    monkeypatch.setattr(rig.queue, 'begin_extension_attempt', delayed_write)
    reply = native(rig.config, dict(commit, diagnostics={'events': {'permit_request': {'at_ms': 100000}}}))
    assert reply['committed'] and reply['send_before_ms'] == 102000
    trace = reply['commit_trace_ms']
    assert trace['commit_durable'] == trace['commit_http_ready'] == pytest.approx(103397, abs=1)
    assert trace['native_frame_ready'] >= trace['native_http_received']
    diagnostics = {'events': {key: {'at_ms': at} for key, at in trace.items()}}
    ack = dict(commit, kind='return_ack', outcome='not_attempted', turn_id='',
               reason='send_permit_expired', diagnostics=diagnostics)
    assert native(rig.config, ack)['recorded']
    assert state(rig)['status'] == 'not_attempted'
    assert state(rig)['extension_diagnostics']['events']['commit_durable']['at_ms'] == trace['commit_durable']
    assert poll(rig)['offer'] is None
    assert not native(rig.config, commit)['ok']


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


@pytest.mark.parametrize('reason,held,inserted', [
    ('insert_trusted_edit_changed', 'held_draft', False),
    ('insert_streaming', 'held_streaming', False),
    ('preflight_user_edit_or_composition', 'held_draft', True),
    ('preflight_streaming', 'held_streaming', True),
    ('preflight_composer_text_mismatch', 'held_draft', True),
    ('preflight_send_button_disabled', 'held_busy', True),
    ('preflight_send_button_missing', 'held_busy', True),
    ('preflight_send_button_ambiguous', 'held_busy', True),
    ('preflight_editor_model_unavailable', 'held_busy', True),
    ('preflight_composer_replaced', 'held_busy', True),
    ('permit_return_bridge_busy', 'held_busy', True),
])
def test_busy_composer_can_release_uncommitted_reservation(rig, reason, held, inserted):
    gpt_return_auth.arm_on()
    first = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, first)['prepared']
    fail = dict(first, kind='return_fail', reason=reason)
    if inserted:
        fail['insert_at_ms'] = 100001
    assert native(rig.config, fail)['deferred']
    assert state(rig)['status'] == held
    assert not prepare(rig, first)['ok']
    second = commit_request(rig, poll(rig)['offer'])
    assert second['grant'] != first['grant']
    assert prepare(rig, second)['prepared']
    assert not native(rig.config, fail)['ok']
    assert native(rig.config, second)['committed']
    assert not native(rig.config, dict(fail, grant=second['grant'])).get('deferred')
    assert state(rig)['status'] == 'sending'
    assert poll(rig)['offer'] is None


def test_uncommitted_preflight_conflict_survives_queue_reopen(rig, tmp_path):
    gpt_return_auth.arm_on()
    first = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, first)['prepared']
    fail = dict(first, kind='return_fail', reason='preflight_composer_text_mismatch', insert_at_ms=100001)
    assert native(rig.config, fail)['deferred']
    assert state(rig)['status'] == 'held_draft'
    restored = GptReturnQueue(rig.queue.root)
    ready = restored.ready_items()
    assert len(ready) == 1
    assert ready[0]['item_id'] == first['item_id']
    assert ready[0]['status'] == 'held_draft'
    assert ready[0].get('extension_insert') in (None, {})
    assert first['item_id'] not in restored._data.get('sent_digests', [])


def test_unverified_draft_cleanup_keeps_answer_and_releases_next_offer(rig):
    second = rig.queue.record_completed_answer(project_id='test', chat_id='executor', task_id='task-2',
                                               alias='agent', gpt_binding='original', text='second answer')
    gpt_return_auth.arm_on()
    first = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, first)['prepared']

    reason = 'preflight_draft_cleanup_unverified'
    reply = native(rig.config, dict(first, kind='return_fail', reason=reason, insert_at_ms=100001))
    assert reply.get('recorded')
    assert not reply.get('deferred')
    assert not native(rig.config, first).get('committed')
    assert poll(rig)['offer']['item_id'] == second['item_id']
    restored = GptReturnQueue(rig.queue.root)
    parked, ready = restored.snapshot()['items']
    assert (parked['status'], parked['detail'], parked['payload']) == ('not_attempted', reason, rig.item['payload'])
    assert ready == restored.ready_items()[0]
    assert ready['item_id'] == second['item_id']


def test_manual_delivery_unconfirmed_is_not_auto_deferred(rig):
    gpt_return_auth.arm_on()
    first = commit_request(rig, poll(rig)['offer'])
    assert prepare(rig, first)['prepared']
    fail = dict(first, kind='return_fail', reason='manual_delivery_unconfirmed', insert_at_ms=100001)
    reply = native(rig.config, fail)
    assert reply.get('recorded')
    assert not reply.get('deferred')
    assert state(rig)['status'] == 'not_attempted'
    assert poll(rig)['offer'] is None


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
    # Sticky uncommitted failure (identity/stop): keep reservation facts, never reoffer.
    failure = dict(commit, kind='return_fail', reason='preflight_document_or_stop_changed', insert_at_ms=100001)
    assert not native(rig.config, dict(failure, grant='b'*64))['ok']
    reply = native(rig.config, failure)
    assert reply['recorded']
    assert not reply.get('deferred')
    assert not native(rig.config, commit)['ok']
    gpt_return_auth.stop()
    rig.queue.cancel_all()
    assert state(rig)['status'] == 'not_attempted'
    assert state(rig)['detail'] == failure['reason']
    assert state(rig)['extension_timing_ms'] == dict(first_poll=100000, poll=100000, return_prepare=100000,
                                                     insert=100001, return_fail=100000)
    assert state(rig)['payload'] == rig.item['payload']
    assert GptReturnQueue(rig.queue.root).ready_items() == []


def test_held_status_classifies_transitional_preflight_without_allowlist_growth():
    from cli_dispatcher.gpt_return import held_status_for_uncommitted_failure
    assert held_status_for_uncommitted_failure('preflight_send_button_missing') == 'held_busy'
    assert held_status_for_uncommitted_failure('preflight_brand_new_ui_glitch') == 'held_busy'
    assert held_status_for_uncommitted_failure('manual_delivery_unconfirmed') is None
    assert held_status_for_uncommitted_failure('preflight_document_or_stop_changed') is None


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
