import io
import json
import time

from experiments.chrome_handoff.native_host import read_message, serve, write_message
from experiments.chrome_handoff.native_store import NativeStore


RESPONSE = '12345678-4321-4321-8321-123456789abc'
DOCUMENT = 'abcdef01-4321-4321-8321-123456789abc'
BINDING = 'a' * 32


def send(config, message):
    source, target = io.BytesIO(), io.BytesIO()
    write_message(source, message)
    source.seek(0)
    serve(config, 'chrome-extension://' + config['extension_id'] + '/', source, target)
    target.seek(0)
    return read_message(target)


def test_native_trace_survives_host_restart_without_inbox_or_private_payload(tmp_path):
    from experiments.chrome_handoff.capture_trace import read_trace

    path = tmp_path / 'inbox.sqlite3'
    config = dict(extension_id='a' * 32, pin=RESPONSE, inbox=str(path))
    event = dict(at_ms=time.time_ns() // 1_000_000, stage='decision', reason='no_streaming_seen',
                 response_id=RESPONSE, document_id=DOCUMENT, binding_id=BINDING,
                 text='confidential', lease='confidential', url='https://private.example')
    batch = dict(kind='capture_trace', events=[event])
    assert send(config, batch)['ok']
    assert send(config, batch)['ok']  # A previous ACK may have been lost.
    rows = read_trace(path, RESPONSE)
    assert len(rows) == 1
    assert (rows[0]['reason'], rows[0]['document_id'], rows[0]['binding_id']) == (
        'no_streaming_seen', DOCUMENT, BINDING)
    assert 'confidential' not in json.dumps(rows)
    assert not path.exists()


def test_route_joins_archive_execution_and_return_without_exporting_text(tmp_path):
    from cli_dispatcher.capture_route import capture_route
    from experiments.chrome_handoff.capture_trace import save_trace

    inbox = tmp_path / 'inbox.sqlite3'
    state = tmp_path / 'state'
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(inbox=str(inbox))), encoding='utf-8')
    store = NativeStore(inbox, RESPONSE)
    task = 'ffffffff-4321-4321-8321-123456789abc'
    now = time.time_ns() // 1_000_000
    envelope = dict(document_id=DOCUMENT, binding_id=BINDING, native_received_at_ms=now,
                    text='private prompt')
    result = dict(route_task_id=task, bridge_received_at_ms=now + 1,
                  dispatch_refusals=[dict(reason='executor_busy', at_ms=now)])
    with store.connect() as db:
        db.execute('INSERT INTO events_archive VALUES (?,?,?,?,?,?,?,?)',
                   (4, RESPONSE, RESPONSE, 'digest', json.dumps(envelope), 'sent',
                    json.dumps(result), now + 5))
    save_trace(inbox, [dict(at_ms=now - 1, stage='decision', reason='emitted',
                           response_id=RESPONSE, document_id=DOCUMENT, binding_id=BINDING)])
    path = state / 'multi_agent' / 'results' / 'agent'
    path.mkdir(parents=True)
    (path / (task + '.json')).write_text(json.dumps(dict(status='sent', text='private answer')),
                                        encoding='utf-8')
    path = state / 'gpt_return'
    path.mkdir()
    (path / 'queue.json').write_text(json.dumps(dict(items=[
        dict(task_id=task, status='sent', extension_timing_ms={'commit': now + 10})])),
        encoding='utf-8')
    report = capture_route(config, state, task)
    assert report['events'][0]['reason'] == 'emitted'
    assert report['inbox'][0]['inbox_id'] == 4
    assert report['inbox'][0]['dispatch_refusals'][0]['reason'] == 'executor_busy'
    assert report['tasks'][task]['status'] == 'sent'
    assert report['returns'][0]['stages_ms']['commit'] == now + 10
    assert 'private' not in json.dumps(report)


def test_trace_rotates_old_records_and_filters_document_and_binding(tmp_path, monkeypatch):
    from experiments.chrome_handoff import capture_trace

    monkeypatch.setattr(capture_trace, 'MAX_EVENTS', 3)
    path = tmp_path / 'inbox.sqlite3'
    now = time.time_ns() // 1_000_000
    base = dict(stage='decision', reason='streaming', response_id=RESPONSE,
                document_id=DOCUMENT, binding_id=BINDING, at_ms=now)
    capture_trace.save_trace(path, [dict(base, at_ms=now - capture_trace.RETENTION_MS - 1), base,
                                    dict(base, document_id=RESPONSE),
                                    dict(base, binding_id='b' * 32),
                                    dict(base, reason='stabilizing')])
    assert len(capture_trace.read_trace(path, RESPONSE)) == 3
    scoped = capture_trace.read_trace(path, RESPONSE, document=DOCUMENT, binding=BINDING)
    assert [row['reason'] for row in scoped] == ['stabilizing']
