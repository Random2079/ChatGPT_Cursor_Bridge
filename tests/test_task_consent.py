"""Real service/runner/guards with isolated fake model transport. No Live Send."""
import json
import threading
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


@pytest.mark.parametrize('approval',[True,False])
def test_one_grant_runs_a_safe_plan_without_a_second_stop(setup,approval):
    s,p,c,x,grants=setup
    c.replies=[decision(approval=approval),dict(action='complete',instruction='',reason='checked')]
    preview=prepare(s)
    assert not c.calls and not x.calls and not is_live_send_armed()
    with pytest.raises(ValueError):s.request_plan(preview,'r',False)
    with pytest.raises(RuntimeError):s.confirm_start(preview,'legacy-bypass')
    first=s.request_plan(preview,'safe',True)
    assert s.request_plan(preview,'safe',True)==first
    until(lambda:not s.busy)
    rec=s.store.get(s.current_task)
    assert rec.state=='complete',rec.reason
    assert rec.executor_count==1 and rec.last_checks_passed
    assert len(c.calls)==2 and len(x.calls)==1
    assert (p/'result.txt').read_text()=='ready'
    assert any(item.get('event')=='plan_host_allowed' for item in rec.history)
    assert grants[0].revoked and grants[0].task_id==rec.id and not is_live_send_armed()
    assert s.task_authorization is None and s.execution_plan is None


def test_stop_revokes_the_grant_and_blocks_the_next_action(setup):
    s,p,c,x,grants=setup
    c.replies=[decision(large=True,approval=False)]
    s.request_plan(prepare(s),'stop',True)
    plan=until(lambda:s.execution_plan)
    s.stop_task(s.operation)
    until(lambda:not s.busy)
    assert not x.calls and grants[0].revoked and s.task_authorization is None
    with pytest.raises(ValueError):s.approve_plan(plan['id'],s.operation,True)
    with pytest.raises(RuntimeError):grants[0].require('execute',project=p,pin='test-pin')
    with pytest.raises(RuntimeError):grants[0].require('send',project=p,pin='test-pin')
    assert s.store.get(s.current_task).state=='stopped'


def test_stop_during_execution_blocks_the_next_model_action(setup):
    s,p,c,x,grants=setup
    started,release=threading.Event(),threading.Event()
    def execute(prompt,**kwargs):
        x.calls.append(prompt);started.set();release.wait(5)
        return TurnResult('done',session_id='cursor-test',outcome='ok')
    x.execute=execute
    x.stop=release.set
    c.replies=[decision(approval=False),dict(action='complete',instruction='',reason='checked')]
    s.request_plan(prepare(s),'mid-stop',True)
    assert started.wait(15)
    s.stop_task(s.operation)
    until(lambda:not s.busy)
    assert len(c.calls)==1 and len(x.calls)==1 and grants[0].revoked
    with pytest.raises(RuntimeError):grants[0].require('send',project=p,pin='test-pin')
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
    c.replies=[decision(approval=False),dict(decision(large=major,approval=False),action='revise'),
               dict(action='complete',instruction='',reason='checked')]
    s.request_plan(prepare(s),'revision',True)
    if major:
        next_plan=until(lambda:s.execution_plan)
        assert len(x.calls)==1 and 'Крупное' in next_plan['owner_reason']
        assert next_plan['requires_approval'] is False
        s.approve_plan(next_plan['id'],s.operation,True)
    until(lambda:not s.busy)
    rec=s.store.get(s.current_task)
    assert rec.state=='complete',rec.reason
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


def test_large_or_false_flag_does_not_run_until_the_owner_decides(setup):
    s,p,c,x,grants=setup
    c.replies=[decision(large=True,approval=False),dict(action='complete',instruction='',reason='checked')]
    s.request_plan(prepare(s),'large',True)
    plan=until(lambda:s.execution_plan)
    assert not x.calls and plan['requires_approval'] is False and 'Крупное' in plan['owner_reason']
    assert not is_live_send_armed()
    with pytest.raises(ValueError):s.approve_plan('stale',s.operation,True)
    with pytest.raises(ValueError):s.approve_plan(plan['id'],'other-operation',True)
    assert not x.calls
    s.approve_plan(plan['id'],s.operation,True)
    until(lambda:not s.busy)
    assert s.store.get(s.current_task).state=='complete'
    assert len(x.calls)==1 and len(c.calls)==2


def test_expanded_plan_blocks_despite_requires_approval_false(setup):
    s,p,c,x,grants=setup
    s.allowed_paths=['result.txt','README.md']
    x.first_bad=True
    c.replies=[decision(approval=False),
               dict(decision(approval=False,files=['result.txt','README.md']),action='revise'),
               dict(action='complete',instruction='',reason='checked')]
    s.request_plan(prepare(s),'expand',True)
    plan=until(lambda:s.execution_plan)
    assert len(x.calls)==1 and plan['requires_approval'] is False
    assert 'расшир' in plan['owner_reason']
    s.stop_task(s.operation)
    until(lambda:not s.busy)
    assert len(x.calls)==1 and grants[0].revoked


def test_model_cannot_grant_itself(setup):
    s,p,c,x,grants=setup
    raw=decision(approval=False)
    raw['plan'].update(approved=True,grant=True,consent=True)
    c.replies=[raw]
    s.request_plan(prepare(s),'self',True)
    plan=until(lambda:s.execution_plan)
    assert not x.calls and not is_live_send_armed()
    assert 'разрешение' in plan['owner_reason']
    s.stop_task(s.operation)
    until(lambda:not s.busy)
    assert grants[0].revoked and not x.calls


def test_dangerous_or_unknown_plan_is_not_treated_as_safe(setup):
    s,p,c,x,grants=setup
    dangerous=decision(approval=False)
    dangerous['plan']['operations']=[{'op':'push','path':'result.txt'}]
    unknown=decision(approval=False)
    unknown['plan']['retry_uncertain']=True
    c.replies=[dangerous]
    s.request_plan(prepare(s),'danger',True)
    plan=until(lambda:s.execution_plan)
    assert not x.calls and 'опасн' in plan['owner_reason']
    s.stop_task(s.operation)
    until(lambda:not s.busy)
    c.replies=[unknown]
    s.request_plan(prepare(s),'unknown',True)
    plan=until(lambda:s.execution_plan)
    assert 'не может проверить' in plan['owner_reason'] and len(x.calls)==0
    s.stop_task(s.operation)
    until(lambda:not s.busy)


def test_goal_scope_task_and_path_changes_reject_the_grant(setup):
    s,p,c,x,grants=setup
    c.replies=[decision(large=True,approval=False)]
    s.request_plan(prepare(s),'bound',True)
    plan=until(lambda:s.execution_plan)
    grant=grants[0]
    grant.bind_task(plan['task_id'])
    with pytest.raises(RuntimeError):grant.bind_task('other-task')
    with pytest.raises(RuntimeError):grant.require('status',project=p,pin='test-pin',task_id='other-task')
    with pytest.raises(RuntimeError):grant.require('status',project=p,pin='test-pin',goal='другая цель')
    with pytest.raises(RuntimeError):grant.require('execute',project=p.parent,pin='test-pin')
    rec=s.store.get(plan['task_id'])
    rec.chrome_session_id='other-pin'
    s.store.update(rec)
    with pytest.raises(ValueError):s.approve_plan(plan['id'],s.operation,True)
    rec=s.store.get(plan['task_id'])
    rec.chrome_session_id='test-pin'
    rec.goal='другая цель'
    s.store.update(rec)
    with pytest.raises(ValueError):s.approve_plan(plan['id'],s.operation,True)
    rec=s.store.get(plan['task_id'])
    rec.goal=grant.goal
    s.store.update(rec)
    s.catalog.update_binding(str(p),allowed_paths=['result.txt','README.md'])
    with pytest.raises(ValueError,match='Область'):s.approve_plan(plan['id'],s.operation,True)
    s.catalog.update_binding(str(p),allowed_paths=['result.txt'],last_goal='совсем другая цель')
    with pytest.raises(ValueError):s.approve_plan(plan['id'],s.operation,True)
    assert not x.calls
    s.stop_task(s.operation)
    until(lambda:not s.busy)


def test_grant_refuses_the_original_and_leaves_it_untouched(setup,tmp_path):
    s,p,c,x,grants=setup
    original=tmp_path/'original-src'
    original.mkdir()
    marker=original/'keep.txt'
    marker.write_text('orig',encoding='utf-8')
    readme=(p/'README.md').read_bytes()
    preview=prepare(s)
    s.catalog.update_binding(str(p),source_origin=str(p.resolve()))
    with pytest.raises(ValueError,match='оригинал'):s.request_plan(preview,'orig',True)
    assert not c.calls and not x.calls and not grants
    s.catalog.update_binding(str(p),source_origin=str(original.resolve()))
    c.replies=[decision(approval=False),dict(action='complete',instruction='',reason='checked')]
    s.request_plan(preview,'copy',True)
    until(lambda:not s.busy)
    assert s.store.get(s.current_task).state=='complete',s.store.get(s.current_task).reason
    assert marker.read_text(encoding='utf-8')=='orig'
    assert (p/'README.md').read_bytes()==readme
    assert grants[0].source_origin==str(original.resolve())
    assert grants[0].work_copy==str(p.resolve())


def test_protected_preview_path_is_not_executed(setup):
    s,p,c,x,grants=setup
    preview=prepare(s)
    before=(p/'result.txt').read_bytes()
    object.__setattr__(s.preview,'dirty_paths',('result.txt',))
    c.replies=[decision(approval=False)]
    s.request_plan(preview,'dirty',True)
    until(lambda:not s.busy)
    assert not x.calls and s.store.get(s.current_task).state=='needs_user'
    assert (p/'result.txt').read_bytes()==before and grants[0].revoked


def test_uncertain_judge_is_not_retried(setup):
    s,p,c,x,grants=setup
    def send(prompt,**kwargs):
        c.calls.append(prompt)
        if len(c.calls)==1:
            return TurnResult(json.dumps(decision(approval=False)),session_id='test-pin',outcome='ok')
        return TurnResult('',session_id='test-pin',outcome='uncertain',error='delivery unknown')
    c.send=send
    s.request_plan(prepare(s),'uncertain-judge',True)
    until(lambda:not s.busy)
    assert len(c.calls)==2 and len(x.calls)==1
    assert s.store.get(s.current_task).state=='needs_user' and grants[0].revoked
    time.sleep(.2)
    assert len(c.calls)==2 and len(x.calls)==1


def test_restart_does_not_resume_the_grant(setup):
    s,p,c,x,grants=setup
    c.replies=[decision(large=True,approval=False)]
    s.request_plan(prepare(s),'restart',True)
    until(lambda:s.execution_plan)
    task_id=s.current_task
    data=s.store.path.parent
    s.instance.close()
    def boom(*args,**kwargs):
        raise AssertionError('restarted process must not build providers')
    s2=DesktopService(data,[p],boom,fixture_command(),chrome_session_id='test-pin',
                      sandbox_root=s.sandbox_root,is_fixture=False,allowed_paths=['result.txt'],
                      readiness_probe=evidence,readiness_guard=evidence,supports_task_permissions=True)
    try:
        assert s2.task_authorization is None and not s2.busy and not is_live_send_armed()
        rec=s2.store.get(task_id)
        assert rec.state=='needs_user' and 'restart' in (rec.reason or '')
        with pytest.raises(ValueError):s2.approve_plan('any','missing',True)
        assert 'task_authorization' not in (data/'project_tasks.json').read_text(encoding='utf-8')
        assert not x.calls
    finally:
        s2.close()
        if s.busy:
            s.stop_task(s.operation)
            until(lambda:not s.busy)


def test_host_ignores_model_words_and_keeps_the_fix_cap():
    from cli_dispatcher.project_loop import MAX_TASK_RELATED_FIX_ATTEMPTS
    from cli_dispatcher.task_plan import AUTO_MAX_FILES, host_plan_verdict
    assert MAX_TASK_RELATED_FIX_ATTEMPTS==3 and AUTO_MAX_FILES==5
    safe=decision(approval=False)['plan']
    bounds=dict(allowed_paths=['result.txt'], dirty_paths=(), work_copy=None)
    assert host_plan_verdict(safe,approved_files=set(),files=['result.txt'],change_size='small')
    marked=decision(approval=True)['plan']
    assert host_plan_verdict(marked,approved_files=set(),files=['result.txt'],change_size='small',**bounds) is None
    assert host_plan_verdict(safe,approved_files=set(),files=['result.txt'],change_size='small',**bounds) is None
    large=decision(large=True,approval=False)['plan']
    assert host_plan_verdict(large,approved_files={'result.txt'},files=['result.txt'],change_size='large',**bounds)
    many=['f%d.txt'%i for i in range(AUTO_MAX_FILES+1)]
    wide=dict(safe, files=many)
    assert host_plan_verdict(wide,approved_files=set(),files=many,change_size='small',allowed_paths=['.'])
    safe['operations']=[{'op':'edit','path':'result.txt'}]
    assert host_plan_verdict(safe,approved_files=set(),files=['result.txt'],change_size='small',**bounds) is None
    safe['operations']=[{'op':'retry_send','path':'result.txt'}]
    assert 'опасн' in host_plan_verdict(safe,approved_files=set(),files=['result.txt'],change_size='small',**bounds)


def test_actual_diff_over_host_limit_is_not_accepted(setup):
    s,p,c,x,grants=setup
    def execute(prompt,**kwargs):
        x.calls.append(prompt)
        (p/'result.txt').write_text('x\n'*250, encoding='utf-8')
        return TurnResult('done', session_id='cursor-test', outcome='ok')
    x.execute=execute
    c.replies=[decision(approval=False), dict(action='complete', instruction='', reason='checked')]
    s.request_plan(prepare(s),'big-diff',True)
    until(lambda: not s.busy)
    rec=s.store.get(s.current_task)
    assert rec.state=='needs_user', rec.reason
    assert 'предел' in (rec.reason or '') and len(x.calls)==1 and len(c.calls)==1


def test_cursor_write_outside_allowed_area_is_not_accepted(setup):
    s,p,c,x,grants=setup
    def execute(prompt,**kwargs):
        x.calls.append(prompt)
        (p/'result.txt').write_text('ready\n', encoding='utf-8')
        (p/'other.txt').write_text('nope\n', encoding='utf-8')
        return TurnResult('done', session_id='cursor-test', outcome='ok')
    x.execute=execute
    c.replies=[decision(approval=False)]
    s.request_plan(prepare(s),'outside',True)
    until(lambda: not s.busy)
    rec=s.store.get(s.current_task)
    assert rec.state=='needs_user', rec.reason
    assert 'outside' in (rec.reason or '').lower() or 'вне' in (rec.reason or '')
    assert len(x.calls)==1
