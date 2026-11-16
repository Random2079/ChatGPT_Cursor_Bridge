"""CDP-shaped transcripts and DOM fixtures; no real browser or sends."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from types import SimpleNamespace

import pytest
from bridge.adapters.base import AdapterAmbiguity
from bridge.cdp.discover import ChatTarget
from bridge.send_journal import SendJournal
from bridge.host_send_gate import HostSendDenied, register_auto_transfer_grant, bound_submit
from cli_dispatcher.auto_transfer_cdp import CdpAutoTransfer, CdpEndpoint, PinnedCdp, snapshot_js
from cli_dispatcher.desktop_service import DesktopService, DesktopApi


def row(id,role,text):return dict(id=id,role=role,text=text)


class FakeEndpoint:
    def __init__(self,target,owner):
        self.target,self.owner=target,owner;self.pin=target.kind+'-pin'
        self.messages=[];self.deliveries=[];self.journal_identity=self.pin
        self.data=dict(ok=True,pin=self.pin,streaming=False,draft='',rows=[row('baseline','assistant','Old message')])
        self.dispatch=None;self.fail=False
    def read(self):
        if self.data['pin']!=self.pin:raise AdapterAmbiguity('pin mismatch')
        return deepcopy(self.data)
    def deliver(self,text,dispatch,on_adapter_start=None):
        from cli_dispatcher.auto_transfer import GptReturnHeld
        auth=self.owner.auth
        self.owner.check_legacy()
        if self.target.kind=='chatgpt':
            # Auto Transfer GPT return: draft insert only — never a sent user turn.
            if self.data.get('draft'):
                raise GptReturnHeld('awaiting_action','Черновик Main непустой; ответ сохранён в Bridge')
            auth.leg,auth.return_payload='gpt',text
            if on_adapter_start:on_adapter_start()
            with bound_submit(auth,payload=text):
                auth.consume(text,'cdp_chatgpt.py')
                if self.fail:raise TimeoutError('CDP result lost after insert')
                self.data['draft']=text
                self.deliveries.append(text)
            self.gpt_return_status='draft_inserted'
            self.dispatch=dispatch
            return
        if on_adapter_start:on_adapter_start()
        with bound_submit(auth,payload=text):
            auth.consume(text,'cdp_cursor.py')
            self.deliveries.append(text)
            if self.fail:raise TimeoutError('CDP result lost after click')
        self.dispatch=dispatch
        self.data['rows'].append(row('ack-'+dispatch,'user',text))
    def refresh_report(self):
        from cli_dispatcher.auto_transfer import Message
        after=self.data['rows'][2:]
        self.messages=[Message(self.pin,r['id'],i,r['role'],r['text'],not self.data['streaming'],self.dispatch) for i,r in enumerate(after)]
    def close(self):pass


@pytest.fixture
def setup(tmp_path,monkeypatch):
    targets=[ChatTarget(9222,'g','GPT','https://chatgpt.com/c/chatgpt-pin','ws://fake-g','chatgpt'),
             ChatTarget(9226,'c','Cursor','file://workbench','ws://fake-c','cursor')]
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.list_chatgpt_chats',lambda _:targets[:1])
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.list_cursor_targets',lambda _:targets[1:])
    def forbidden(*args,**kwargs):raise AssertionError('Project Loop/CLI must stay unused')
    s=DesktopService(tmp_path/'state',[],forbidden,'',is_fixture=False,chrome_session_id='chatgpt-pin')
    s.auto_transfer_live=CdpAutoTransfer(tmp_path/'lane',legacy_check=lambda pin:True,
        endpoint_factory=FakeEndpoint,journal=SendJournal(tmp_path/'shared.sqlite3'))
    lane=s.auto_transfer_live;api=DesktopApi(s)
    assert api.connect_auto_transfer_live('chatgpt:g','cursor:c')['ok']
    assert api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',True)['ok']
    yield s,api,lane
    lane.cancel.set()
    if lane.auth:lane.auth.revoke()
    if lane.worker:lane.worker.join(5)
    s.busy=False;s.close()


def preview(api,lane,text='@Cursor\nExact task'):
    lane.gpt.data['rows'].append(row('new','assistant',text))
    assert api.get_auto_transfer_live_state()['data']['preview'] is None
    return api.get_auto_transfer_live_state()['data']['preview']


def start(api,p):return api.start_auto_transfer_live(p['operation_id'],True,p['gpt_pin'],p['cursor_pin'])


def wait(predicate):
    end=time.monotonic()+5
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.02)
    raise AssertionError('offline worker timed out')


def test_cached_cursor_chat_can_be_read_but_cannot_be_sent(setup):
    s,api,lane=setup
    lane.cursor.data['surface']='cached'
    p=preview(api,lane)
    assert p and not p.get('permitted',False)
    assert not start(api,p)['ok'] and not lane.cursor.deliveries and not lane.gpt.deliveries


def test_one_cdp_pair_exact_report_and_no_next_task(setup):
    s,api,lane=setup;p=preview(api,lane)
    assert not lane.cursor.deliveries
    assert not api.start_auto_transfer_live(p['operation_id'],False,p['gpt_pin'],p['cursor_pin'])['ok']
    assert start(api,p)['ok']
    wait(lambda:lane.engine.data['state']=='waiting_cursor')
    assert lane.cursor.deliveries==['Exact task']
    lane.cursor.data['streaming']=True
    lane.cursor.data['rows'].append(row('report','assistant','@Cursor\nExact report — not another task'))
    time.sleep(.45);assert not lane.gpt.deliveries
    lane.cursor.data['streaming']=False
    wait(lambda:not s.busy)
    assert lane.engine.data['state']=='complete'
    assert lane.gpt.deliveries==['@Cursor\nExact report — not another task']
    assert lane.auth.revoked
    lane.gpt.data['rows'].append(row('next','assistant','@Cursor\nDo more'))
    api.get_auto_transfer_live_state();assert len(lane.cursor.deliveries)==1
    assert not start(api,p)['ok']


@pytest.mark.parametrize('fault',['pin','draft','streaming','text'])
def test_changed_preview_never_sends(setup,fault):
    s,api,lane=setup;p=preview(api,lane)
    if fault=='pin':lane.gpt.data['pin']='wrong'
    elif fault=='text':lane.gpt.data['rows'][-1]['text']='@Cursor\nChanged'
    else:lane.gpt.data[fault]=True if fault=='streaming' else 'my draft'
    assert not start(api,p)['ok']
    assert not lane.cursor.deliveries and not lane.gpt.deliveries


def test_old_turns_unfinished_and_plain_discussion_not_routed(setup):
    s,api,lane=setup
    assert api.get_auto_transfer_live_state()['data']['preview'] is None
    lane.gpt.data['rows'].append(row('ordinary','assistant','Mention @Cursor in discussion'))
    api.get_auto_transfer_live_state();api.get_auto_transfer_live_state()
    assert lane.engine.preview is None
    lane.gpt.data['streaming']=True
    lane.gpt.data['rows'].append(row('stream','assistant','@Cursor\nNew task'))
    api.get_auto_transfer_live_state();api.get_auto_transfer_live_state()
    assert lane.engine.preview is None


@pytest.mark.parametrize('leg',['cursor','chatgpt'])
def test_delivery_uncertain_blocks_restart_no_retry(setup,leg):
    s,api,lane=setup;p=preview(api,lane)
    endpoint=lane.cursor if leg=='cursor' else lane.gpt;endpoint.fail=True
    assert start(api,p)['ok']
    if leg=='chatgpt':
        wait(lambda:lane.engine.data['state']=='waiting_cursor')
        lane.cursor.data['rows'].append(row('report','assistant','Report'))
    wait(lambda:not s.busy)
    assert lane.engine.data['state']=='uncertain'
    before=list(endpoint.deliveries)
    assert not start(api,p)['ok']
    assert endpoint.deliveries==before
    assert lane.journal.find_blocking_operation() is not None


def test_stop_and_legacy_blocker_preserved(setup):
    s,api,lane=setup;p=preview(api,lane)
    lane.legacy_check=lambda _:False
    assert not start(api,p)['ok'] and not lane.cursor.deliveries
    lane.legacy_check=lambda _:True
    assert start(api,p)['ok']
    assert not api.stop_auto_transfer_live('other')['ok']
    assert api.stop_auto_transfer_live(p['operation_id'])['ok']
    wait(lambda:not s.busy)
    assert lane.auth.revoked and not lane.gpt.deliveries


def test_host_registration_cannot_be_called_from_transport(setup):
    s,api,lane=setup;p=preview(api,lane)
    auth=lane.authorize(p['operation_id'],True,p['gpt_pin'],p['cursor_pin'])
    with pytest.raises(HostSendDenied):register_auto_transfer_grant(auth)
    with pytest.raises(HostSendDenied):
        with bound_submit(auth,payload='Exact task'):pass


def test_live_grant_cannot_authorize_cli_wrong_payload_or_revoked_send(setup,monkeypatch):
    from bridge.host_send_gate import require_bound_grant, assert_granted_submit
    s,api,lane=setup;p=preview(api,lane)
    monkeypatch.setattr(lane,'launch',lambda on_done:None)
    assert start(api,p)['ok']
    with pytest.raises(RuntimeError):
        with bound_submit(lane.auth,payload='Different task'):pass
    with bound_submit(lane.auth,payload='Exact task'):
        with pytest.raises(HostSendDenied):require_bound_grant()
        with pytest.raises(RuntimeError):assert_granted_submit('Exact task')  # Not the pinned CDP adapter.
    lane.auth.revoke()
    with pytest.raises(HostSendDenied):
        with bound_submit(lane.auth,payload='Exact task'):pass


def test_shared_pending_survives_controller_restart_and_is_not_cleared(setup):
    s,api,lane=setup
    journal_path=lane.journal.path
    op=lane.journal.begin_send(source=lane.gpt,recipient=lane.cursor,raw_source_response='old',send_payload='old')
    directory=lane.directory
    lane.close()
    restored=CdpAutoTransfer(directory,legacy_check=lambda _:True,endpoint_factory=FakeEndpoint,journal=SendJournal(journal_path))
    s.auto_transfer_live=restored
    with pytest.raises(ValueError):restored.connect('chatgpt:g','cursor:c')
    assert restored.journal.find_blocking_operation().operation_id==op


def test_pinned_cdp_guards_every_evaluation_and_forbids_bring_to_front():
    calls=[]
    raw=SimpleNamespace(evaluate=lambda expression,**kwargs:calls.append(expression) or {'ok':True},call=lambda *a,**k:None)
    endpoint=SimpleNamespace(owner=SimpleNamespace(cancel=__import__('threading').Event(),auth=None),kind='cursor',pin='exact-chat')
    proxy=PinnedCdp(raw,endpoint)
    proxy.evaluate('(()=>({ok:true}))()')
    assert 'exact-chat' in calls[0] and 'bridge_auto_snapshot_v1' in calls[0]
    with pytest.raises(AdapterAmbiguity):proxy.call('Page.bringToFront',{})
    endpoint.owner.cancel.set()
    with pytest.raises(AdapterAmbiguity):proxy.evaluate('1')


def test_explicit_reconnect_to_new_gpt_target_does_not_reuse_readiness_pin(setup,monkeypatch):
    s,api,lane=setup
    shared_path=lane.journal.path
    directory=lane.directory
    assert lane.gpt.pin=='chatgpt-pin'
    assert api.disconnect_auto_transfer_live()['ok']
    targets=[ChatTarget(9222,'g-new','New GPT','https://chatgpt.com/c/new-pin','ws://fake-new','chatgpt'),
             ChatTarget(9226,'c','Cursor','file://workbench','ws://fake-c','cursor')]
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.list_chatgpt_chats',lambda _:targets[:1])
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.list_cursor_targets',lambda _:targets[1:])
    checked=[]
    def endpoint(t,owner):
        ep=FakeEndpoint(t,owner)
        if t.kind=='chatgpt':ep.pin=ep.data['pin']='new-pin'
        return ep
    new=CdpAutoTransfer(directory,legacy_check=lambda pin:checked.append(pin) or True,
        endpoint_factory=endpoint,journal=SendJournal(shared_path))
    s.auto_transfer_live=new
    result=api.connect_auto_transfer_live('chatgpt:g-new','cursor:c')
    assert result['ok'] and result['data']['gpt_pin']=='new-pin'
    assert checked==['new-pin','new-pin']  # connect and its automatic baseline; the old pin is not reused
    assert s.chrome_session_id=='chatgpt-pin'  # Existing Project Loop pin remains independent.
    assert not new.gpt.deliveries and not new.cursor.deliveries and new.engine.grant is None


def test_initial_bind_rejects_navigation_between_target_selection_and_snapshot(monkeypatch):
    closed=[]
    data=dict(ok=True,pin='different-chat',streaming=False,draft='',rows=[row('a','assistant','A')])
    raw=SimpleNamespace(call=lambda *a,**k:None,evaluate=lambda *a,**k:data)
    adapter=SimpleNamespace(_cdp=raw,close=lambda:closed.append(True))
    monkeypatch.setattr('cli_dispatcher.providers.chrome_adapter.DispatcherChatGPTAdapter',lambda target:adapter)
    target=ChatTarget(9222,'g','Chosen','https://chatgpt.com/c/selected-chat','ws://fake','chatgpt')
    owner=SimpleNamespace(cancel=__import__('threading').Event(),auth=None)
    with pytest.raises(AdapterAmbiguity,match='expected=selected-chat; actual=different-chat'):
        CdpEndpoint(target,owner)
    assert closed==[True]


@pytest.mark.parametrize('pending',[False,True])
def test_picker_switch_discards_only_memory_preview_and_preserves_journal(setup,tmp_path,monkeypatch,pending):
    from cli_dispatcher.auto_transfer_chats import AutoChatCatalog
    s,api,old=setup
    old.engine.prepare('@Cursor\nUnconfirmed old task')
    journal_path=old.journal.path
    old_id=old.journal.begin_send(source=old.gpt,recipient=old.cursor,raw_source_response='old-pending',send_payload='old') if pending else None
    c=AutoChatCatalog(tmp_path/'picker.json')
    c.remember('https://chatgpt.com/c/chatgpt-pin','Chosen GPT')
    c.cursor=[dict(key='cursor-chat:c:cursor-pin',pin='cursor-pin',available=True,target_id='c')]
    opened=[]
    monkeypatch.setattr(c,'open_gpt',lambda key,**kw:opened.append(key) or ('chatgpt:g','chatgpt-pin'))
    monkeypatch.setattr(c,'choose_cursor',lambda key:('cursor:c','cursor-pin'))
    s.auto_chat_catalog=c
    replacement=CdpAutoTransfer(old.directory,legacy_check=lambda _:True,endpoint_factory=FakeEndpoint,journal=SendJournal(journal_path))
    def lane():
        if s.auto_transfer_live is None:s.auto_transfer_live=replacement
        return s.auto_transfer_live
    monkeypatch.setattr(s,'_get_auto_transfer_live',lane)
    result=api.select_auto_transfer_chats('gpt:chatgpt-pin','cursor-chat:c:cursor-pin')
    assert result['ok'] is (not pending)
    assert opened==([] if pending else ['gpt:chatgpt-pin'])
    assert not replacement.auth
    if pending:
        record=replacement.journal.find_blocking_operation()
        assert record.operation_id==old_id and record.phase in ('pending','inflight')
    else:
        assert replacement.engine.preview is None
        assert replacement.engine.grant is None
        assert result['data']['selection']['gpt_pin']=='chatgpt-pin'
    assert s.chrome_session_id=='chatgpt-pin'


def test_picker_is_refused_during_active_work_without_open_or_switch(setup,monkeypatch):
    s,api,lane=setup
    s.busy=True
    try:assert not api.select_auto_transfer_chats('gpt:any','cursor:any')['ok']
    finally:s.busy=False
    assert not lane.gpt.deliveries and not lane.cursor.deliveries


def test_picker_checks_selected_native_cursor_id_after_selection(setup):
    s,api,lane=setup
    api.disconnect_auto_transfer_live()
    # Endpoint factory returns cursor-pin; owner selected another native chat.
    replacement=CdpAutoTransfer(lane.directory,legacy_check=lambda _:True,endpoint_factory=FakeEndpoint,journal=SendJournal(lane.journal.path))
    s.auto_transfer_live=replacement
    with pytest.raises(ValueError,match='Cursor-чат изменился'):
        replacement.connect('chatgpt:g','cursor:c',expected_cursor_pin='different-chat')
    assert replacement.engine is None and replacement.auth is None


def test_slow_chat_discovery_does_not_hold_existing_stop_lock(setup,monkeypatch):
    import threading
    s,api,lane=setup;entered=threading.Event();release=threading.Event();result=[]
    def slow():
        entered.set();assert release.wait(3)
        return dict(gpt=[],cursor=[],errors=[])
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:SimpleNamespace(refresh=slow))
    worker=threading.Thread(target=lambda:result.append(api.list_auto_transfer_chats(True)))
    worker.start()
    try:
        assert entered.wait(2)
        acquired=s.lock.acquire(timeout=.2)
        assert acquired
        if acquired:s.lock.release()
    finally:release.set();worker.join(3)
    assert result[0]['ok']


def test_auto_binding_preserves_current_baseline_and_preview(setup,monkeypatch):
    s,api,lane=setup;p=preview(api,lane)
    calls=[]
    catalog=SimpleNamespace(open_gpt=lambda key,**kw:calls.append((key,kw)) or ('chatgpt:g','chatgpt-pin'),
        choose_cursor=lambda key:('cursor:c','cursor-pin'),view=lambda:dict(gpt=[],cursor=[]))
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:catalog)
    before=lane.engine
    result=api.auto_connect_auto_transfer_chats('gpt:chatgpt-pin:g','cursor-chat:c:cursor-pin')
    assert result['ok'],result
    assert lane.engine is before and result['data']['preview']==p
    assert calls==[('gpt:chatgpt-pin:g',dict(auto_start=True))]
    assert not lane.gpt.deliveries and not lane.cursor.deliveries and not lane.auth


def test_cursor_verification_error_does_not_erase_fresh_gpt_pin_or_enable_send(setup,monkeypatch):
    s,api,lane=setup
    def fail(*a,**k):raise ValueError('Cursor выбранная панель не подтверждена')
    catalog=SimpleNamespace(open_gpt=lambda key,**kw:('chatgpt:g','chatgpt-pin'),choose_cursor=fail,
        view=lambda:dict(gpt=[],cursor=[]),ensure_profile=lambda:None,
        _probe=lambda t:dict(ok=True,pin='chatgpt-pin',draft='',streaming=False))
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:catalog)
    assert not api.auto_connect_auto_transfer_chats('gpt:chatgpt-pin:g','cursor-chat:c:cursor-pin')['ok']
    assert s.auto_transfer_binding['confirmed_gpt_pin']=='chatgpt-pin'
    assert s.auto_transfer_binding['confirmed_cursor_pin'] is None
    assert s.auto_transfer_binding['connection_error_domain']=='cursor'
    stub=SimpleNamespace(engine=None,error='',observe=lambda:None,snapshot=lambda:dict(state='disconnected',preview=None,live_available=False))
    monkeypatch.setattr(s,'_get_auto_transfer_live',lambda:stub)
    monkeypatch.setattr('bridge.cdp.discover.list_chatgpt_chats',lambda p:[ChatTarget(9222,'g','GPT','https://chatgpt.com/c/chatgpt-pin','ws://g','chatgpt')])
    state=api.get_auto_transfer_live_state()['data']
    assert state['confirmed_gpt_pin']=='chatgpt-pin' and not state['live_available'] and state['preview'] is None


def test_auto_baseline_skips_history_at_connect_and_restores_without_replay(setup):
    from cli_dispatcher.auto_transfer import sha
    s,api,old=setup;path=old.journal.path;old.close()
    def factory(t,owner):
        ep=FakeEndpoint(t,owner)
        if t.kind=='chatgpt':
            ep.data['rows']=[row('old','assistant','Old message'),row('test-two','assistant','@Cursor\nTest number 2')]
        return ep
    lane=CdpAutoTransfer(old.directory.parent/'fresh-lane',legacy_check=lambda _:True,endpoint_factory=factory,journal=SendJournal(path))
    s.auto_transfer_live=lane
    result=lane.connect('chatgpt:g','cursor:c')
    assert result['observing'] and not result['baseline_required'] and result['baseline_anchor']=='test-two' and not result['permitted']
    assert sha('Test number 2') in lane.engine.data['baseline_ignored_payloads']
    before=lane.engine.path.read_bytes()
    assert not api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',False)['ok']
    assert lane.engine.path.read_bytes()==before
    lane.gpt.data['rows'].append(row('reposted-test-two','assistant','@Cursor\nTest number 2'))
    lane.observe();lane.observe();assert lane.engine.preview is None
    lane.gpt.data['rows'].append(row('fresh','assistant','@Cursor\nA new bounded task'))
    lane.observe();lane.observe();assert lane.engine.preview['payload']=='A new bounded task'
    saved=len(lane.engine.data['observation_baselines']);lane.close()
    def restarted(t,owner):
        ep=factory(t,owner)
        if t.kind=='chatgpt':ep.data['rows'].append(row('fresh','assistant','@Cursor\nA new bounded task'))
        return ep
    lane=CdpAutoTransfer(old.directory.parent/'fresh-lane',legacy_check=lambda _:True,endpoint_factory=restarted,journal=SendJournal(path))
    s.auto_transfer_live=lane
    result=lane.connect('chatgpt:g','cursor:c')
    assert result['observing'] and result['baseline_anchor']=='test-two' and len(lane.engine.data['observation_baselines'])==saved
    lane.observe();lane.observe();assert lane.engine.preview['payload']=='A new bounded task'
    assert not lane.gpt.deliveries and not lane.cursor.deliveries and lane.auth is None
    assert lane.journal.inspect_operations()==[]


def test_missing_virtualized_anchor_keeps_boundary_but_blocks_send(setup):
    s,api,lane=setup
    lane.gpt.data['rows']=[row('user-two','user','new request'),row('assistant-two','assistant','@Cursor\nExisting test two')]
    state=api.get_auto_transfer_live_state()['data']
    assert not state['baseline_required'] and state['observing'] and state['preview'] is None
    assert state['observation_note']['code']=='anchor_offscreen' and lane.engine.data['state']=='idle'
    state=api.get_auto_transfer_live_state()['data']
    assert state['preview']['payload']=='Existing test two' and not state['live_available']
    assert not start(api,state['preview'])['ok'] and not lane.cursor.deliveries
    assert api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',True)['ok']
    assert lane.anchor=='assistant-two'
    lane.observe();lane.observe();assert lane.engine.preview is None and not lane.cursor.deliveries


@pytest.mark.parametrize('failure',['draft','streaming','pin','pending','uncertain','worker'])
def test_baseline_never_clears_blockers_or_requires_cursor_send(setup,failure):
    s,api,lane=setup;before=lane.engine.path.read_bytes()
    if failure=='draft':lane.gpt.data['draft']='owner draft'
    elif failure=='streaming':lane.gpt.data['streaming']=True
    elif failure=='pin':lane.gpt.data['pin']='different'
    elif failure=='pending':lane.journal.begin_send(source=lane.gpt,recipient=lane.cursor,raw_source_response='pending',send_payload='never retry')
    elif failure=='uncertain':lane.engine.data['state']='uncertain'
    elif failure=='worker':lane.worker=SimpleNamespace(is_alive=lambda:True,join=lambda *a:None)
    assert not api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',True)['ok']
    assert lane.engine.path.read_bytes()==before and not lane.gpt.deliveries and not lane.cursor.deliveries
    if failure=='pending':assert lane.journal.find_blocking_operation() is not None
    if failure=='worker':lane.worker=None


def test_stop_or_save_error_during_baseline_does_not_grant_or_replace_ledger(setup,monkeypatch):
    s,api,lane=setup;before=lane.engine.path.read_bytes();original=lane.gpt.read
    def interrupted():lane.cancel.set();return original()
    monkeypatch.setattr(lane.gpt,'read',interrupted)
    assert not api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',True)['ok']
    assert lane.engine.path.read_bytes()==before and not lane.snapshot()['live_available']
    monkeypatch.setattr(lane.gpt,'read',original);lane.cancel.clear()
    lane.gpt.data['rows']=[row('another','assistant','@Cursor\nAlready written')];lane.observe()
    old_data=__import__('copy').deepcopy(lane.engine.data)
    def fail_save():raise OSError('disk unavailable')
    monkeypatch.setattr(lane.engine,'_save',fail_save)
    assert not api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',True)['ok']
    assert lane.engine.data==old_data and lane.engine.path.read_bytes()==before and lane.engine.grant is None


def test_switching_chat_requires_a_new_pin_bound_baseline(setup,monkeypatch):
    s,api,old=setup;directory=old.directory;path=old.journal.path;old.close()
    target=ChatTarget(9222,'other','Other','https://chatgpt.com/c/other-pin','ws://other','chatgpt')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.list_chatgpt_chats',lambda _:[target])
    def factory(t,owner):
        ep=FakeEndpoint(t,owner)
        if t.kind=='chatgpt':ep.pin='other-pin';ep.data['pin']='other-pin'
        return ep
    lane=CdpAutoTransfer(directory,legacy_check=lambda _:True,endpoint_factory=factory,journal=SendJournal(path))
    s.auto_transfer_live=lane
    result=lane.connect('chatgpt:other','cursor:c')
    assert result['observing'] and not result['baseline_required'] and lane.anchor=='baseline'
    assert not api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',True)['ok']
    assert [r['gpt_pin'] for r in lane.engine.data['observation_baselines']]==['chatgpt-pin','chatgpt-pin','other-pin']
    assert not lane.cursor.deliveries


def test_finished_revoked_grant_is_not_reused_for_baseline_reads(setup,monkeypatch):
    s,api,lane=setup;lane.auth=SimpleNamespace(revoked=True)
    original=lane.gpt.read
    def read():
        assert lane.auth is None
        return original()
    monkeypatch.setattr(lane.gpt,'read',read)
    assert api.initialize_auto_transfer_baseline('chatgpt-pin','cursor-pin',True)['ok']
    assert lane.auth is None and lane.engine.grant is None and not lane.cursor.deliveries


def test_handoff_five_with_chatty_preface_is_not_an_addressed_command(setup):
    s,api,lane=setup
    text='ААА, ну всё, бро!\n\n@Cursor\n\nТест №5\nBRIDGE_HANDOFF_OK_5'
    lane.gpt.data['rows'].append(row('five','assistant',text))
    lane.observe();lane.observe()
    assert lane.engine.preview is None and lane.auth is None
    assert lane.snapshot()['observation_note']['code']=='cursor_header_not_first'
    assert lane.snapshot()['observation_note']['message_id']=='five'
    assert not lane.cursor.deliveries and not lane.gpt.deliveries



@pytest.mark.parametrize('state',['uncertain','paused_restart','blocked','waiting_cursor'])
def test_automatic_switch_refuses_unfinished_transfer_before_navigation(setup,monkeypatch,state):
    s,api,lane=setup;lane.observing=False;lane.engine.data['state']=state
    def forbidden(*a,**k):raise AssertionError('must not navigate')
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:SimpleNamespace(open_gpt=forbidden))
    result=api.auto_connect_auto_transfer_chats('gpt:other','cursor-chat:c:other')
    assert not result['ok'] and lane.engine.data['state']==state
    assert not lane.gpt.deliveries and not lane.cursor.deliveries


def test_automatic_switch_checks_durable_state_before_new_connection(setup,monkeypatch):
    s,api,lane=setup
    path=s.data_dir/'auto_transfer_cdp'/'state.json';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(dict(state='uncertain')),encoding='utf-8');before=path.read_bytes()
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:SimpleNamespace())
    assert not api.auto_connect_auto_transfer_chats('gpt:other','cursor-chat:c:other')['ok']
    assert path.read_bytes()==before and not lane.auth


def test_automatic_switch_checks_pending_journal_before_navigation(setup,monkeypatch):
    s,api,lane=setup
    operation=lane.journal.begin_send(source=lane.gpt,recipient=lane.cursor,raw_source_response='pending',send_payload='x')
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:SimpleNamespace())
    assert not api.auto_connect_auto_transfer_chats('gpt:other','cursor-chat:c:other')['ok']
    assert lane.journal.find_blocking_operation().operation_id==operation


def test_legacy_target_uncertain_prevents_navigation_in_both_rpcs(setup,monkeypatch):
    s,api,lane=setup;lane.legacy_check=lambda pin:False
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:SimpleNamespace())
    assert not api.auto_connect_auto_transfer_chats('gpt:other','')['ok']
    assert not api.select_auto_transfer_chats('gpt:other','')['ok']
    assert not lane.gpt.deliveries and not lane.cursor.deliveries


def test_gpt_selection_without_cursor_navigates_only_and_no_grant(setup,monkeypatch):
    s,api,lane=setup;calls=[]
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:SimpleNamespace(
        open_gpt=lambda key,**kw:calls.append(key) or ('chatgpt:g','chatgpt-pin'),
        view=lambda:dict(gpt=[],cursor=[])))
    result=api.auto_connect_auto_transfer_chats('gpt:chatgpt-pin','')
    assert result['ok'] and result['data']['connection_state']=='gpt_ready'
    assert calls==['gpt:chatgpt-pin'] and s.auto_transfer_live is None
    assert not lane.gpt.deliveries and not lane.cursor.deliveries


def test_source_only_binding_survives_state_poll_and_failure_never_falls_back_to_main(setup,monkeypatch):
    s,api,lane=setup;actual=['chatgpt-pin']
    catalog=SimpleNamespace(open_gpt=lambda key,**kw:('chatgpt:g','chatgpt-pin'),
        view=lambda:dict(gpt=[],cursor=[],selected=dict(gpt_key='gpt:chatgpt-pin:g',cursor_key='')),
        ensure_profile=lambda:None,_probe=lambda target:dict(ok=True,pin=actual[0],draft='',streaming=False))
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:catalog)
    monkeypatch.setattr('bridge.cdp.discover.list_chatgpt_chats',lambda _:[lane.gpt.target])
    # Re-create only the disconnected reader, using an isolated test journal.
    def current():
        if s.auto_transfer_live is None:
            s.auto_transfer_live=CdpAutoTransfer(lane.directory,legacy_check=lambda _:True,
                endpoint_factory=FakeEndpoint,journal=SendJournal(lane.journal.path))
        return s.auto_transfer_live
    monkeypatch.setattr(s,'_get_auto_transfer_live',current)
    selected=api.auto_connect_auto_transfer_chats('gpt:chatgpt-pin','')['data']
    assert selected['confirmed_gpt_pin']=='chatgpt-pin'
    polled=api.get_auto_transfer_live_state()['data']
    assert polled['confirmed_gpt_pin']=='chatgpt-pin' and polled['opened_gpt_target_id']=='g'
    actual[0]='wrong-pin'
    failed=api.get_auto_transfer_live_state()['data']
    assert failed['confirmed_gpt_pin'] is None and not failed['live_available']
    assert failed['selected_gpt_key']=='gpt:chatgpt-pin' and failed['connection_error']
    assert api.get_auto_transfer_live_state()['data']['connection_error']==failed['connection_error']


def test_closed_gpt_target_reconnects_same_pin_with_new_baseline_no_delivery(setup,monkeypatch):
    s,api,old=setup
    old.error='CDP disconnected';old.observing=False
    target=ChatTarget(9222,'reopened','GPT','https://chatgpt.com/c/chatgpt-pin','ws://new','chatgpt')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.list_chatgpt_chats',lambda _:[target])
    monkeypatch.setattr(s,'_get_auto_chat_catalog',lambda:SimpleNamespace(
        open_gpt=lambda *a,**k:('chatgpt:reopened','chatgpt-pin'),
        choose_cursor=lambda *a:('cursor:c','cursor-pin'),view=lambda:dict(gpt=[],cursor=[])))
    def current():
        if s.auto_transfer_live is None:
            s.auto_transfer_live=CdpAutoTransfer(old.directory,legacy_check=lambda _:True,
                endpoint_factory=FakeEndpoint,journal=SendJournal(old.journal.path))
        return s.auto_transfer_live
    monkeypatch.setattr(s,'_get_auto_transfer_live',current)
    result=api.auto_connect_auto_transfer_chats('gpt:chatgpt-pin:reopened','cursor-chat:c:cursor-pin')
    assert result['ok'],result
    new=s.auto_transfer_live
    assert new is not old and new.gpt.pin==old.gpt.pin and new.anchor=='baseline'
    assert not result['data']['baseline_required'] and new.observing
    assert result['data']['gpt_target_id']=='reopened'
    assert not new.auth and not new.cursor.deliveries and not new.gpt.deliveries


@pytest.mark.parametrize('kind',['chatgpt','cursor'])
def test_actual_snapshot_javascript_native_ids_and_unknown_cursor_fail_closed(kind):
    node=shutil.which('node')
    if not node:pytest.skip('Node unavailable')
    script=r"""const {JSDOM}=require('jsdom');const fs=require('fs');const x=JSON.parse(fs.readFileSync(0,'utf8'));
    const html=x.kind==='chatgpt'?'<main><div data-message-id="m" data-message-author-role="assistant"><div class="markdown">@Cursor\nTask</div></div><div id="prompt-textarea" contenteditable="true"></div></main>':
    '<div class="agent-panel-conversation-shell" data-conversation-id="cursor-id"><div data-message-id="m" data-message-role="assistant">Report</div><div aria-label="Prompt" contenteditable="true"></div></div>';
    const dom=new JSDOM(html,{url:'https://chatgpt.com/c/gpt-id',runScripts:'outside-only'});
    Object.defineProperty(dom.window.HTMLElement.prototype,'innerText',{get(){return this.textContent;}});
    dom.window.HTMLElement.prototype.getClientRects=function(){return [{width:10,height:10}];};
    const a=dom.window.eval(x.js);dom.window.document.querySelector('[data-message-id]').removeAttribute('data-message-id');
    const b=dom.window.eval(x.js);console.log(JSON.stringify([a,b]));"""
    result=subprocess.run([node,'-e',script],input=json.dumps(dict(kind=kind,js=snapshot_js(kind))),
        text=True,encoding='utf-8',capture_output=True,check=True,cwd=Path(__file__).resolve().parents[1]/'desktop_ui',
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    valid,invalid=json.loads(result.stdout)
    assert valid['ok'] and valid['rows'][0]['id']=='m'
    assert invalid['ok'] is False
