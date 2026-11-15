"""Analysis RPC and single-grant plumbing with OFFLINE transport only."""
import json
import threading
import time
from pathlib import Path

import pytest

from cli_dispatcher.desktop_service import DesktopService, DesktopApi
from cli_dispatcher.gpt_analysis import OfflineAnalysisProvider
from cli_dispatcher.analysis_bridge import probe_analysis_readiness, analysis_infrastructure_ready
from cli_dispatcher.analysis_authorization import AnalysisAuthorization

PIN='00000000-0000-4000-8000-000000000001'
OTHER='00000000-0000-4000-8000-000000000002'
FIXTURE=Path(__file__).parent/'fixtures/gpt_analysis/synthetic_snapshot.json'


def evidence(pin=PIN):
    return dict(pin=pin,backend_ok=True,cdp={'cdp_ok':True},pin_open=True,
        chat=dict(authorized=True,has_composer=True,draft_chars=0),blockers=[])


def wait(s):
    end=time.monotonic()+8
    while s.busy and time.monotonic()<end: time.sleep(.02)
    assert not s.busy


def make(root, *, offline=True, provider=None):
    project=root/'projects'/'demo';project.mkdir(parents=True,exist_ok=True)
    def forbidden(*a,**kw): raise AssertionError('Project/Cursor factory must not run')
    return DesktopService(root/'state',[project],forbidden,'python check.py',
        sandbox_root=root,is_fixture=False,chrome_session_id=PIN,
        readiness_probe=lambda:dict(status='disarmed',blockers=['live_send_disarmed'],cursor_available=False),
        analysis_offline_provider=(provider or OfflineAnalysisProvider()) if offline else None,
        analysis_probe=evidence)


@pytest.fixture
def setup(tmp_path_factory,monkeypatch):
    root=tmp_path_factory.mktemp('au')
    monkeypatch.setattr('cli_dispatcher.desktop_r2.LEGACY_SESSIONS',root/'unused-legacy.json')
    shot=root/'shot.json';shot.write_bytes(FIXTURE.read_bytes())
    service=make(root)
    yield service,shot,root
    if service.busy:
        service.stop_analysis(service.analysis_operation);wait(service)
    service.close()


def preview(s,shot):
    state=s.prepare_analysis(str(shot),PIN)
    assert state['preview']['payload'] and state['preview']['sha256']
    return state['preview']['operation_id']


def test_offline_analysis_ui_rpc_one_grant_shared_journal_no_cursor_and_archive(setup):
    s,shot,root=setup;before=shot.read_bytes();api=DesktopApi(s)
    op=preview(s,shot)
    assert s.get_analysis_state()['readiness']['can_confirm']
    assert not s.get_analysis_state()['readiness']['send_authorized']
    assert not s._readiness_snapshot()['ready']  # Project mode has NOT become GPT-only.
    assert not s.analysis.provider.calls
    result=api.request_analysis(op,'request-1',PIN,True)
    assert result['ok'],result
    assert api.request_analysis(op,'request-1',PIN,True)['data']==result['data']
    wait(s)
    state=s.get_analysis_state()
    assert len(s.analysis.provider.calls)==1
    assert state['archive'][0]['state']=='complete'
    assert s.sessions._data['chrome_operations'][PIN]['state']=='ok'
    saved=api.get_analysis_result(op)['data']
    assert saved['transport']=='offline' and saved['snapshot_sha256']==state['archive'][0]['sha256']
    assert shot.read_bytes()==before and not s.task_authorization and not s.analysis_authorization
    assert s.store.list()==[]
    s.close();again=make(root)
    try:
        assert again.get_analysis_result(op)==saved
        assert not again.analysis.provider.calls
        assert again.analysis_preview is None
        with pytest.raises(ValueError): again.request_analysis(op,'new',PIN,True)
    finally: again.close()


def test_real_transport_without_preview_consent_never_constructs_provider(setup,monkeypatch):
    original,shot,root=setup
    s=make(root/'locked',offline=False)
    monkeypatch.setattr('cli_dispatcher.providers.chrome_gpt.ChromeGptProvider',lambda *a,**kw:pytest.fail('No real provider'))
    try:
        op=preview(s,shot);state=s.get_analysis_state()
        assert state['readiness']['infrastructure_ready']
        assert state['readiness']['can_confirm']
        assert not state['readiness']['ready']
        response=DesktopApi(s).request_analysis(op,'no-live',PIN,False)
        assert not response['ok']
        assert not s.analysis.provider.calls and s.analysis.state['requests']=={}
        assert s.sessions._data.get('chrome_operations',{})=={}
    finally:s.close()


def test_chrome_consent_is_bound_to_one_exact_preview_without_running_transport(setup,monkeypatch):
    _,shot,root=setup;s=make(root/'grant-only',offline=False);captured=[]
    monkeypatch.setattr('cli_dispatcher.providers.chrome_gpt.ChromeGptProvider',lambda *a,**kw:pytest.fail('No transport in grant unit test'))
    try:
        op=preview(s,shot);p=s.analysis.previews[op]
        def host_only(operation,auth,pin):
            auth.require_preview(p);captured.append(auth)
            assert operation==op and pin==PIN
        monkeypatch.setattr(s.analysis,'run_authorized',host_only)
        s.request_analysis(op,'future-grant',PIN,True);wait(s)
        s.request_analysis(op,'future-grant',PIN,True)
        assert len(captured)==1 and captured[0].request_bytes==p['payload'].encode('utf-8')
        assert captured[0].sha256==p['sha256'] and captured[0].operation_id==op
        assert captured[0].revoked and not s.analysis.provider.calls
    finally:s.close()


@pytest.mark.parametrize('bad',['refuse','pin','content','import'])
def test_refusal_pin_and_changed_content_never_issue_send(setup,bad):
    s,shot,_=setup;op=preview(s,shot)
    if bad=='content':shot.write_bytes(shot.read_bytes()+b'\n')
    if bad=='import':Path(s.analysis.previews[op]['path']).write_bytes(b'{}')
    result=DesktopApi(s).request_analysis(op,'bad',OTHER if bad=='pin' else PIN,bad!='refuse')
    assert not result['ok']
    assert not s.analysis.provider.calls and not s.analysis_authorization


def test_stop_revokes_host_grant_and_retains_shared_uncertain_after_restart(setup):
    s,shot,root=setup;s.analysis_offline_provider.behavior='wait'
    op=preview(s,shot);s.request_analysis(op,'stop',PIN,True)
    assert s.analysis.provider.entered.wait(5)
    auth=s.analysis_authorization
    assert auth.sends==1
    s.stop_task(op);wait(s)
    assert auth.revoked and s.sessions._data['chrome_operations'][PIN]['state']=='uncertain'
    state=s.get_analysis_state();assert state['archive'][0]['state']=='stopped'
    count=len(s.analysis.provider.calls)
    s.request_analysis(op,'stop',PIN,True);assert len(s.analysis.provider.calls)==count
    s.close();again=make(root)
    try:
        state=again.get_analysis_state(refresh=True)
        assert 'analysis_sessions_blocked' in state['readiness']['blockers']
        with pytest.raises(ValueError): again.prepare_analysis(str(shot),PIN)
        assert not again.analysis.provider.calls
    finally:again.close()


@pytest.mark.parametrize('fault',['error','uncertain','raise'])
def test_error_is_persistent_uncertain_and_no_repeat(setup,fault):
    s,shot,_=setup;s.analysis_offline_provider.behavior=fault
    op=preview(s,shot);s.request_analysis(op,'fault',PIN,True);wait(s)
    assert s.sessions._data['chrome_operations'][PIN]['state']=='uncertain'
    assert s.get_analysis_state()['archive'][0]['state']=='uncertain'
    with pytest.raises(ValueError):s.prepare_analysis(str(shot),PIN)
    assert len(s.analysis.provider.calls)==1


def test_existing_uncertain_is_not_cleared_or_replaced(setup):
    s,shot,_=setup
    s.sessions._data['chrome_operations']={PIN:dict(state='uncertain',digest='a'*64,blocked=['a'*64])}
    s.sessions.save();before=s.sessions.path.read_bytes()
    with pytest.raises(ValueError):preview(s,shot)
    assert s.sessions.path.read_bytes()==before and not s.analysis.provider.calls


def test_analysis_grant_is_not_a_cursor_or_forged_live_permission(setup):
    from bridge.host_send_gate import register_analysis_grant,bound_submit,assert_granted_submit,HostSendDenied
    s,shot,_=setup;op=preview(s,shot);p=s.analysis.previews[op]
    auth=AnalysisAuthorization(p,transport='chrome')
    with pytest.raises(HostSendDenied):register_analysis_grant(auth)
    with pytest.raises(HostSendDenied):
        with bound_submit(auth,payload=p['payload']):pass
    with pytest.raises(RuntimeError):auth.require('execute',project=auth.project,pin=PIN)
    with pytest.raises(RuntimeError):auth.require_payload(p['payload']+'x')
    with pytest.raises(HostSendDenied):assert_granted_submit(p['payload'])


def test_gpt_only_probe_has_exact_pin_draft_guard_and_never_checks_cursor(monkeypatch,tmp_path):
    monkeypatch.setattr('cli_dispatcher.desktop_r2.probe_cursor_agent_status',lambda **kw:pytest.fail('No Cursor probe'))
    monkeypatch.setattr('cli_dispatcher.desktop_r2._cdp_ro_probe',lambda port:dict(cdp_ok=True,open_pins=[PIN]))
    chat=dict(authorized=True,has_composer=True,draft_chars=0,blockers=[])
    monkeypatch.setattr('cli_dispatcher.desktop_r2._probe_chat_readonly',lambda pin,port:dict(chat))
    state=probe_analysis_readiness(PIN,sessions_paths=[tmp_path/'absent.json'])
    assert analysis_infrastructure_ready(state,PIN)
    assert not analysis_infrastructure_ready(state,OTHER)
    chat['draft_chars']=3
    assert not analysis_infrastructure_ready(probe_analysis_readiness(PIN),PIN)
    assert not analysis_infrastructure_ready(probe_analysis_readiness(OTHER),OTHER)


def test_file_chooser_cancellation_and_no_automatic_prepare(setup):
    s,_,_=setup
    api=DesktopApi(s,on_choose_analysis_file=lambda:'')
    assert api.choose_analysis_file()['data']['path']==''
    assert s.analysis is None


def test_registered_offline_grant_cannot_touch_real_adapter_phase(setup):
    from bridge.host_send_gate import bound_submit,assert_granted_submit,require_bound_grant,HostSendDenied
    s,shot,_=setup;s.analysis_offline_provider.behavior='wait'
    op=preview(s,shot);s.request_analysis(op,'offline-gate',PIN,True)
    try:
        assert s.analysis.provider.entered.wait(5)
        auth=s.analysis_authorization
        with bound_submit(auth,payload=s.analysis.previews[op]['payload']):
            with pytest.raises(HostSendDenied):require_bound_grant()
            with pytest.raises(HostSendDenied):assert_granted_submit(s.analysis.previews[op]['payload'])
        auth.deadline=0
        with pytest.raises(HostSendDenied):
            with bound_submit(auth,payload=s.analysis.previews[op]['payload']):pass
    finally:s.stop_analysis(op);wait(s)


def test_pending_analysis_restart_retains_shared_guard_and_restores_no_grant(setup):
    s,shot,root=setup;op=preview(s,shot);p=s.analysis.previews[op]
    s.sessions.chrome_begin(PIN,p['payload'])
    s.analysis.state['requests'][op]=dict(operation_id=op,pin=PIN,snapshot_id=p['snapshot_id'],
        sha256=p['sha256'],payload_sha256=p['payload_sha256'],state='pending',transport='offline')
    s.analysis.state['journal'][PIN]=dict(state='pending',digest=p['payload_sha256'],blocked=[],operation_id=op)
    s.analysis._save();s.close()
    again=make(root)
    try:
        state=again.get_analysis_state(refresh=True)
        assert state['archive'][0]['state']=='needs_user'
        assert again.sessions._data['chrome_operations'][PIN]['state']=='pending'
        assert again.analysis_authorization is None and again.analysis_preview is None
        with pytest.raises(ValueError):again.request_analysis(op,'again',PIN,True)
        assert not again.analysis.provider.calls
    finally:again.close()


def test_foreign_uncertain_appearing_during_dispatch_is_never_overwritten(setup):
    s,shot,_=setup
    op=preview(s,shot);calls=[]
    foreign=dict(state='uncertain',digest='b'*64,blocked=['b'*64],started='foreign')
    def changed(pin):
        calls.append(pin)
        if len(calls)==2:  # Fresh request readiness, then adapter gate.
            s.sessions._data['chrome_operations'][PIN]=dict(foreign)
            s.sessions.save()
        return evidence(pin)
    s.analysis.probe=changed
    s.request_analysis(op,'foreign',PIN,True);wait(s)
    assert not s.analysis.provider.calls
    assert s.sessions._data['chrome_operations'][PIN]==foreign
    assert s.get_analysis_state()['archive'][0]['state']=='uncertain'


@pytest.mark.parametrize('valid',[True,False])
def test_btc_fenced_reply_uses_same_parser_for_shared_journal_and_archive(setup,valid):
    s,shot,_=setup
    btc=Path(__file__).parent/'fixtures/gpt_analysis/btc_snapshot_synthetic.example.json'
    shot.write_bytes(btc.read_bytes())
    original=s.analysis_offline_provider.send
    def fenced(request,**kwargs):
        reply=original(request,**kwargs)
        if not valid:
            obj=json.loads(reply.text);obj['operation_id']='wrong-operation';reply.text=json.dumps(obj)
        reply.text='```json\n'+reply.text+'\n```';return reply
    s.analysis_offline_provider.send=fenced
    op=preview(s,shot);s.request_analysis(op,'btc-response',PIN,True);wait(s)
    record=s.get_analysis_state()['archive'][0]
    assert record['state']==('complete' if valid else 'uncertain')
    assert s.sessions._data['chrome_operations'][PIN]['state']==('ok' if valid else 'uncertain')
    if valid:
        assert s.get_analysis_result(op)['snapshot_sha256']==record['sha256']
    else:
        with pytest.raises(ValueError):s.get_analysis_result(op)
        with pytest.raises(ValueError):s.prepare_analysis(str(shot),PIN)
    assert len(s.analysis.provider.calls)==1
