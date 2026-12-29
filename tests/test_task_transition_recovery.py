import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.multi_agent import MultiAgentHub

BODY = 'Synthetic full task. ' * 60
COMMAND = '@bridge\ntarget: Fixture\n' + BODY + '\n@endbridge'


def crash(root, point):
    def deliver(_):
        (root / 'executed').write_text('1')
        return {'status': 'sent', 'text': 'durable answer'}

    hub = MultiAgentHub(root, deliver=deliver, probe_executor=lambda _: {'available': True},
                       admission=(lambda _: 'epoch_stale') if point.startswith('quarantine') else None)
    if point in ('before_journal', 'after_journal'):
        start = hub._journal_claim

        def claim(task):
            if point == 'after_journal':
                start(task)
            os._exit(73)

        hub._journal_claim = claim
    elif point == 'after_dequeue':
        hub._spawn_lane_worker = lambda *_: os._exit(73)
    elif point == 'after_executor':
        hub.results.store = lambda **_: os._exit(73)
    elif point == 'after_result':
        hub._finish_claim = lambda *_: os._exit(73)
    else:
        original = hub.quarantine

        def quarantine(*args):
            if point == 'quarantine_written':
                original(*args)
            os._exit(73)

        hub.quarantine = quarantine
    hub.process_ready(wait=False, join_timeout=8)
    raise SystemExit(2)


@pytest.mark.parametrize('point', [
    'before_journal', 'after_journal', 'after_dequeue', 'quarantine_start',
    'quarantine_written', 'after_executor', 'after_result',
])
def test_process_death_at_transition(tmp_path, point):
    hub = MultiAgentHub(tmp_path)
    hub.register(alias='Fixture', project_id='project', repo=str(tmp_path), executor='codex')
    task = hub.route(parse_addressed_command(COMMAND), source_id='fixture', gpt_binding='old')
    assert task['ok']
    proc = subprocess.run([sys.executable, __file__, str(tmp_path), point],
                          cwd=Path(__file__).resolve().parents[1], timeout=20)
    assert proc.returncode == 73
    replay = []
    for _ in range(2):
        resumed = MultiAgentHub(tmp_path, deliver=lambda t: replay.append(t.task_id))
        existing = resumed.results.get('project', task['task_id'])
        if point == 'before_journal':
            assert [row.body for row in resumed._lanes['Fixture'].queue] == [BODY.strip()]
        else:
            assert not resumed._lanes['Fixture'].queue
            assert existing is not None
            resumed.process_ready()
            if point == 'after_result':
                assert existing['status'] == 'sent' and existing['text'] == 'durable answer'
            else:
                assert existing['status'] == 'quarantined'
                assert [row['body'] for row in resumed.quarantined()] == [BODY.strip()]
        assert resumed.route(parse_addressed_command(COMMAND), source_id='fixture', gpt_binding='old')['result'] == 'duplicate'
    assert replay == []
    assert (tmp_path / 'executed').exists() == (point in ('after_executor', 'after_result'))


def test_pid_identity_legacy_and_pid_reuse(tmp_path):
    from cli_dispatcher.delivery_dedupe import remember
    from cli_dispatcher.inbox_recovery import legacy_pending_tasks, recover_pending
    from cli_dispatcher.process_identity import process_creation
    from experiments.chrome_handoff.native_store import NativeStore

    pin = '0000c001-0000-4000-8000-00000000c001'
    store = NativeStore(tmp_path / 'inbox.sqlite3', pin)
    hub = MultiAgentHub(tmp_path / 'hub')
    hub.register(alias='Fixture', project_id='project', repo=str(tmp_path), executor='codex')
    token = process_creation(os.getpid())
    assert token
    ledger = tmp_path / 'seen.json'
    with store.connect() as db:
        for i, created in enumerate((None, token, 'old-' + token), 1):
            ident = f'fixture-{i}'
            remember(ledger, pin, ident)
            hub.results.store(project_id='project', chat_id='', task_id=ident, alias='Fixture',
                              status='answered', text='terminal result')
            meta = dict(route_task_id=ident, target='Fixture', project_id='project', owner_pid=os.getpid())
            if created:
                meta['owner_created'] = created
            db.execute("INSERT INTO events VALUES(1+?,?,?,?,?,'pending',?)",
                       (i, pin, ident, 'digest', '{}', json.dumps(meta)))
    assert recover_pending(store, hub, ledger) == [4]
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'inbox': str(tmp_path / 'inbox.sqlite3'), 'pin': pin}))
    assert legacy_pending_tasks(config) == {'fixture-1'}
    with store.connect() as db:
        assert [row[0] for row in db.execute('SELECT state FROM events ORDER BY id')] == [
            'pending', 'pending', 'sent']


if __name__ == '__main__':
    run_root, failpoint = sys.argv[1:]
    crash(Path(run_root), failpoint)
