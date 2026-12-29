"""M0.4 through the Production factory, native framing, and HTTP relay."""
import hashlib
import io
import json
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

from cli_dispatcher import automatic_send_auth, gpt_return_auth
from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.multi_agent import MultiAgentHub
from cli_dispatcher.native_channel import ChannelError, commit_recreation
from cli_dispatcher.storage_root import ensure_production_root, migrate_bundle
from experiments.chrome_handoff import native_host
from experiments.chrome_handoff.native_store import NativeStore
from test_gpt_return_extension_integration import ORIGIN, PIN, settle_dispatch


def request(config, message):
    """Use the Windows manifest's wire path, with no manifest or registry install."""
    data = json.dumps(message).encode('utf-8')
    result = subprocess.run(
        [sys.executable, '-I', native_host.__file__, str(config), ORIGIN],
        input=struct.pack('<I', len(data)) + data, capture_output=True, timeout=15, check=True)
    assert not result.stderr
    return native_host.read_message(io.BytesIO(result.stdout))


def capture(config, source, response_id):
    text = '<<<CURSOR_TASK>>>\ntarget: Fixture\nOffline synthetic command\n<<<END_CURSOR_TASK>>>'
    now = time.time_ns() // 1_000_000
    return request(config, dict(source, kind='candidate', response_id=response_id, anchor_id='anchor',
                                text=text, complete=True, transition='streaming_to_complete',
                                completed_at_ms=now-500, detected_at_ms=now,
                                sha256=hashlib.sha256(text.encode()).hexdigest()))


def test_production_restart_and_native_delivery(tmp_path, monkeypatch):
    from cli_dispatcher.desktop_production import make_production_service

    root = tmp_path / 'production'
    old = tmp_path / 'old'
    old.mkdir()
    config = root / 'config.json'
    old_binding = 'b' * 32
    old_inbox = old / 'experimental-inbox.sqlite3'
    (old / 'config.json').write_text(json.dumps(dict(
        pin=PIN, extension_id='a' * 32, binding_id=old_binding, inbox=str(old_inbox))))
    store = NativeStore(old_inbox, PIN)
    with store.connect() as db:
        now = int(time.time() * 1000)
        db.execute("INSERT INTO events VALUES(1,?,?,?,?, 'captured','')", (
            PIN, 'migrated-old', 'unused', json.dumps(dict(
                response_id='migrated-old', binding_id=old_binding, native_received_at_ms=now))))
        db.execute("INSERT INTO events VALUES(2,?,?,?,'{}','uncertain','{}')", (PIN, 'ambiguous', 'unused'))
    repo = tmp_path / 'repo'
    repo.mkdir()
    old_state = old / 'state'
    old_hub = MultiAgentHub(old_state / 'multi_agent')
    old_hub.register(alias='Fixture', project_id='project', repo=str(repo), executor='codex')
    assert old_hub.route(parse_addressed_command(
        '@bridge\ntarget: Fixture\nPreviously queued\n@endbridge'),
        source_id='migrated-lane', gpt_binding=old_binding, gpt_pin=PIN)['ok']
    old_queue = GptReturnQueue(old_state / 'gpt_return', extension=True)
    old_queue.record_completed_answer(project_id='old', chat_id='old', task_id='old-answer',
                                      alias='old', gpt_binding=old_binding, text='must never send')
    old_queue.expect(project_id='old', chat_id='old-cursor', task_id='unanswered',
                     alias='old', gpt_binding=old_binding)
    migrate_bundle(old, old, root, require_inbox=True)
    commit_recreation(old / 'config.json', root, binding_id='c' * 32)
    counters = dict(executor=0, offers=0, transport=0)
    cursor_reads = []

    def deliver(task):
        counters['executor'] += 1
        return dict(status='sent', text='fixture answer')

    def attach(doc, pin=PIN):
        result = request(config, dict(kind='hello', chat_id=pin, document_id=doc))
        return dict(chat_id=pin, document_id=doc, lease=result['lease'],
                    binding_id=result['binding_id'], binding_epoch=result['binding_epoch'])

    def send_rpc(source, kind, **fields):
        reply = request(config, dict(source, kind=kind, **fields))
        if kind == 'return_poll' and reply.get('offer'):
            counters['offers'] += 1
        return reply

    def submit(source, offer):
        identity = {key: offer[key] for key in ('item_id', 'grant', 'payload_sha256')}
        assert send_rpc(source, 'return_prepare', **identity)['prepared']
        assert send_rpc(source, 'return_commit', **identity)['committed']
        # A fake browser's Send happens only after the actual relay permits it.
        counters['transport'] += 1
        assert send_rpc(source, 'return_ack', outcome='sent', turn_id='receipt', **identity)['recorded']

    automatic_send_auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    monkeypatch.setattr('cli_dispatcher.delivery_notify.NotificationDispatcher.delivery', lambda *_: None)
    monkeypatch.setattr('cli_dispatcher.desktop_production.ProductionService.automatic_cursor_view',
                        lambda service, **_: service._gpt_return().view())
    svc = make_production_service(root)
    try:
        assert svc.sandbox_root is None
        with pytest.raises(ChannelError, match='channel_owned_by_another_instance'):
            make_production_service(root)
        hub = svc._multi_agent()
        assert hub.registry.get('Fixture').repo == str(repo)
        hub.probe_executor = lambda _: dict(available=True)
        monkeypatch.setattr(svc, '_deliver_codex_task', deliver)
        svc._gpt_return().read_answer = cursor_reads.append
        svc._gpt_return().poll()
        source = attach('first')
        assert not capture(config, {k: v for k, v in source.items() if k != 'binding_epoch'}, 'unstamped')['ok']
        svc.arm_automatic_send()
        svc.arm_gpt_return()
        settle_dispatch(svc, 'refused')
        assert send_rpc(source, 'return_poll', insert_guard=True)['offer'] is None
        assert counters == dict(executor=0, offers=0, transport=0)
        assert cursor_reads == []
        assert capture(config, source, 'new')['ok']
        assert settle_dispatch(svc, 'sent') == 'sent'
        assert counters['executor'] == 1
        assert not capture(config, source, 'new')['ok']
        offer = send_rpc(source, 'return_poll', insert_guard=True)['offer']
        assert offer['binding_epoch'] == source['binding_epoch']
        submit(source, offer)
        svc.close()
        automatic_send_auth.reset_process_state()
        gpt_return_auth.reset_process_state()
        svc = make_production_service(root)
        svc._restore_transfer_mode_prefs()
        assert automatic_send_auth.status()['mode'] == 'on'
        assert gpt_return_auth.status()['armed']
        svc._gpt_return().poll()
        reconnected = attach('reconnected')
        assert reconnected['binding_epoch'] == source['binding_epoch']
        assert reconnected['lease'] != source['lease']
        assert not send_rpc(source, 'return_poll', insert_guard=True)['ok']
        assert send_rpc(reconnected, 'return_poll', insert_guard=True)['offer'] is None
        assert counters == dict(executor=1, offers=1, transport=1)
        assert {item['status'] for item in svc._gpt_return().queue.snapshot()['items']} == {'archived', 'sent'}

        # STOP revokes an already prepared response before a browser Send.
        queue = svc._gpt_return().queue
        for task_id in ('stop', 'rebind'):
            queue.record_completed_answer(project_id='project', chat_id='session', task_id=task_id,
                                          alias='Fixture', text='fixture answer',
                                          gpt_binding=reconnected['binding_id'],
                                          binding_epoch=reconnected['binding_epoch'])
            pending = send_rpc(reconnected, 'return_poll', insert_guard=True)['offer']
            identity = {key: pending[key] for key in ('item_id', 'grant', 'payload_sha256')}
            assert send_rpc(reconnected, 'return_prepare', **identity)['prepared']
            if task_id == 'stop':
                svc.stop_automatic_send()
                assert not send_rpc(reconnected, 'return_commit', **identity)['ok']
                assert svc._dispatch_extension_inbox() == 'disarmed'
                svc.arm_automatic_send()
                svc.arm_gpt_return()
            else:
                new_pin = '0bde37c4-f37f-45dd-833b-fc69339ccd72'
                assert request(config, dict(kind='rebind', chat_id=new_pin))['ok']
                assert not send_rpc(reconnected, 'return_commit', **identity)['ok']
                changed = attach('new-chat', new_pin)
                assert changed['binding_epoch'] == reconnected['binding_epoch'] + 1
                assert changed['binding_id'] != reconnected['binding_id']
                assert not capture(config, dict(changed, binding_epoch=reconnected['binding_epoch']),
                                   'stale-epoch')['ok']
                assert send_rpc(changed, 'return_poll', insert_guard=True)['offer'] is None
        assert counters == dict(executor=1, offers=3, transport=1)
        svc._multi_agent().probe_executor = lambda _: dict(available=True)
        monkeypatch.setattr(svc, '_deliver_codex_task', deliver)
        assert capture(config, changed, 'after-rebind')['ok']
        assert settle_dispatch(svc, 'sent') == 'sent'
        submit(changed, send_rpc(changed, 'return_poll', insert_guard=True)['offer'])
        assert counters == dict(executor=2, offers=4, transport=2)
        assert old_inbox.is_file()
    finally:
        svc.close()
        automatic_send_auth.reset_process_state()
        gpt_return_auth.reset_process_state()


def test_production_launcher_and_sandbox_channel_conflict(tmp_path):
    root = ensure_production_root(tmp_path / 'production')
    source = tmp_path / 'config.json'
    source.write_text(json.dumps(dict(pin=PIN, extension_id='a' * 32,
                                      inbox=str(tmp_path / 'unused.sqlite3'))))
    channel = tmp_path / 'native'
    commit_recreation(source, channel)
    launcher = Path(__file__).resolve().parents[1] / 'launch_production.py'
    completed = subprocess.run(
        [sys.executable, str(launcher), '--dry-ui', '--data-dir', str(root), '--inbox', str(channel)],
        capture_output=True, text=True, timeout=25, check=True)
    assert 'Production backend ready' in completed.stdout
    assert not (root / 'BRIDGE_R2_SANDBOX').exists()
    assert not (channel / 'return-endpoint.json').exists()
    from cli_dispatcher.desktop_production import make_production_service
    sandbox_install = launcher.parent / 'work' / 'chrome-handoff-install'
    with pytest.raises(ChannelError, match='sandbox_channel_conflict'):
        make_production_service(root, channel_dir=sandbox_install)


# ---------------- quarantine: preserve refused work ----------------

def test_refused_task_is_quarantined_not_dropped(tmp_path):
    """A task refused before any executor call must survive for review."""
    from cli_dispatcher.multi_agent import MultiAgentHub

    repo = tmp_path / 'repo'
    repo.mkdir()
    hub = MultiAgentHub(tmp_path / 'multi_agent')
    hub.register(alias='Fixture', project_id='project', repo=str(repo), executor='codex')
    calls = []
    hub.deliver = lambda task: (calls.append(task.source_id), dict(status='sent'))[1]
    hub.probe_executor = lambda _: dict(available=True)
    hub.admission = lambda task: 'unstamped_after_rebind'

    hub.route(parse_addressed_command(
        '@bridge\ntarget: Fixture\nMigrated work\n@endbridge'),
        source_id='migrated', gpt_binding='b' * 32, gpt_pin='0000c001-0000-4000-8000-00000000c001')

    hub.process_ready(wait=True)

    assert calls == [], 'a quarantined task must never reach an executor'
    rows = hub.quarantined()
    assert [row['source_id'] for row in rows] == ['migrated']
    assert rows[0]['reason'] == 'unstamped_after_rebind'
    assert rows[0]['body'].strip() == 'Migrated work'
    assert rows[0]['gpt_binding'] == 'b' * 32
    # Removed from the live queue: it must not run later either.
    assert all(not lane.queue for lane in hub._lanes.values())


def test_quarantine_is_durable_and_idempotent(tmp_path):
    from cli_dispatcher.multi_agent import MultiAgentHub

    repo = tmp_path / 'repo'
    repo.mkdir()
    hub = MultiAgentHub(tmp_path / 'multi_agent')
    hub.register(alias='Fixture', project_id='project', repo=str(repo), executor='codex')
    hub.admission = lambda task: 'unstamped_after_rebind'
    hub.route(parse_addressed_command(
        '@bridge\ntarget: Fixture\nMigrated work\n@endbridge'),
        source_id='migrated', gpt_binding='b' * 32, gpt_pin='0000c001-0000-4000-8000-00000000c001')
    hub.process_ready(wait=True)
    task_id = hub.quarantined()[0]['task_id']
    hub.quarantine(type('T', (), dict(
        task_id=task_id, project_id='project', chat_id='', alias='Fixture',
        source_id='migrated', executor='codex', repo=str(repo), body='again',
        digest='d', gpt_binding='b' * 32, binding_epoch=None))(), 'again')

    restarted = MultiAgentHub(tmp_path / 'multi_agent')
    rows = restarted.quarantined()
    assert len(rows) == 1, 'the same task must not be duplicated in quarantine'
    assert rows[0]['reason'] == 'unstamped_after_rebind', 'the first reason wins'
    # Nothing resumes on restart.
    assert all(not lane.queue for lane in restarted._lanes.values())


def test_quarantined_result_status_is_recorded(tmp_path):
    from cli_dispatcher.multi_agent import MultiAgentHub

    repo = tmp_path / 'repo'
    repo.mkdir()
    hub = MultiAgentHub(tmp_path / 'multi_agent')
    hub.register(alias='Fixture', project_id='project', repo=str(repo), executor='codex')
    hub.admission = lambda task: 'binding_retired'
    hub.route(parse_addressed_command(
        '@bridge\ntarget: Fixture\nMigrated work\n@endbridge'),
        source_id='migrated', gpt_binding='b' * 32, gpt_pin='0000c001-0000-4000-8000-00000000c001')
    hub.process_ready(wait=True)
    task_id = hub.quarantined()[0]['task_id']
    row = hub.results.get('project', task_id)
    assert row is not None
    assert row['status'] == 'quarantined'
    assert row['detail'] == 'binding_retired'
