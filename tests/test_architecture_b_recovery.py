"""Offline process-crash probe for the two Bridge architecture B boundaries."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing

import pytest

REPO = Path(__file__).resolve().parents[1]
WORK = REPO / 'work'
sys.path[:0] = [str(REPO), str(REPO / 'tests')]

from cli_dispatcher.desktop_production import make_production_service, ProductionService
from cli_dispatcher.delivery_dedupe import seen
from cli_dispatcher.delivery_notify import NotificationDispatcher
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.native_channel import commit_recreation
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.providers.codex_cli import CodexCliProvider
from cli_dispatcher.storage_root import ensure_production_root
from experiments.chrome_handoff import bridge_gate
from test_production_runtime import capture, request, PIN

CRASH = 73
SOURCE_ID = 'architecture-b-candidate'
ANSWER = 'architecture-b synthetic result'
POINTS = ('control', 'before_route', 'after_lane', 'after_ledger', 'after_pending',
          'after_result', 'after_reconciled', 'after_return_queued', 'after_send')


def read(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def record(root, name, **details):
    with (root / f'{name}.jsonl').open('a', encoding='utf-8') as file:
        file.write(json.dumps(details) + '\n')
        file.flush()
        os.fsync(file.fileno())


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def snapshot(root):
    prod = root / 'production'
    state = prod / 'state'
    with closing(sqlite3.connect(prod / 'experimental-inbox.sqlite3')) as db:
        event_rows = db.execute(
            'SELECT state,result,envelope FROM events WHERE response_id=? UNION ALL '
            'SELECT state,result,envelope FROM events_archive WHERE response_id=?', (SOURCE_ID, SOURCE_ID)
        ).fetchall()
    events = []
    for status, raw, envelope in event_rows:
        data = json.loads(raw or '{}')
        events.append(dict(status=status, task_id=data.get('route_task_id'),
                           reason=data.get('reason') or data.get('dispatch_reason'),
                           capture_body='Offline synthetic command' in json.loads(envelope)['text']))
    multi = state / 'multi_agent'
    lane_file = read(multi / 'lanes_queue.json', {})
    queued = [task for lane in lane_file.get('lanes', {}).values() for task in lane.get('queue', [])]
    returns = read(state / 'gpt_return/queue.json', {}).get('items', [])
    return dict(
        events=events,
        ledger=seen(state / 'delivery_seen.json', PIN, SOURCE_ID),
        lane=[dict(id=t['task_id'], source=t['source_id'], body=t['body']) for t in queued],
        transitions=[read(path)['task']['task_id'] for path in (multi / 'transitions').glob('*.json')],
        results=[dict(id=r['task_id'], status=r['status'], detail=r.get('detail'),
                      intent=r.get('return_intent_ns'),
                      full_answer=r.get('text') == ANSWER)
                 for f in (multi / 'results').rglob('*.json') if (r := read(f))],
        return_items=[dict(id=r['item_id'], task=r['task_id'], status=r['status'],
                           receipt=(r.get('extension_attempt') or {}).get('receipt')) for r in returns],
        executions=rows(root / 'executor.jsonl'),
        sends=rows(root / 'transport.jsonl'),
        offers=len(rows(root / 'offer.jsonl')),
        duplicate_captures=rows(root / 'recapture.jsonl'),
    )


def die(root, point):
    record(root, 'crash', point=point)
    os._exit(CRASH)


def boot(root, point, first, reconnect):
    prod = root / 'production'
    cfg = prod / 'config.json'
    NotificationDispatcher.task = lambda *_: None
    NotificationDispatcher.delivery = lambda *_: None
    ProductionService.automatic_cursor_view = lambda s, **_: s._gpt_return().view()
    ProductionService.refresh_codex_rate_limits = lambda *_: None
    ProductionService.refresh_cursor_rate_limits = lambda *_: None
    svc = make_production_service(prod)
    worker_gate = threading.Event()
    hub = svc._multi_agent()
    hub.probe_executor = lambda _: {'available': True}
    svc._codex_auto_executor.probe = lambda _: {'available': True}

    def send(_provider, _prompt, *, on_process, **_kwargs):
        if first and not worker_gate.wait(12):
            raise RuntimeError('Test worker gate timeout')
        task = hub._lanes['Fixture'].current
        mock = subprocess.Popen([sys.executable, '-c', f'import sys; sys.stdin.read(); print({ANSWER!r})'],
                                cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            record(root, 'executor', id=task.task_id, pid=mock.pid, source=task.source_id)
            on_process(mock.pid)
            answer, _ = mock.communicate('', timeout=8)
            assert mock.returncode == 0
        finally:
            if mock.poll() is None:
                mock.kill()
                mock.communicate(timeout=5)
        return TurnResult(text=answer.strip())

    CodexCliProvider.send = send
    def unexpected_dom(*_):
        raise AssertionError('The fixture has no external browser or provider')
    svc._gpt_return().read_answer = unexpected_dom
    try:
        if first:
            hub.register(alias='Fixture', project_id='project', repo=str(root / 'fake-repo'),
                         executor='codex')
        else:
            svc._restore_transfer_mode_prefs()
            assert svc._transfer_mode_prefs_path().is_relative_to(root)
        if first or reconnect:
            hello = request(cfg, dict(kind='hello', chat_id=PIN, document_id=f'fixture-{os.getpid()}'))
            assert hello['ok'], hello
            source = dict(lease=hello['lease'], binding_id=hello['binding_id'],
                          binding_epoch=hello['binding_epoch'], chat_id=PIN,
                          document_id=f'fixture-{os.getpid()}')
        else:
            source = read(root / 'synthetic-source.json')
        if first:
            (root / 'synthetic-source.json').write_text(json.dumps(source), encoding='utf-8')
            svc.arm_automatic_send()
            svc.arm_gpt_return()
            assert capture(cfg, source, SOURCE_ID)['ok']
            if point in ('before_route', 'after_lane'):
                route = hub.route
                def stop_at_route(*args, **kwargs):
                    if point == 'after_lane':
                        assert route(*args, **kwargs)['ok']
                    die(root, point)
                hub.route = stop_at_route
            elif point == 'after_ledger':
                remember = bridge_gate.remember
                def stop_at_ledger(*args, **kwargs):
                    assert remember(*args, **kwargs)
                    die(root, point)
                bridge_gate.remember = stop_at_ledger
            elif point == 'after_pending':
                hub.process_ready = lambda **_: die(root, point)
            elif point == 'after_result':
                store = hub.results.store
                def stop_at_result(**kwargs):
                    result = store(**kwargs)
                    if result.get('status') == 'sent':
                        die(root, point)
                    return result
                hub.results.store = stop_at_result
            elif point == 'after_reconciled':
                reconcile = svc._reconcile_multi_agent_pending
                def stop_after_reconcile(store, reports):
                    reconcile(store, reports)
                    if any(report.get('result') == 'sent' for report in reports):
                        die(root, point)
                svc._reconcile_multi_agent_pending = stop_after_reconcile
            elif point == 'after_return_queued':
                queue = svc._gpt_return().queue
                save_answer = queue.record_completed_answer
                def stop_after_return_queued(**kwargs):
                    assert save_answer(**kwargs)
                    die(root, point)
                queue.record_completed_answer = stop_after_return_queued
        else:
            reply = capture(cfg, source, SOURCE_ID)
            record(root, 'recapture', accepted=reply.get('ok'), error=reply.get('error'))
            assert not reply.get('ok'), reply

        def drain():
            end = time.monotonic() + 8
            while time.monotonic() < end:
                svc._dispatch_extension_inbox()
                if all(not lane.busy and not lane.queue for lane in hub._lanes.values()):
                    break
                time.sleep(0.035)
            svc._dispatch_extension_inbox()

        if first:
            svc._dispatch_extension_inbox()
            worker_gate.set()
        drain()
        deadline = time.monotonic() + 4
        if first and point in ('after_result', 'after_reconciled', 'after_return_queued'):
            while time.monotonic() < deadline:
                svc._dispatch_extension_inbox()
                time.sleep(0.035)
            raise AssertionError(f'Crash hook not reached: {point}')
        result = request(cfg, dict(source, kind='return_poll', insert_guard=True))
        assert result.get('ok'), result
        offer = result.get('offer')
        if offer is not None:
            record(root, 'offer', item=offer['item_id'])
            identity = {k: offer[k] for k in ('item_id', 'grant', 'payload_sha256')}
            prepared = request(cfg, dict(source, kind='return_prepare', **identity))
            assert prepared.get('prepared'), prepared
            committed = request(cfg, dict(source, kind='return_commit', **identity))
            assert committed.get('committed'), committed
            record(root, 'transport', item=offer['item_id'], pid=os.getpid())
            if first and point == 'after_send':
                die(root, point)
            ack = request(cfg, dict(source, kind='return_ack', outcome='sent',
                                    turn_id=f'fixture-turn-{os.getpid()}', **identity))
            assert ack.get('recorded'), ack
            assert request(cfg, dict(source, kind='return_poll', insert_guard=True))['offer'] is None
        elif first:
            raise AssertionError('Control or transport failpoint has no offer')
    finally:
        worker_gate.set()
        svc.close()


def run_child(root, phase, point, allow_crash=False):
    profile = root / 'isolated-profile'
    profile.mkdir(exist_ok=True)
    env = dict(os.environ, LOCALAPPDATA=str(profile), APPDATA=str(profile),
               CODEX_HOME=str(profile), USERPROFILE=str(profile), TEMP=str(profile), TMP=str(profile))
    result = subprocess.run([sys.executable, __file__, phase, str(root), point], cwd=REPO, env=env,
                            capture_output=True, timeout=32, text=True, errors='replace')
    want = CRASH if allow_crash else 0
    assert result.returncode == want, (point, phase, result.returncode, result.stdout, result.stderr)


def run_case(point, first_restart, intervene=None):
    WORK.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='architecture-b-', dir=WORK) as folder:
        scratch = Path(folder).resolve()
        root = scratch / point
        root.mkdir()
        (root / 'fake-repo').mkdir()
        prod = ensure_production_root(root / 'production')
        old = root / 'synthetic-config.json'
        old.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32, binding_id='b' * 32,
                                       inbox=str(root / 'unused.sqlite3'))))
        commit_recreation(old, prod, binding_id='c' * 32)
        run_child(root, 'start', point, allow_crash=point != 'control')
        before = snapshot(root)
        assert rows(root / 'crash.jsonl') == ([] if point == 'control' else [{'point': point}])
        if intervene:
            intervene(root, before)
        run_child(root, first_restart, point)
        restarted = snapshot(root)
        run_child(root, 'restart_reconnect', point)
        last = snapshot(root)
        assert len(last['events']) == 1 and last['events'][0]['capture_body']
        assert len(last['duplicate_captures']) == 2
        assert last['executions'] == restarted['executions']
        assert last['sends'] == restarted['sends']
        assert last['offers'] == restarted['offers']
        return before, restarted, last


@pytest.mark.parametrize('point', ['before_route', 'after_lane', 'after_ledger', 'after_pending'])
@pytest.mark.parametrize('first_restart', ['restart_same', 'restart_reconnect'])
def test_incoming_crash(point, first_restart):
    before, _, last = run_case(point, first_restart)
    if point != 'before_route':
        assert len(before['lane']) == 1 and not before['transitions']
        queued_id = before['lane'][0]['id']
    if first_restart == 'restart_reconnect' and point != 'after_pending':
        # A capture from the retired lease never starts. A saved task is retained in history.
        assert not last['executions'] and not last['sends']
        if point != 'before_route':
            assert [(r['id'], r['status']) for r in last['results']] == [(queued_id, 'quarantined')]
        return
    assert len(last['executions']) == len(last['sends']) == last['offers'] == 1, last
    receipt, = last['return_items']
    assert receipt['receipt'][0] == 'sent'
    assert last['events'][0]['status'] == 'sent'
    if point != 'before_route':
        assert last['executions'][0]['id'] == receipt['task'] == last['events'][0]['task_id'] == queued_id


@pytest.mark.parametrize('point', ['control', 'after_result', 'after_reconciled',
                                   'after_return_queued', 'after_send'])
def test_outgoing_crash(point):
    before, _, last = run_case(point, 'restart_reconnect')
    assert len(before['executions']) == len(last['executions']) == 1
    assert len(last['sends']) == last['offers'] == 1, last
    item, = last['return_items']
    if point == 'after_send':
        assert item['status'] == 'uncertain' and item['receipt'] is None
    else:
        assert item['status'] == item['receipt'][0] == 'sent'
    assert last['results'][0]['full_answer']
    assert last['events'][0]['status'] == 'sent'


@pytest.mark.parametrize('action', ['stop', 'rebind', 'cancelled', 'archived'])
def test_outgoing_intent_stays_fenced(action):
    def intervene(root, before):
        prod = root / 'production'
        if action == 'rebind':
            commit_recreation(root / 'synthetic-config.json', prod, binding_id='d' * 32)
        else:
            queue = GptReturnQueue(prod / 'state/gpt_return', extension=True)
            if action == 'stop':
                # Persist the same STOP cut-off that the service writes, before any projection.
                queue.cancel_all()
            else:
                queue.mark(before['return_items'][0]['id'], action)

    point = 'after_result' if action in ('stop', 'rebind') else 'after_return_queued'
    before, _, last = run_case(point, 'restart_reconnect', intervene)
    assert before['results'][0]['intent'] > 0
    assert last['results'][0]['intent'] == 0 and last['results'][0]['full_answer']
    assert len(last['executions']) == 1 and not last['sends'] and last['offers'] == 0
    if action in ('stop', 'rebind'):
        assert not last['return_items']
    else:
        assert [r['status'] for r in last['return_items']] == [action]


if __name__ == '__main__':
    phase, raw_root, point = sys.argv[1:]
    safe_root = Path(raw_root).resolve(strict=True)
    assert safe_root.parent.parent == WORK.resolve()
    assert safe_root.parent.name.startswith('architecture-b-')
    assert safe_root.name == point and point in POINTS
    assert phase in ('start', 'restart_same', 'restart_reconnect')
    boot(safe_root, point, first=phase == 'start', reconnect=phase == 'restart_reconnect')
