"""R1 only: disposable git repos, injected agents, no CDP/real CLI."""
import threading
import time
from pathlib import Path
import pytest
from cli_dispatcher.desktop_fixture import FixtureProvider, create_fixture, fixture_command
from cli_dispatcher.desktop_service import DesktopService, DesktopApi
from cli_dispatcher.desktop_events import DesktopEvents
from cli_dispatcher.desktop_lock import InstanceLock
from cli_dispatcher.project_stages import build_stage_rows
from cli_dispatcher.project_loop import ProjectLoopRunner


def until(predicate, timeout=20):
    end = time.monotonic()+timeout
    while time.monotonic()<end:
        value = predicate()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError('timeout')


@pytest.fixture
def setup(tmp_path):
    project = create_fixture(tmp_path/'projects')
    providers = []
    def factory(p):
        pair = [FixtureProvider(p,'coordinator',.02), FixtureProvider(p,'cursor',.02)]
        providers.extend(pair)
        return pair
    service = DesktopService(tmp_path/'state',[project],factory,fixture_command())
    yield service, project, providers
    if service.busy:
        service.stop_task(service.operation)
        until(lambda:not service.busy)
    service.close()


def prepare(service):
    service.prepare_task(service.get_snapshot()['selected'],'Проверить тестовый результат')
    until(lambda:not service.busy)
    assert service.preview, service.message
    return service.preview_id


def start(service):
    return service.confirm_start(prepare(service),'request')


def test_real_runner_cycle_and_reload(setup):
    s,p,providers=setup
    preview=prepare(s)
    assert not providers
    assert p.joinpath('result.txt').read_text().strip()=='pending'
    first=s.confirm_start(preview,'same')
    assert s.confirm_start(preview,'same')['operation_id']==first['operation_id']
    until(lambda:not s.busy)
    task=s.get_task(s.current_task)
    assert task['state']=='complete', task
    assert task['last_checks_passed'] is True
    assert [p.calls for p in providers]==[2,1]
    assert 'PASS:' in str(task['reports'])
    assert all(row['status']=='done' for row in task['stages'])
    data=s.store.path.parent
    s.close()
    reopened=DesktopService(data,[p],lambda _:pytest.fail('no provider after restart'),fixture_command())
    assert reopened.get_task(task['id'])['state']=='complete'
    assert reopened.get_snapshot()['selected']==s.get_snapshot()['selected']
    with pytest.raises(ValueError):
        reopened.confirm_start(preview,'same')
    reopened.close()


def test_cancel_preview_and_unknown_ids(setup):
    s,p,providers=setup
    pid=prepare(s)
    s.stop_task(s.operation)
    with pytest.raises(ValueError):s.confirm_start(pid,'x')
    with pytest.raises(ValueError):s.get_task('../../sessions.json')
    with pytest.raises(ValueError):s.select_project(str(p))
    assert not providers


@pytest.mark.parametrize('change',['file','goal','pin','check'])
def test_preview_drift_rejected(setup,change):
    s,p,providers=setup
    pid=prepare(s)
    if change=='file':p.joinpath('result.txt').write_text('changed')
    elif change=='goal':s.catalog.update_binding(str(p),last_goal='different')
    elif change=='pin':s.catalog.update_binding(str(p),chrome_session_id='other')
    # R3 stores the effective command per project, rather than in the fallback.
    else:s.catalog.update_binding(str(p),test_cmd='git status --short')
    with pytest.raises(ValueError):s.confirm_start(pid,'r')
    assert not providers


def test_stop_prepare_retains_busy_until_worker_exits(setup):
    s,p,_=setup
    gate=threading.Event();original=s.prepare
    def delayed(*args,**kwargs):
        gate.wait(5)
        return original(*args,**kwargs)
    s.prepare=delayed
    s.prepare_task(s.get_snapshot()['selected'],'goal')
    s.stop_task(s.operation)
    assert s.busy
    with pytest.raises(ValueError):s.select_project(s.get_snapshot()['selected'])
    gate.set();until(lambda:not s.busy)
    assert s.preview is None


@pytest.mark.parametrize('phase',['coordinator','executor','host_tests'])
def test_stop_real_runner_phases(setup,phase):
    s,p,providers=setup
    entered=threading.Event();release=threading.Event()
    def factory(*args,**kwargs):
        callback=kwargs['on_phase']
        def on_phase(name,details):
            callback(name,details)
            if name==phase:
                entered.set();release.wait(5)
        kwargs['on_phase']=on_phase
        return ProjectLoopRunner(*args,**kwargs)
    s.runner_factory=factory
    start(s);assert entered.wait(10)
    s.stop_task(s.operation);release.set();until(lambda:not s.busy)
    task=s.get_task(s.current_task)
    assert task['state']=='stopped',task
    if phase=='coordinator':assert not any(x.calls for x in providers)
    if phase!='host_tests':assert not any(r['kind']=='Checks' for r in task['reports'])
    assert next(x for x in task['stages'] if x['id']=='host_check')['status']!='done'


def test_stop_before_runner_entry(setup):
    s,p,providers=setup
    gate=threading.Event();entered=threading.Event();factory=s.factory
    def delayed(p):
        entered.set();gate.wait(5);return factory(p)
    s.factory=delayed
    start(s);assert entered.wait(10);s.stop_task(s.operation);gate.set()
    until(lambda:not s.busy)
    assert not any(x.calls for x in providers)


def test_stop_flag_survives_run_entry_clear(setup):
    """TZ: Stop in confirm→worker gap must not be wiped by runner._stop.clear()."""
    s,p,providers=setup
    released=threading.Event();armed=threading.Event()
    real_factory=s.runner_factory

    def factory(*args,**kwargs):
        runner=real_factory(*args,**kwargs)
        original=runner.run

        def run(preview, approved=False):
            # Simulate stop_task → runner.stop() after publish, before run body.
            runner.stop()
            armed.set()
            assert released.wait(5)
            return original(preview, approved=approved)

        runner.run=run  # type: ignore[method-assign]
        return runner

    s.runner_factory=factory
    start(s);assert armed.wait(10);released.set();until(lambda:not s.busy)
    assert not any(x.calls for x in providers)
    assert s.store.list()==[] or s.store.list()[0].state=='stopped'
    assert 'complete' not in (s.message or '')


@pytest.mark.parametrize('fault',['uncertain','json','error','check'])
def test_errors_and_uncertain_survive_restart(setup,fault):
    s,p,_=setup
    s.factory=lambda p:(FixtureProvider(p,'coordinator',.01,'' if fault=='check' else fault),
                        FixtureProvider(p,'cursor',.01,'check' if fault=='check' else ''))
    start(s);until(lambda:not s.busy)
    rec=s.get_task(s.current_task)
    assert rec['state']=='needs_user'
    if fault!='check':
        assert next(r for r in rec['stages'] if r['id']=='cursor_exec')['status']=='pending'
    data=s.store.path.parent;s.close()
    calls=[]
    restored=DesktopService(data,[p],lambda p:(calls.append(p) or FixtureProvider(p,'coordinator',.01),FixtureProvider(p,'cursor',.01)),fixture_command())
    assert restored.get_task(rec['id'])['state']=='needs_user'
    assert not calls
    if fault=='uncertain':
        start(restored);until(lambda:not restored.busy)
        assert restored.store.list()[0].state=='needs_user'
        # runner may create providers, but never invokes a send on the blocked pin.
        assert restored.sessions._data['chrome_operations'][rec['chrome_session_id']]['state']=='uncertain'
    restored.close()


def test_second_instance_and_event_replay(setup):
    s,_,_=setup
    with pytest.raises(RuntimeError):InstanceLock(s.store.path.parent)
    for i in range(205):s.events.append('op','test',str(i))
    first=s.get_events(0);second=s.get_events(first[-1]['seq'])
    assert len(first)==200 and len(second)==5
    assert first[-1]['seq']<second[0]['seq']
    assert DesktopEvents(s.events.path).read(200)==second


def test_stage_stop_never_completes_unexecuted_steps():
    rows=build_stage_rows(state='stopped',phase='coordinator',executor_count=0)
    assert all(r['status']=='pending' for r in rows[:-1])
    history=[{'event':'pending','phase':'host_tests','operation_id':'a'},
             {'event':'finish_pending','operation_id':'a','outcome':'ok'},
             {'event':'pending','phase':'host_tests','operation_id':'b'}]
    rows=build_stage_rows(state='stopped',history=history,last_checks_passed=True)
    assert next(r for r in rows if r['id']=='host_check')['status']=='blocked'


def test_rpc_errors_are_structured(setup):
    s,_,_=setup
    r=DesktopApi(s).confirm_start('invented','id')
    assert not r['ok'] and r['error']['code']=='REQUEST_BLOCKED'


def test_recover_pending_does_not_resume(setup):
    s,p,_=setup
    rec=s.store.create(project=str(p),goal='interrupted',chrome_session_id='fake',test_cmd=fixture_command())
    s.store.set_pending(rec.id,phase='executor',operation_id='interrupted',kind='cursor_execute')
    data=s.store.path.parent;s.close()
    restored=DesktopService(data,[p],lambda _:pytest.fail('must not resume'),fixture_command())
    rec=restored.get_task(rec.id)
    assert rec['state']=='needs_user'
    assert rec['pending_operation']['resend_forbidden']
    assert next(r for r in rec['stages'] if r['id']=='cursor_exec')['status']=='blocked'
    restored.close()


def test_second_start_rejected_and_late_provider_holds_busy(setup):
    s,p,_=setup
    gate=threading.Event();entered=threading.Event()
    class Late(FixtureProvider):
        def send(self,*args,**kwargs):
            entered.set();gate.wait(5)
            return super().send(*args,**kwargs)
    s.factory=lambda p:(Late(p,'coordinator',.01),FixtureProvider(p,'cursor',.01))
    pid=prepare(s);s.confirm_start(pid,'one');assert entered.wait(10)
    with pytest.raises(ValueError):s.confirm_start(pid,'two')
    s.stop_task(s.operation)
    time.sleep(.15)
    assert s.busy  # runner has returned, underlying call has NOT
    gate.set();until(lambda:not s.busy)
    assert s.store.list()[0].state=='stopped'


def test_new_run_after_stop_requires_new_consent(setup):
    s,p,providers=setup
    pid=prepare(s);s.stop_task(s.operation)
    with pytest.raises(ValueError):s.confirm_start(pid,'cancelled')
    new_id=prepare(s);assert pid!=new_id
    s.confirm_start(new_id,'new');until(lambda:not s.busy)
    assert s.store.list()[0].state=='complete'


def test_export_full_logs_and_latest_task_with_provider_events(setup):
    s,p,providers=setup
    old=s.store.create(project=str(p),goal='old',chrome_session_id='fake',test_cmd='python check.py')
    task=s.store.create(project=str(p),goal='new',chrome_session_id='fake',test_cmd='python check.py',
        artifact={'reports':[{'kind':'Checks','text':'HELLO_CHECK_PASS'}]})
    task.state='complete';task.last_checks_passed=True;s.store.update(task)
    s.events.append('other-op','phase','OTHER_TASK',task_id=old.id)
    s.events.append('target-op','phase','coordinator',task_id=task.id)
    s.events.append('target-op','result','PROVIDER_REPLY_WITHOUT_TASK_ID')
    # Test complete saved log, beyond both the 200-page and 2000 UI event limits.
    with s.events.lock:
        s.events.rows.extend(dict(seq=100+i, operation_id='other-op',kind='test',summary=str(i)) for i in range(2001))
    all_logs=s.export_text('logs')
    assert all_logs['event_count']==2004
    assert '2000' in all_logs['text']
    report=s.export_text('report')['text']
    assert 'Задача: new' in report and 'Проверки: PASS' in report and 'HELLO_CHECK_PASS' in report
    assert 'PROVIDER_REPLY_WITHOUT_TASK_ID' in report and 'OTHER_TASK' not in report
    answer=s.export_text('answer', task.id)
    assert answer['text']=='HELLO_CHECK_PASS' and answer['report_count']==1
    assert 'Задача: new' not in answer['text'] and 'Журнал' not in answer['text']
    assert not providers and not s.busy
    assert DesktopApi(s).export_text('report', '../../bad')['ok'] is False
    assert DesktopApi(s).export_text('invalid')['ok'] is False


def test_add_delete_drafts_never_starts_providers_and_preserves_files(setup):
    s,p,providers=setup
    before={str(f.relative_to(p)):f.read_bytes() for f in p.iterdir() if f.is_file()}
    result=s.add_task(s.get_snapshot()['selected'],'Исправить поиск новостей. Не менять фильтр.')
    tid=result['task_id']
    task=s.get_task(tid)
    assert task['state']=='draft' and task['title']=='Исправить поиск новостей.'
    assert not providers and not s.busy
    with pytest.raises(ValueError):s.delete_task(tid,False)
    assert s.store.acquire_lease(tid,holder='offline')
    with pytest.raises(ValueError):s.delete_task(tid,True)
    s.store.release_lease(tid)
    s.delete_task(tid,True)
    assert s.store.get(tid) is None and not providers
    assert before=={str(f.relative_to(p)):f.read_bytes() for f in p.iterdir() if f.is_file()}


def test_draft_becomes_one_run_record_without_duplicate_history(setup):
    s,p,providers=setup
    tid=s.add_task(s.get_snapshot()['selected'],'Подготовить результат проверки.')['task_id']
    s.prepare_task(s.get_snapshot()['selected'],s.get_task(tid)['goal'],tid)
    until(lambda:not s.busy)
    s.confirm_start(s.preview_id,'draft-run')
    until(lambda:not s.busy)
    assert len(s.store.list())==1
    task=s.get_task(s.current_task)
    assert task['id']!=tid and task['state']=='complete'
    assert task['title']=='Подготовить результат проверки.'
    assert [p.calls for p in providers]==[2,1]


def test_draft_survives_restart_and_short_title_covers_old_hello(setup):
    from cli_dispatcher.desktop_service import task_title
    s,p,providers=setup
    tid=s.add_task(s.get_snapshot()['selected'],'Сделать '+('удобный интерфейс '*15))['task_id']
    assert len(s.get_task(tid)['title'])<=72
    data=s.store.path.parent;s.close()
    reopened=DesktopService(data,[p],lambda p:pytest.fail('no executor'),fixture_command())
    assert reopened.get_task(tid)['state']=='draft'
    reopened.close()
    assert task_title('Disposable hello only. Create hello_dispatcher.txt with GPT_CURSOR_BRIDGE_OK')=='Проверка связки GPT → Cursor'


def test_ui_ready_reveals_only_without_starting_providers(setup):
    s,p,providers=setup
    revealed=[]
    api=DesktopApi(s,on_ui_ready=lambda:revealed.append(True))
    assert api.ui_ready()['ok'] is True
    assert revealed==[True]
    assert not providers and not s.busy and not s.store.list()
