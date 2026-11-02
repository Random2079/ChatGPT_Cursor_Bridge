"""Real service/runner/guards with isolated fake model transport. No Live Send."""
import json
import time
from pathlib import Path
import pytest

from cli_dispatcher.desktop_fixture import create_fixture, fixture_command
from cli_dispatcher.desktop_r2 import LiveSendGuardProvider, ensure_sandbox_root
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.live_send_auth import disarm_live_send, is_live_send_armed
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.task_authorization import TaskAuthorization, scoped_readiness


def until(predicate, seconds=15):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        value=predicate()
        if value:return value
        time.sleep(.01)
    raise AssertionError('timed out')


def evidence():
    return dict(status='disarmed',ready=False,live_send_armed=False,blockers=['live_send_disarmed'],
                backend_ok=True,cdp={'cdp_ok':True},pin_open=True,chat={'authorized':True},
                cursor_available=True,legacy_guard={'ok':True,'blocked':False})


def decision(*,large=False,approval=True,files=None):
    return dict(action='execute',instruction='Set result.txt to ready',reason='test',
                plan=dict(summary='Записать результат и проверить',steps=['Изменить result.txt','Запустить проверку'],
                          files=files or ['result.txt'],change_size='large' if large else 'small',requires_approval=approval))


@pytest.fixture
def setup(tmp_path):
    disarm_live_send()
    root=ensure_sandbox_root(tmp_path/'sandbox')
    p=create_fixture(root/'projects')
    class Chrome:
        reply_timeout=20
        def __init__(self):self.calls=[];self.replies=[decision(),dict(action='complete',instruction='',reason='checked')]
        def send(self,prompt,**kwargs):
            self.calls.append(prompt)
            return TurnResult(json.dumps(self.replies.pop(0)),session_id='test-pin',outcome='ok')
        def stop(self):pass
    class Cursor:
        reply_timeout=20
        def __init__(self):self.calls=[];self.first_bad=False
        def execute(self,prompt,**kwargs):
            self.calls.append(prompt)
            (p/'result.txt').write_text('bad' if self.first_bad and len(self.calls)==1 else 'ready')
            return TurnResult('done',session_id='cursor-test',outcome='ok')
        def stop(self):pass
    chrome,cursor=Chrome(),Cursor()
    grants=[]
    def factory(project,*,authorization=None):
        assert project==p and authorization is not None
        grants.append(authorization)
        check=lambda:scoped_readiness(evidence(),authorization,project=p,pin='test-pin')
        return (LiveSendGuardProvider(chrome,readiness_check=check,pin='test-pin',
                    sessions_path=tmp_path/'legacy.json',authorization=authorization,project=p),
                LiveSendGuardProvider(cursor,readiness_check=check,authorization=authorization,project=p))
    s=DesktopService(root/'state',[p],factory,fixture_command(),chrome_session_id='test-pin',
                     sandbox_root=root,is_fixture=False,allowed_paths=['result.txt'],
                     readiness_probe=evidence,readiness_guard=evidence,supports_task_permissions=True)
    yield s,p,chrome,cursor,grants
    if s.busy:
        s.stop_task(s.operation);until(lambda:not s.busy)
    s.close();disarm_live_send()


def prepare(s):
    s.prepare_task(s.get_snapshot()['selected'],'Write ready to result.txt')
    until(lambda:not s.busy)
    assert s.preview
    return s.preview_id


def approve(s):
    plan=until(lambda:s.get_snapshot()['execution_plan'])
    s.approve_plan(plan['id'],s.operation,True)
    return plan


def test_preview_and_planning_consent_are_not_cursor_permission(setup):
    s,p,c,x,grants=setup
    preview=prepare(s)
    assert not c.calls and not x.calls and not is_live_send_armed()
    with pytest.raises(ValueError):s.request_plan(preview,'r',False)
    with pytest.raises(RuntimeError):s.confirm_start(preview,'legacy-bypass')
    first=s.request_plan(preview,'r',True)
    plan=until(lambda:s.execution_plan)
    assert len(c.calls)==1 and not x.calls
    assert plan['instruction']=='Set result.txt to ready'
    assert s.request_plan(preview,'r',True)==first
    assert not is_live_send_armed()
    with pytest.raises(ValueError):s.approve_plan('stale',s.operation,True)
    with pytest.raises(ValueError):s.approve_plan(plan['id'],'other-operation',True)
    assert not x.calls
    s.approve_plan(plan['id'],s.operation,True)
    until(lambda:not s.busy)
    rec=s.store.get(s.current_task)
    assert rec.state=='complete',rec.reason
    assert rec.executor_count==1 and rec.last_checks_passed
    assert len(c.calls)==2 and len(x.calls)==1
    assert (p/'result.txt').read_text()=='ready'
    assert grants[0].revoked and not is_live_send_armed()


def test_stop_at_plan_revokes_permission_without_cursor(setup):
    s,p,c,x,grants=setup
    s.request_plan(prepare(s),'stop',True)
    plan=until(lambda:s.execution_plan)
    s.stop_task(s.operation)
    until(lambda:not s.busy)
    assert not x.calls and grants[0].revoked
    with pytest.raises(ValueError):s.approve_plan(plan['id'],s.operation,True)
    assert s.store.get(s.current_task).state=='stopped'


@pytest.mark.parametrize('bad', [None,decision(files=['../outside.txt'])['plan'],decision(files=['.env'])['plan']])
def test_bad_plan_never_executes_or_resends(setup,bad):
    s,p,c,x,grants=setup
    reply=decision();reply['plan']=bad;c.replies=[reply]
    s.request_plan(prepare(s),'bad',True)
    until(lambda:not s.busy)
    assert not x.calls and len(c.calls)==1 and grants[0].revoked
    assert s.store.get(s.current_task).state=='needs_user'


@pytest.mark.parametrize('major',[False,True])
def test_small_revision_automatic_major_revision_waits(setup,major):
    s,p,c,x,grants=setup
    x.first_bad=True
    c.replies=[decision(),dict(decision(large=major,approval=major),action='revise'),
               dict(action='complete',instruction='',reason='checked')]
    s.request_plan(prepare(s),'revision',True)
    initial=approve(s)
    if major:
        next_plan=until(lambda:s.execution_plan and s.execution_plan['id']!=initial['id'] and s.execution_plan)
        assert len(x.calls)==1
        s.approve_plan(next_plan['id'],s.operation,True)
    until(lambda:not s.busy)
    assert s.store.get(s.current_task).state=='complete'
    assert len(x.calls)==2 and len(c.calls)==3


def test_changed_selection_cannot_authorize_old_preview(setup):
    s,p,c,x,grants=setup
    preview=prepare(s)
    s.catalog.set_selected(str(p.parent/'other'))
    with pytest.raises(ValueError,match='Проект или условия'):
        s.request_plan(preview,'wrong-project',True)
    assert not c.calls and not x.calls and not grants


def test_grant_cannot_be_used_for_other_project_pin_or_second_planning_send(setup):
    s,p,c,x,grants=setup
    preview=prepare(s)
    grant=TaskAuthorization(s.preview,preview)
    with pytest.raises(RuntimeError):grant.require('execute',project=p)
    with pytest.raises(RuntimeError):grant.require('send',project=p.parent,pin='test-pin')
    with pytest.raises(RuntimeError):grant.require('send',project=p,pin='other-pin')
    grant.consume_send(project=p,pin='test-pin')
    with pytest.raises(RuntimeError):grant.consume_send(project=p,pin='test-pin')
    grant.revoke()
    with pytest.raises(RuntimeError):grant.require('status',project=p)
    assert not is_live_send_armed()


def test_expired_permission_and_missing_infrastructure_refuse(setup):
    s,p,c,x,grants=setup
    prepare(s)
    grant=TaskAuthorization(s.preview,s.preview_id)
    grant.deadline=0
    with pytest.raises(RuntimeError):grant.require('send',project=p,pin='test-pin')
    fresh=TaskAuthorization(s.preview,s.preview_id)
    for key in ['backend_ok','cursor_available','pin_open']:
        broken=evidence();broken[key]=False
        assert not scoped_readiness(broken,fresh,project=p,pin='test-pin')['ready']
    assert not c.calls and not x.calls


def test_uncertain_planning_is_not_retried_or_executed(setup):
    s,p,c,x,grants=setup
    def uncertain(prompt,**kwargs):
        c.calls.append(prompt)
        return TurnResult('',session_id='test-pin',outcome='uncertain',error='delivery unknown')
    c.send=uncertain
    s.request_plan(prepare(s),'uncertain',True)
    until(lambda:not s.busy)
    assert len(c.calls)==1 and not x.calls and grants[0].revoked
    assert s.store.get(s.current_task).state=='needs_user'
    assert s.get_snapshot()['readiness']=='blocked'


def test_plan_rejects_uppercase_secret_paths_and_protected_wip():
    from cli_dispatcher.task_plan import validate_plan
    for name in ['.ENV','sub/.Env.local','.GIT/config']:
        with pytest.raises(ValueError):
            validate_plan(decision(files=[name])['plan'],allowed_paths=['.'],dirty_paths=[])
    with pytest.raises(ValueError):
        validate_plan(decision(files=['result.txt'])['plan'],allowed_paths=['.'],dirty_paths=['result.txt'])


def test_additional_blocker_prevents_task_permission_and_model_calls(setup):
    s,p,c,x,grants=setup
    preview=prepare(s)
    def blocked():
        snap=evidence();snap.update(status='blocked',blockers=['live_send_disarmed','legacy_sessions_blocked'])
        snap['legacy_guard']={'ok':True,'blocked':True}
        return snap
    s.readiness_probe=s.readiness_guard=blocked
    assert not s.get_snapshot()['planning_ready']
    with pytest.raises(RuntimeError):s.request_plan(preview,'blocked-start',True)
    assert not c.calls and not x.calls and not grants
    assert s.task_authorization is None and not is_live_send_armed()
