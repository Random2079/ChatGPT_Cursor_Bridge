"""Isolated experimental extension tests. No Chrome installation or live agents."""
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from experiments.chrome_handoff.native_host import MAX_FRAME, read_message, serve
from experiments.chrome_handoff.native_store import NativeStore
from experiments.chrome_handoff.bridge_gate import dispatch_once
from experiments.chrome_handoff.prepare_install import prepare
from cli_dispatcher.automatic_send_auth import arm_once, reset_process_state, status, stop

PIN='6afdc505-8cb4-83eb-9181-3e14a23f63c8'
EXTENSION='a'*32
ROOT=Path(__file__).resolve().parents[1]
EXT=ROOT/'experiments/chrome_handoff/extension'


@pytest.fixture(autouse=True)
def disarmed():
    reset_process_state()
    yield
    reset_process_state()


def inbox(tmp_path):
    store=NativeStore(tmp_path/'inbox.sqlite3',PIN)
    lease=store.receive(dict(kind='hello',chat_id=PIN,document_id='doc-a'))['lease']
    now=int(time.time()*1000)
    text='@cursor\nOnly offline test'
    event=dict(kind='candidate',chat_id=PIN,document_id='doc-a',lease=lease,
        response_id='response-a',anchor_id='anchor',text=text,complete=True,
        transition='streaming_to_complete',completed_at_ms=now-600,detected_at_ms=now-100,
        sha256=hashlib.sha256(text.encode()).hexdigest())
    return store,event


def pair():
    return SimpleNamespace(journal=SimpleNamespace(find_blocking_operation=lambda:None),delivery_ledger=None)


def gate(store,event_id,cursor,p,*,owner_live_go=False,approved_event_id=None):
    return dispatch_once(store,event_id,cursor,journal=p.journal,ledger=p.delivery_ledger,
        owner_live_go=owner_live_go,approved_event_id=approved_event_id)


def test_capture_deduplicates_across_restart_and_invalidates_old_document(tmp_path):
    store,event=inbox(tmp_path)
    assert store.receive(event)['delivery']=='disabled'
    restarted=NativeStore(store.path,PIN)
    with pytest.raises(ValueError,match='duplicate'):restarted.receive(event)
    restarted.receive(dict(kind='hello',chat_id=PIN,document_id='doc-b'))
    with pytest.raises(ValueError,match='source_unverified'):
        restarted.receive(dict(event,response_id='new'))


def test_stopped_cursor_acp_event_cannot_restart(tmp_path):
    from cli_dispatcher.multi_agent import MultiAgentHub

    delivered = []

    def cancelled(task):
        delivered.append(task.task_id)
        stop()
        return {'status': 'stopped'}

    agent_root = tmp_path / 'agents'
    hub = MultiAgentHub(agent_root, deliver=cancelled, probe_executor=lambda _: {'available': True})
    session = '96504aa4-82e7-4df1-9385-b10acd01917d'
    hub.register(alias='CursorCLI', chat_id=session, repo=str(tmp_path), executor='cursor_cli', bound_at_ms=1)
    store, event = inbox(tmp_path)
    text = ('<<<CURSOR_TASK>>>\ntarget: CursorCLI\nmode: Agent\n'
            f'session: {session}\nOffline cancellation test\n<<<END_CURSOR_TASK>>>')
    event.update(text=text, sha256=hashlib.sha256(text.encode()).hexdigest())
    event_id = store.receive(event)['event_id']
    options = dict(journal=pair().journal, ledger=tmp_path / 'seen.json', owner_live_go=True,
                   approved_event_id=event_id, gpt_binding='test-binding')
    arm_once()
    assert dispatch_once(store, event_id, object(), multi_agent=hub, **options) == 'pending'
    deadline = time.monotonic() + 5
    reports = hub.drain_completions()
    while not reports and time.monotonic() < deadline:
        time.sleep(0.01)
        reports = hub.drain_completions()
    assert [report['result'] for report in reports] == ['stopped']
    assert len(delivered) == 1
    reset_process_state()
    arm_once()
    restarted = MultiAgentHub(agent_root, deliver=lambda _: pytest.fail('cancelled task relaunched'))
    assert dispatch_once(NativeStore(store.path, PIN), event_id, object(), multi_agent=restarted,
                         **options) == 'duplicate_or_uncertain'
    assert restarted.process_ready() == []


def test_full_inbox_archives_terminal_and_expired_on_rebind_preserving_identity(tmp_path):
    from experiments.chrome_handoff.native_host import rebind

    store, event = inbox(tmp_path)
    first = store.receive(event)['event_id']
    old = dict(event, native_received_at_ms=int(time.time()*1000)-16000)
    old.pop('lease')
    with store.connect() as db:
        db.execute("UPDATE events SET state='sent' WHERE id=?", (first,))
        for index in range(2, 129):
            db.execute("INSERT INTO events VALUES (?, ?, ?, 'digest', ?, ?, '')",
                       (index,PIN,f'historical-{index}',json.dumps(old),
                        'captured' if index in (2,128) else 'sent'))
        fresh = dict(old, native_received_at_ms=int(time.time()*1000))
        db.execute("UPDATE events SET envelope=? WHERE id=128",(json.dumps(fresh),))
    config = dict(pin=PIN, inbox=str(store.path), extension_id=EXTENSION)
    cfg = tmp_path/'config.json'
    cfg.write_text(json.dumps(config), encoding='utf-8')
    new_pin = '6234ed68-afb0-4633-9ae5-9ca0f7dc6370'
    rebind(config,cfg,store,dict(kind='rebind',chat_id=new_pin))
    new = NativeStore(store.path,new_pin)
    doc = dict(chat_id=new_pin, document_id='new-doc')
    lease = new.receive(dict(doc,kind='hello'))['lease']
    fresh_event = dict(event, **doc)
    assert new.receive(dict(fresh_event, lease=lease))['event_id'] == 129
    original_lease = store.receive(dict(kind='hello',chat_id=PIN,document_id='doc-a'))['lease']
    with pytest.raises(ValueError,match='duplicate_response_id'):
        store.receive(dict(event,lease=original_lease))
    with new.connect() as db:
        assert [r['id'] for r in db.execute('SELECT id FROM events ORDER BY id')] == [129]
        assert db.execute('SELECT count(*) FROM events_archive').fetchone()[0]==128
        assert db.execute('SELECT state FROM events_archive WHERE id=2').fetchone()[0]=='expired'


def test_archive_keeps_fresh_and_unresolved_rows(tmp_path):
    store,event = inbox(tmp_path)
    first = store.receive(event)['event_id']
    with store.connect() as db:
        db.execute("UPDATE events SET state='pending' WHERE id=?", (first,))
        store.archive_events(db, int(time.time()*1000)+100000)
        assert db.execute('SELECT state FROM events WHERE id=?',(first,)).fetchone()[0]=='pending'


def test_archives_automatically_on_capture_and_never_evicts_fresh_commands(tmp_path):
    store,event = inbox(tmp_path)
    first=store.receive(event)['event_id']
    with store.connect() as db:
        saved=db.execute('SELECT envelope FROM events WHERE id=?',(first,)).fetchone()[0]
        db.executemany("INSERT INTO events VALUES (?, ?, ?, 'digest', ?, 'captured', '')",
                       [(index,PIN,f'fresh-{index}',saved) for index in range(2,129)])
    with pytest.raises(ValueError,match='experimental_inbox_full'):
        store.receive(dict(event,response_id='new-event'))
    with store.connect() as db:
        assert db.execute('SELECT count(*) FROM events_archive').fetchone()[0]==0
        db.execute("UPDATE events SET state='sent' WHERE id=?",(first,))
    assert store.receive(dict(event,response_id='new-event'))['event_id']==129
    with store.connect() as db:
        assert db.execute('SELECT count(*) FROM events').fetchone()[0]==128
        assert db.execute('SELECT state FROM events_archive WHERE id=?',(first,)).fetchone()[0]=='sent'


def _wait_aliases(hub, expected, timeout=2.0):
    reports = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        reports.extend(hub.drain_completions())
        if {item.get('task', {}).get('alias') for item in reports} >= set(expected):
            break
        time.sleep(0.01)
    return reports


@pytest.mark.parametrize('collision,expected', [(False,'pending'),(True,'ambiguous_target')])
def test_bridge_routes_only_to_a_unique_explicit_target(tmp_path, collision, expected):
    from cli_dispatcher.multi_agent import MultiAgentHub

    delivered=[]
    hub=MultiAgentHub(tmp_path/'agents',probe_executor=lambda _: {'available':True},
                      deliver=lambda task: delivered.append(task.alias) or {'status':'sent'})
    for alias in (['Codex','Other','CODEX'] if collision else ['Codex','Other']):
        hub.register(alias=alias,repo=str(tmp_path/alias),executor='codex')
    hub.registry.set_default('Other')
    store,event=inbox(tmp_path)
    text='@bridge\ntarget: codex\nOnly offline test\n@endbridge'
    event.update(text=text,sha256=hashlib.sha256(text.encode()).hexdigest())
    event_id=store.receive(event)['event_id']
    arm_once()
    p=pair()
    assert dispatch_once(store,event_id,object(),journal=p.journal,ledger=p.delivery_ledger,
                         owner_live_go=True,approved_event_id=event_id,multi_agent=hub)==expected
    if collision:
        assert delivered == []
    else:
        _wait_aliases(hub, ['Codex'])
        assert delivered == ['Codex']


@pytest.mark.parametrize('explicit,expected', [('', 'Codex'), ('Other', 'Other')])
def test_selected_default_and_explicit_target_route_without_cursor(tmp_path, explicit, expected):
    from cli_dispatcher.multi_agent import MultiAgentHub
    delivered=[]
    hub=MultiAgentHub(tmp_path/'agents', probe_executor=lambda _a: {'available':True},
                      deliver=lambda task: delivered.append(task.alias) or {'status':'sent','text':'ok'})
    hub.register(alias='Codex', repo=str(tmp_path/'Codex'), executor='codex')
    hub.register(alias='Other', repo=str(tmp_path/'Other'), executor='codex')
    hub.registry.set_default('Codex')
    store,event=inbox(tmp_path)
    text='<<<CURSOR_TASK>>>\n'+(('target: '+explicit+'\n') if explicit else '')+'offline\n<<<END_CURSOR_TASK>>>'
    event.update(text=text,sha256=hashlib.sha256(text.encode()).hexdigest())
    event_id=store.receive(event)['event_id']
    arm_once()
    p=pair(); p.delivery_ledger=tmp_path/'seen.json'
    assert dispatch_once(store,event_id,object(),journal=p.journal,ledger=p.delivery_ledger,
                         owner_live_go=True,approved_event_id=event_id,multi_agent=hub)=='pending'
    _wait_aliases(hub, [expected])
    assert delivered == [expected]
    assert dispatch_once(store,event_id,object(),journal=p.journal,ledger=p.delivery_ledger,
                         owner_live_go=True,approved_event_id=event_id,multi_agent=hub)=='duplicate_or_uncertain'


def test_default_change_does_not_redirect_already_captured_event(tmp_path):
    from cli_dispatcher.multi_agent import MultiAgentHub
    hub=MultiAgentHub(tmp_path/'agents', probe_executor=lambda _a: {'available':True},
                      deliver=lambda _task: pytest.fail('must not deliver'))
    hub.register(alias='Codex', repo=str(tmp_path), executor='codex')
    store,event=inbox(tmp_path)
    event_id=store.receive(event)['event_id']
    hub.registry.set_default('Codex')
    with store.connect() as db:
        received=json.loads(db.execute('SELECT envelope FROM events WHERE id=?',(event_id,)).fetchone()['envelope'])['native_received_at_ms']
    hub.registry.default_selected_at_ms=received+1
    arm_once()
    p=pair(); p.delivery_ledger=tmp_path/'seen.json'
    assert dispatch_once(store,event_id,object(),journal=p.journal,ledger=p.delivery_ledger,
                         owner_live_go=True,approved_event_id=event_id,multi_agent=hub)=='executor_retargeted'


@pytest.mark.parametrize('changes',[
    dict(chat_id='different'),dict(complete=False),dict(sha256='wrong'),
    dict(anchor_id='response-a'),dict(transition='unknown'),dict(lease='wrong'),
    dict(response_id='bad id'),dict(text='ordinary discussion'),dict(detected_at_ms=0),
    dict(cookies='must not accept extra data'),
])
def test_receiver_rejects_unproven_events(tmp_path,changes):
    store,event=inbox(tmp_path)
    with pytest.raises(ValueError):store.receive(dict(event,**changes))
    with store.connect() as db:assert db.execute('SELECT COUNT(*) FROM events').fetchone()[0]==0


def frame(data):
    raw=json.dumps(data).encode();return struct.pack('<I',len(raw))+raw


def test_native_protocol_origin_and_frame_bounds(tmp_path):
    config=dict(extension_id=EXTENSION,pin=PIN,inbox=str(tmp_path/'native.sqlite3'))
    with pytest.raises(ValueError,match='origin'):
        serve(config,'chrome-extension://'+'b'*32+'/',io.BytesIO(),io.BytesIO())
    assert not Path(config['inbox']).exists()
    source=io.BytesIO(frame(dict(kind='hello',chat_id=PIN,document_id='doc')));target=io.BytesIO()
    serve(config,'chrome-extension://'+EXTENSION+'/',source,target)
    target.seek(0);assert read_message(target)['delivery']=='disabled'
    for bad in [b'x',struct.pack('<I',MAX_FRAME+1),struct.pack('<I',10)+b'{}']:
        with pytest.raises(ValueError):read_message(io.BytesIO(bad))


def test_native_busy_sqlite_replies_with_a_framed_error(tmp_path):
    store, _ = inbox(tmp_path)
    config = dict(pin=PIN, extension_id=EXTENSION, inbox=str(store.path))
    for timeout_case in ('hello', 'rebind'):
        output = io.BytesIO()
        config_path = tmp_path / 'config.json'
        config_path.write_text(json.dumps(config), encoding='utf-8')
        message = dict(kind=timeout_case, chat_id=PIN)
        if timeout_case == 'hello':
            message['document_id'] = 'another-doc'
        db = sqlite3.connect(store.path)
        try:
            db.execute('BEGIN IMMEDIATE')
            serve(config, 'chrome-extension://'+EXTENSION+'/', io.BytesIO(frame(message)),
                  output, config_path)
        finally:
            db.close()
        assert read_message(io.BytesIO(output.getvalue())) == dict(ok=False, error='inbox_busy')


def test_native_rejects_an_expired_or_superseded_rebind(tmp_path):
    store, _ = inbox(tmp_path)
    orig = dict(pin=PIN, extension_id=EXTENSION, inbox=str(store.path), binding_id='original')
    config_path = tmp_path / 'config.json'
    config_path.write_text(json.dumps(orig), encoding='utf-8')
    another = '6234ed68-afb0-4633-9ae5-9ca0f7dc6370'
    def request(pin, deadline):
        config = json.loads(config_path.read_text(encoding='utf-8'))
        output = io.BytesIO()
        serve(config, 'chrome-extension://'+EXTENSION+'/', io.BytesIO(frame(
            dict(kind='rebind', chat_id=pin, deadline_ms=deadline))), output, config_path)
        return read_message(io.BytesIO(output.getvalue()))
    now = time.time_ns() // 1_000_000
    assert request(another, now-1)['error'] == 'native_timeout'
    assert request(PIN, now+6000)['ok']
    assert request(another, now+5900)['error'] == 'binding_changed'
    saved = json.loads(config_path.read_text(encoding='utf-8'))
    assert (saved['pin'], saved['binding_id']) == (PIN, 'original')


def _host_frames(config, frames):
    import sys
    result = subprocess.run(
        [sys.executable, '-I', str(ROOT / 'experiments/chrome_handoff/native_host.py'),
         str(config), 'chrome-extension://' + EXTENSION + '/'],
        input=b''.join(frame(item) for item in frames), capture_output=True, check=True, timeout=10,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    source = io.BytesIO(result.stdout)
    replies = []
    while True:
        reply = read_message(source)
        if reply is None:
            return replies
        replies.append(reply)


def test_task_block_passes_native_messaging_and_is_delivered_to_cursor(tmp_path):
    """The new format crosses the real host, then the same gate the backend uses."""
    inbox_path = tmp_path / 'native.sqlite3'
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(extension_id=EXTENSION, pin=PIN, inbox=str(inbox_path))))
    hello = _host_frames(config, [dict(kind='hello', chat_id=PIN, document_id='doc-a')])
    assert hello[0]['delivery'] == 'disabled'
    text = 'Привет\n<<<CURSOR_TASK>>>\nОткрой файл\nи правь\n<<<END_CURSOR_TASK>>>\nконец'
    now = int(time.time() * 1000)
    candidate = dict(
        kind='candidate', chat_id=PIN, document_id='doc-a', lease=hello[0]['lease'],
        response_id='response-block', anchor_id='anchor-block', text=text, complete=True,
        transition='streaming_to_complete', completed_at_ms=now - 600, detected_at_ms=now - 100,
        sha256=hashlib.sha256(text.encode()).hexdigest())
    captured = _host_frames(config, [candidate])
    assert captured[0]['ok'] is True and captured[0]['status'] == 'recorded_offline'
    broken = dict(candidate, response_id='response-broken',
                  text='<<<CURSOR_TASK>>>\nбез конца',
                  sha256=hashlib.sha256('<<<CURSOR_TASK>>>\nбез конца'.encode()).hexdigest())
    refused = _host_frames(config, [broken])
    assert refused[0] == dict(ok=False, error='incomplete_or_invalid_command')
    store = NativeStore(inbox_path, PIN)
    with store.connect() as db:
        rows = db.execute('SELECT response_id, state, envelope FROM events').fetchall()
    assert [row['response_id'] for row in rows] == ['response-block']
    assert json.loads(rows[0]['envelope'])['text'] == text

    class Cursor:
        last_result = 'sent'

        def verify(self):
            return True

        def deliver_auto(self, body, permit=None, trace_id=None):
            self.body = body
            self.trace_id = trace_id
            self.last_result = 'sent'

    cursor = Cursor()
    arm_once()
    assert gate(store, captured[0]['event_id'], cursor, pair(),
                owner_live_go=True, approved_event_id=captured[0]['event_id']) == 'sent'
    assert cursor.body == 'Открой файл\nи правь' and cursor.trace_id == 'response-block'


def test_native_host_runs_isolated_as_real_framed_subprocess(tmp_path):
    import sys
    config=tmp_path/'config.json'
    config.write_text(json.dumps(dict(extension_id=EXTENSION,pin=PIN,inbox=str(tmp_path/'native.sqlite3'))))
    result=subprocess.run([sys.executable,'-I',str(ROOT/'experiments/chrome_handoff/native_host.py'),
        str(config),'chrome-extension://'+EXTENSION+'/'],
        input=frame(dict(kind='hello',chat_id=PIN,document_id='doc')),capture_output=True,check=True,timeout=10,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert read_message(io.BytesIO(result.stdout))['delivery']=='disabled'


def test_old_journal_uncertain_is_not_bypassed(tmp_path):
    store,event=inbox(tmp_path);event_id=store.receive(event)['event_id'];p=pair()
    p.journal.find_blocking_operation=lambda:object();arm_once()
    assert gate(store,event_id,object(),p,owner_live_go=True,approved_event_id=event_id)=='journal_pending_or_uncertain'


def test_response_seen_by_the_shared_ledger_is_never_replayed(tmp_path):
    from cli_dispatcher.delivery_dedupe import remember
    store,event=inbox(tmp_path);event_id=store.receive(event)['event_id'];p=pair()
    p.delivery_ledger=tmp_path/'delivery_seen.json'
    assert remember(p.delivery_ledger,PIN,event['response_id']) is True
    arm_once()
    assert gate(store,event_id,object(),p,owner_live_go=True,approved_event_id=event_id)=='already_seen_by_other_source'
    assert status()['mode']=='once'


def test_new_command_is_captured_locally_without_cursor_delivery(tmp_path):
    """A command seen after baseline is archived. Cursor is not called without Live GO."""
    store, event = inbox(tmp_path)
    historical = 'anchor'
    with store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM events').fetchone()[0] == 0
    recorded = store.receive(event)
    assert recorded['delivery'] == 'disabled'
    assert recorded['status'] == 'recorded_offline'
    with store.connect() as db:
        rows = db.execute('SELECT response_id, state FROM events').fetchall()
    assert [(row['response_id'], row['state']) for row in rows] == [('response-a', 'captured')]
    assert historical not in {row['response_id'] for row in rows}

    class NeverCursor:
        def verify(self):
            pytest.fail('must not touch Cursor')

        def deliver_auto(self, *_args, **_kwargs):
            pytest.fail('must not deliver')

    assert gate(store, recorded['event_id'], NeverCursor(), pair()) == 'offline_only'
    with store.connect() as db:
        assert db.execute('SELECT state FROM events').fetchone()['state'] == 'captured'
    assert not (tmp_path / 'network_floor.json').exists()


def test_delivery_stays_offline_until_one_shot_and_stop_blocks_it(tmp_path):
    store,event=inbox(tmp_path);event_id=store.receive(event)['event_id'];p=pair()
    class NeverCursor:
        def verify(self):pytest.fail('must not touch Cursor')
    assert gate(store,event_id,NeverCursor(),p)=='offline_only'
    stop()
    assert gate(store,event_id,NeverCursor(),p,owner_live_go=True,approved_event_id=event_id)=='source_conflict_or_stop'
    assert status()['mode']=='disarmed'


@pytest.mark.parametrize('click,final,blocks',[
    (dict(ok=True,clicked=True), 'sent', False),
    # Eval threw / no structured reply: truly unknown -> blocking uncertain tombstone.
    (RuntimeError('cdp lost'), 'uncertain', True),
    # Structured clicked:false proves Send was never pressed -> non-blocking refused.
    (dict(ok=False,clicked=False,reason='no Send Now after insert'), 'refused', False),
])
def test_production_cursor_gate_one_attempt_and_restart_tombstone(tmp_path,click,final,blocks):
    from tests.test_automatic_cursor import cursor,chat
    store,event=inbox(tmp_path);event_id=store.receive(event)['event_id']
    chosen,page,_=cursor(tmp_path/'cursor-choice.json',[chat()],
        {'insert':dict(ok=True),'click':click})
    chosen.select(chat()['key']);arm_once()
    result=gate(store,event_id,chosen,pair(),owner_live_go=True,approved_event_id=event_id)
    assert result==final
    assert chosen.inserts==chosen.sends==1 and status()['mode']=='disarmed'
    restarted=NativeStore(store.path,PIN);arm_once()
    assert gate(restarted,event_id,chosen,pair(),owner_live_go=True,approved_event_id=event_id)=='duplicate_or_uncertain'
    assert chosen.inserts==chosen.sends==1
    if blocks:
        restart_source = restarted.receive(dict(kind='hello',chat_id=PIN,document_id='new-doc'))
        assert restart_source['ok'] is True
        with pytest.raises(ValueError,match='pending_or_uncertain'):
            restarted.receive(dict(event, response_id='other-answer',
                                   lease=restart_source['lease'], document_id='new-doc'))
    else:
        # A proven not-sent (refused) never wedges the inbox: a new hello is accepted.
        if final=='refused':
            assert restarted.receive(dict(kind='hello',chat_id=PIN,document_id='new-doc'))['ok'] is True


@pytest.mark.parametrize('condition',['pin','stop','reload','cursor','approval'])
def test_bridge_rechecks_scope_stop_source_and_exact_approval(tmp_path,condition):
    store,event=inbox(tmp_path);event_id=store.receive(event)['event_id'];p=pair()
    class Cursor:
        def verify(self):return False
        def deliver_auto(self,*_,**__):pytest.fail('no delivery allowed')
    approved=event_id
    if condition=='pin':
        with store.connect() as db:
            row=db.execute('SELECT envelope FROM events WHERE id=?',(event_id,)).fetchone()
            event=json.loads(row['envelope']);event['chat_id']='different'
            db.execute('UPDATE events SET envelope=? WHERE id=?',(json.dumps(event),event_id))
    if condition=='stop':stop()
    if condition=='reload':store.receive(dict(kind='hello',chat_id=PIN,document_id='doc-b'))
    if condition=='approval':approved=event_id+1
    if condition!='stop':arm_once()
    assert gate(store,event_id,Cursor(),p,owner_live_go=True,approved_event_id=approved)!='sent'
    with store.connect() as db:
        assert db.execute('SELECT state FROM events').fetchone()[0]=='captured'


def test_stop_invalidates_native_lease_without_removing_history(tmp_path):
    store,event=inbox(tmp_path);event_id=store.receive(event)['event_id']
    store.receive(dict(kind='stop',chat_id=PIN,document_id='doc-a',lease=event['lease']))
    arm_once()
    assert gate(store,event_id,object(),pair(),owner_live_go=True,approved_event_id=event_id)=='pin_content_or_age_unproven'


def test_prepare_writes_only_reviewable_install_artifacts(tmp_path):
    output=prepare(EXTENSION,PIN,tmp_path/'install')
    manifest=json.loads((output/'native-host.json').read_text())
    assert manifest['allowed_origins']==['chrome-extension://'+EXTENSION+'/']
    assert not (output/'experimental-inbox.sqlite3').exists()
    extension=json.loads((EXT/'manifest.json').read_text())
    assert 'host_permissions' not in extension and 'content_scripts' not in extension
    assert set(extension['permissions'])=={'activeTab','storage','scripting','webNavigation','alarms','nativeMessaging'}
    assert 'HKEY_CURRENT_USER' in (output/'register-host.reg').read_text(encoding='utf-16')


def test_bridge_gate_keeps_accepting_while_two_codex_run_and_third_waits(tmp_path):
    """GPT inbox → bridge_gate must not HOL-block on sync Codex; max_parallel holds."""
    from cli_dispatcher.automatic_send_auth import arm_on
    from cli_dispatcher.inbox_recovery import recover_pending
    from cli_dispatcher.multi_agent import MultiAgentHub

    holds = {alias: threading.Event() for alias in ('CodexA', 'CodexB')}
    started = []
    finished = []

    def deliver(task):
        started.append(task.alias)
        if task.alias in holds:
            holds[task.alias].wait(timeout=3)
        finished.append(task.alias)
        return {'status': 'sent', 'text': 'offline-' + task.alias}

    root = tmp_path / 'agents'
    hub = MultiAgentHub(root, probe_executor=lambda _: {'available': True}, deliver=deliver)
    for alias in ('CodexA', 'CodexB', 'CodexC'):
        hub.register(alias=alias, repo=str(tmp_path / alias), project_id='p-' + alias, executor='codex')

    store = NativeStore(tmp_path / 'inbox.sqlite3', PIN)
    lease = store.receive(dict(kind='hello', chat_id=PIN, document_id='doc-a'))['lease']
    ledger = tmp_path / 'seen.json'
    journal = pair().journal
    arm_on()
    event_ids = []
    dispatch_ms = []
    for index, alias in enumerate(('CodexA', 'CodexB', 'CodexC'), start=1):
        now = int(time.time() * 1000)
        text = (f'<<<CURSOR_TASK>>>\ntarget: {alias}\nlong offline {alias}\n<<<END_CURSOR_TASK>>>')
        event = dict(kind='candidate', chat_id=PIN, document_id='doc-a', lease=lease,
                     response_id=f'response-{alias}', anchor_id='anchor', text=text, complete=True,
                     transition='streaming_to_complete', completed_at_ms=now - 600,
                     detected_at_ms=now - 100, sha256=hashlib.sha256(text.encode()).hexdigest())
        event_id = store.receive(event)['event_id']
        event_ids.append(event_id)
        began = time.monotonic()
        outcome = dispatch_once(store, event_id, object(), journal=journal, ledger=ledger,
                                owner_live_go=True, approved_event_id=event_id, multi_agent=hub)
        dispatch_ms.append(time.monotonic() - began)
        assert outcome == 'pending', (alias, outcome)
    assert max(dispatch_ms) < 0.75
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and len(started) < 2:
        time.sleep(0.01)
    assert set(started) == {'CodexA', 'CodexB'}
    assert hub._lanes['CodexC'].queue and not hub._lanes['CodexC'].busy
    assert sum(1 for lane in hub._lanes.values() if lane.busy) == 2

    # Restart keeps the waiting FIFO item; in-flight rows stay with inbox recovery.
    restored = MultiAgentHub(root, probe_executor=lambda _: {'available': True},
                             deliver=lambda task: finished.append(task.alias) or {'status': 'sent'})
    assert [task.alias for task in restored._lanes['CodexC'].queue] == ['CodexC']
    assert recover_pending(store, restored, ledger) == []

    holds['CodexA'].set()
    holds['CodexB'].set()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and 'CodexC' not in finished:
        restored.process_ready(wait=False)
        time.sleep(0.02)
    assert 'CodexC' in finished
    with store.connect() as db:
        states = {row['id']: row['state'] for row in db.execute('SELECT id,state FROM events')}
    assert all(states[event_id] == 'pending' for event_id in event_ids)


def test_extension_tracker_and_worker_offline():
    script=ROOT/'experiments/chrome_handoff/test_extension.cjs'
    subprocess.run(['node',str(script)],cwd=ROOT/'desktop_ui',check=True,timeout=20,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
