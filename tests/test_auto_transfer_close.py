"""Synthetic failure records + fake read-only inspector. Never real apps/sends."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest
from bridge.send_journal import SendJournal, SendResult
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.auto_transfer import OfflineAutoTransfer, OfflineMailbox, sha
from cli_dispatcher.auto_transfer_close import UnsentClosure


@pytest.fixture
def setup(tmp_path):
    state=tmp_path/'state'/'auto_transfer_cdp'/'state.json';state.parent.mkdir(parents=True)
    journal_path=tmp_path/'journal.sqlite3';journal=SendJournal(journal_path)
    payload='test payload\n\nexact';task='old-task';command='native-message'
    source=SimpleNamespace(journal_identity='chatgpt|pin=gpt')
    target=SimpleNamespace(journal_identity='cursor|port=9226|target=window|chat=cursor')
    op=journal.begin_send(source=source,recipient=target,raw_source_response=command+'\n@Cursor\n'+payload,send_payload=payload)
    journal.mark_adapter_started(op)
    journal.mark_unresolved(op,result=SendResult.UNCERTAIN,exception_text="Cursor send failed: {'ok': False, 'reason': 'composer_changed_before_click', 'clicked': False}")
    journal.close()
    data=dict(version=1,state='uncertain',operation_id=task,command_id=command,command_sha256=sha(payload),
        used_payloads=[sha(payload)],seen=[command],recipient='Cursor',error='uncertain',
        history=[dict(event='owner_consent',operation_id=task),dict(event='consume',message_id=command)])
    write_state(state,json.dumps(data))
    chosen=dict(gpt_pin='gpt',cursor_pin='cursor',cursor_target_id='window')
    facts=dict(pin='cursor',native_pin_verified=True,draft_exact=True,history_complete=True,payload_absent=True,
        ids_absent=True,idle=True,draft_sha256=sha(payload),history_sha256='old-history')
    inspected=[];busy=[False]
    def inspect(*args):inspected.append(args);return deepcopy(facts)
    def guard():
        if busy[0]:raise ValueError('busy')
    def new():return UnsentClosure(state,journal_path,lambda:deepcopy(chosen),inspect,guard)
    return SimpleNamespace(path=state,journal=journal_path,payload=payload,task=task,op=op,facts=facts,chosen=chosen,
        inspected=inspected,busy=busy,new=new,close=new())


def record(s):
    db=sqlite3.connect(s.journal);db.row_factory=sqlite3.Row
    try:return dict(db.execute('SELECT * FROM send_operations WHERE operation_id=?',(s.op,)).fetchone())
    finally:db.close()


def lane(s):return json.loads(s.path.read_text())


def test_preview_is_readonly_and_confirmation_is_separate(setup):
    s=setup;before=(s.path.read_bytes(),s.journal.read_bytes())
    p=s.close.prepare();assert len(s.inspected)==1
    assert before==(s.path.read_bytes(),s.journal.read_bytes())
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],False)
    assert before==(s.path.read_bytes(),s.journal.read_bytes())
    result=s.close.confirm(p['preview_id'],True)
    assert result['closure_outcome']=='abandoned' and not result['live_available']
    assert len(s.inspected)==2 and record(s)['result']=='abandoned'
    d=lane(s);assert d['state']=='stopped' and d['history'][-1]['attempt_id']==s.op
    assert {s.task,s.op}<=set(d['abandoned_operation_ids']) and sha(s.payload) in d['used_payloads']
    assert record(s)['send_payload']==s.payload and 'clicked' in record(s)['exception_text']
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)


@pytest.mark.parametrize('field',['native_pin_verified','draft_exact','history_complete','payload_absent','ids_absent','idle'])
def test_insufficient_evidence_preserves_uncertain(setup,field):
    s=setup;s.facts[field]=False;before=(s.path.read_bytes(),s.journal.read_bytes())
    with pytest.raises(ValueError):s.close.prepare()
    assert before==(s.path.read_bytes(),s.journal.read_bytes())


def test_changed_state_or_pin_and_fresh_delivery_are_refused(setup):
    s=setup;p=s.close.prepare();s.chosen['cursor_pin']='other'
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)
    s.chosen['cursor_pin']='cursor';p=s.close.prepare();s.facts['payload_absent']=False
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)
    assert lane(s)['state']=='uncertain' and record(s)['manual_outcome'] is None


def test_stop_and_restart_never_restore_permission(setup):
    s=setup;p=s.close.prepare();s.close.cancel()
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)
    fresh=s.new()
    with pytest.raises(ValueError):fresh.confirm(p['preview_id'],True)
    assert lane(s)['state']=='uncertain'


def test_stop_during_fresh_verification_preserves_both_stores(setup):
    s=setup;p=s.close.prepare()
    def stop(*a):s.close.cancel();return deepcopy(s.facts)
    s.close.inspect_cursor=stop
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)
    assert lane(s)['state']=='uncertain' and record(s)['result']=='uncertain'


def test_first_write_failure_does_not_touch_journal(setup,monkeypatch):
    s=setup;p=s.close.prepare()
    def fail(*a):raise OSError('disk full')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_close.write_state',fail)
    with pytest.raises(OSError):s.close.confirm(p['preview_id'],True)
    assert lane(s)['state']=='uncertain' and record(s)['manual_outcome'] is None


def test_journal_failure_keeps_durable_block_and_explicit_resume(setup,monkeypatch):
    s=setup;p=s.close.prepare();original=SendJournal.manual_resolve
    def fail(*a,**k):raise OSError('journal locked')
    monkeypatch.setattr(SendJournal,'manual_resolve',fail)
    with pytest.raises(OSError):s.close.confirm(p['preview_id'],True)
    assert lane(s)['state']=='finalizing_unsent' and record(s)['result']=='uncertain'
    monkeypatch.setattr(SendJournal,'manual_resolve',original)
    fresh=s.new();p=fresh.prepare();assert record(s)['result']=='uncertain'
    fresh.confirm(p['preview_id'],True)
    assert lane(s)['state']=='stopped' and record(s)['result']=='abandoned'


def test_crash_after_journal_commit_resumes_without_second_resolution(setup,monkeypatch):
    s=setup;p=s.close.prepare();original=write_state;writes=[]
    def fail_final(path,text):
        writes.append(text)
        if len(writes)==2:raise OSError('final JSON failed')
        return original(path,text)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_close.write_state',fail_final)
    with pytest.raises(OSError):s.close.confirm(p['preview_id'],True)
    assert lane(s)['state']=='finalizing_unsent' and record(s)['result']=='abandoned'
    monkeypatch.setattr('cli_dispatcher.auto_transfer_close.write_state',original)
    def no_second(*a,**k):raise AssertionError('must not resolve twice')
    monkeypatch.setattr(SendJournal,'manual_resolve',no_second)
    fresh=s.new();p=fresh.prepare();fresh.confirm(p['preview_id'],True)
    assert len([h for h in lane(s)['history'] if h['event']=='owner_abandoned_unsent'])==1


def test_stop_after_journal_commit_leaves_block_until_explicit_new_confirmation(setup,monkeypatch):
    s=setup;p=s.close.prepare();original=SendJournal.manual_resolve
    def stop(*a,**k):
        result=original(*a,**k);s.close.cancel();return result
    monkeypatch.setattr(SendJournal,'manual_resolve',stop)
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)
    assert record(s)['result']=='abandoned' and lane(s)['state']=='finalizing_unsent'
    core=OfflineAutoTransfer(s.path.parent,OfflineMailbox('offline:gpt'),OfflineMailbox('offline:cursor'))
    try:
        assert core.stop()['state']=='finalizing_unsent'
        with pytest.raises(ValueError):core.prepare('@Cursor\nnew task while finalizing')
    finally:core.close()
    fresh=s.new();p=fresh.prepare();fresh.confirm(p['preview_id'],True)
    assert lane(s)['state']=='stopped'


def test_old_payload_and_operation_id_are_permanently_refused_after_restart(setup,monkeypatch):
    s=setup;p=s.close.prepare();s.close.confirm(p['preview_id'],True)
    core=OfflineAutoTransfer(s.path.parent,OfflineMailbox('offline:gpt'),OfflineMailbox('offline:cursor'))
    try:
        with pytest.raises(ValueError):core.prepare('@Cursor\n'+s.payload)
        monkeypatch.setattr('cli_dispatcher.auto_transfer.uuid.uuid4',lambda:s.task)
        with pytest.raises(ValueError):core.prepare('@Cursor\nnew independent task')
        core.preview=dict(operation_id=s.task)
        with pytest.raises(ValueError):core.allow(s.task,True,gpt_pin='offline:gpt',cursor_pin='offline:cursor')
    finally:core.close()


def test_busy_and_postclick_failure_never_qualify(setup):
    s=setup;s.busy[0]=True
    with pytest.raises(ValueError):s.close.prepare()
    s.busy[0]=False;db=sqlite3.connect(s.journal)
    db.execute('UPDATE send_operations SET exception_text=? WHERE operation_id=?',("Cursor send failed: {'clicked': True, 'reason': 'composer_changed_before_click'}",s.op));db.commit();db.close()
    with pytest.raises(ValueError):s.close.prepare()


def test_compare_and_swap_refuses_journal_change_during_verification(setup):
    s=setup;p=s.close.prepare()
    def tamper(*a):
        db=sqlite3.connect(s.journal);db.execute('UPDATE send_operations SET exception_text=? WHERE operation_id=?',('changed after preview',s.op));db.commit();db.close()
        return deepcopy(s.facts)
    s.close.inspect_cursor=tamper
    with pytest.raises(Exception):s.close.confirm(p['preview_id'],True)
    assert record(s)['manual_outcome'] is None and lane(s)['state']=='uncertain'


def test_expired_preview_and_lane_change_are_refused(setup):
    s=setup;p=s.close.prepare();s.close.preview['expires']=0
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)
    p=s.close.prepare()
    def change(*a):
        data=lane(s);data['error']='new evidence';write_state(s.path,json.dumps(data))
        return deepcopy(s.facts)
    s.close.inspect_cursor=change
    with pytest.raises(ValueError):s.close.confirm(p['preview_id'],True)
    assert record(s)['result']=='uncertain' and lane(s)['error']=='new evidence'


def test_actual_service_rpc_restart_stop_and_separate_owner_confirmation(setup):
    from cli_dispatcher.desktop_service import DesktopService,DesktopApi
    s=setup
    def forbidden(*a,**k):raise AssertionError('No model/provider call')
    service=DesktopService(s.path.parent.parent,[],forbidden,'',is_fixture=False,chrome_session_id='gpt')
    live=SimpleNamespace(engine=None,worker=None,auth=None,error='',observe=lambda:None,
        snapshot=lambda:dict(state='disconnected',preview=None),close=lambda:None)
    service.auto_transfer_live=live;service.auto_unsent_close=s.close
    s.close.guard=service._unsent_close_guard
    api=DesktopApi(service)
    try:
        assert api.get_auto_transfer_live_state()['data']['state']=='uncertain'
        p=api.prepare_auto_transfer_unsent()['data']
        assert record(s)['result']=='uncertain'
        assert api.cancel_auto_transfer_unsent()['ok']
        assert not api.finish_auto_transfer_unsent(p['preview_id'],True)['ok']
        p=api.prepare_auto_transfer_unsent()['data']
        assert not api.finish_auto_transfer_unsent(p['preview_id'],False)['ok']
        result=api.finish_auto_transfer_unsent(p['preview_id'],True)
        assert result['ok'] and result['data']['closure_outcome']=='abandoned'
        assert service.auto_transfer_live is None and record(s)['result']=='abandoned'
        assert not api.finish_auto_transfer_unsent(p['preview_id'],True)['ok']
        # Poll/restart with no engine must restore the authoritative terminal state,
        # never the old transport error or a permission to send.
        service.auto_transfer_live=live
        live.snapshot=lambda:dict(state='disconnected',error='old composer error',preview=None)
        state=api.get_auto_transfer_live_state()['data']
        assert state['state']=='stopped' and state['closure_outcome']=='abandoned'
        assert not state['error'] and not state['permitted'] and not state['live_available']
    finally:service.close()


@pytest.mark.parametrize('change',['delivered','draft_changed','busy','unknown_history','wrong_pin'])
def test_production_readonly_inspector_rejects_bad_facts(tmp_path,monkeypatch,change):
    from contextlib import nullcontext
    from cli_dispatcher.auto_transfer_close import inspect_cursor_unsent
    # Exercise real indexed SQLite queries and evidence checks; only CDP is fake.
    root=tmp_path/'Cursor'/'User'/'globalStorage';root.mkdir(parents=True)
    db=sqlite3.connect(root/'state.vscdb');db.execute('CREATE TABLE cursorDiskKV(key TEXT PRIMARY KEY,value TEXT)')
    model=dict(composerId='pin',hasLoaded=True,status='completed',generatingBubbleIds=[],queueItems=[])
    if change=='wrong_pin':model['composerId']='other'
    if change=='busy':model['generatingBubbleIds']=['streaming']
    bubble=dict(type=1,text='payload' if change=='delivered' else 'old text',bubbleId='b')
    if change=='unknown_history':bubble['type']=999
    db.executemany('INSERT INTO cursorDiskKV VALUES (?,?)',[
        ('composerData:pin',json.dumps(model)),('bubbleId:pin:b',json.dumps(bubble))]);db.commit();db.close()
    monkeypatch.setenv('APPDATA',str(tmp_path))
    monkeypatch.setattr('bridge.cdp.discover.list_cursor_workbenches',lambda p:[SimpleNamespace(target_id='target',ws_url='fake')])
    class Client:
        def __init__(self,*a,**k):pass
        def close(self):pass
        def evaluate(self,script,**k):
            assert 'readPromptText' in script and 'Input.insertText' not in script
            return dict(verified=True,draft='changed' if change=='draft_changed' else 'payload',busy=False,texts=['old'])
    monkeypatch.setattr('bridge.cdp.client.SyncCdp',Client)
    monkeypatch.setattr('bridge.cdp.background.background_page',lambda c:nullcontext())
    if change in ('unknown_history','wrong_pin'):
        with pytest.raises(ValueError):inspect_cursor_unsent(dict(cursor_pin='pin',cursor_target_id='target'),'payload','task','attempt')
    else:
        evidence=inspect_cursor_unsent(dict(cursor_pin='pin',cursor_target_id='target'),'payload','task','attempt')
        assert not all(evidence[k] for k in ('draft_exact','payload_absent','idle'))
