"""User projects: bindings, instructions, copies, archive and restart, no models."""
import json
import subprocess
import time
from pathlib import Path
import pytest
from cli_dispatcher.desktop_r3 import make_r3_service,ensure_host_check
from cli_dispatcher.desktop_service import DesktopApi


def until(test):
    end=time.monotonic()+20
    while time.monotonic()<end:
        value=test()
        if value:return value
        time.sleep(.02)
    raise AssertionError('timeout')


def source(root,name):
    p=root/name;p.mkdir()
    (p/'README.md').write_text('# Existing project '+name,encoding='utf-8')
    (p/'main.py').write_text('value=1\n',encoding='utf-8')
    (p/'check_ok.py').write_text("print('OK')\n",encoding='utf-8')
    subprocess.run(['git','init'],cwd=p,capture_output=True,check=True)
    subprocess.run(['git','add','.'],cwd=p,capture_output=True,check=True)
    subprocess.run(['git','-c','user.name=Fixture','-c','user.email=t@localhost','commit','-m','baseline'],cwd=p,capture_output=True,check=True)
    (p/'AGENTS.md').write_text('Keep the existing application behaviour. Run its checks.',encoding='utf-8')
    return p


def make(root):
    def forbidden(*a,**kw):raise AssertionError('No model provider in project workflow checks')
    return make_r3_service(root,pin='offline-pin',provider_factory=forbidden,readiness_probe=lambda:dict(status='disarmed',blockers=['live_send_disarmed']))


def add(s,p):
    s.add_local_project(str(p));until(lambda:not s.busy)
    row=next(x for x in s.get_snapshot()['projects'] if x['source_origin']==str(p.resolve()))
    return row


def test_no_implicit_hello_and_no_task_in_wrong_project(tmp_path):
    s=make(tmp_path/'sandbox')
    try:
        snap=s.get_snapshot();assert not snap['selected'] and snap['default_goal']==''
        hello=next(x for x in snap['projects'] if x['demo'])
        with pytest.raises(ValueError):s.prepare_task(hello['id'],'Change YouTube Translator')
        with pytest.raises(ValueError):s.add_task(hello['id'],'Change YouTube Translator')
        a=add(s,source(tmp_path,'A'));b=add(s,source(tmp_path,'B'))
        with pytest.raises(ValueError,match='Сначала выберите'):s.prepare_task(a['id'],'Change A')
        s.select_project(a['id'])
        draft=s.add_task(a['id'],'A draft')['task_id']
        s.begin_task(a['id']);assert s.current_task is None and s.store.get(draft).state=='draft'
        s.select_project(b['id'])
        with pytest.raises(ValueError):s.prepare_task(b['id'],'A draft',draft)
        assert s.store.get(draft).project==a['path']
    finally:s.close()


def test_multiple_projects_keep_selection_context_and_drafts_after_restart(tmp_path):
    a_src=source(tmp_path,'ApplicationA');b_src=source(tmp_path,'ApplicationB')
    before={p.name:p.read_bytes() for p in a_src.iterdir() if p.is_file()}
    root=tmp_path/'sandbox';s=make(root)
    try:
        a=add(s,a_src);b=add(s,b_src)
        assert a['name']=='ApplicationA' and a['profile']['source_has_uncommitted']
        s.select_project(a['id']);draft=s.add_task(a['id'],'Read A instructions')['task_id']
        s.prepare_task(a['id'],'Read A instructions',draft);until(lambda:not s.busy)
        assert s.preview and 'AGENTS.md' in s.preview.payload and 'Existing project ApplicationA' in s.preview.payload
        assert s.preview.allowed_paths==('.',)
        assert 'AGENTS.md' in s.preview.dirty_paths # Protected instruction copy, not silently editable.
        s.stop_task(s.operation)
    finally:s.close()
    again=make(root)
    try:
        snap=again.get_snapshot();assert snap['selected']==a['id']
        assert again.store.get(draft).project==a['path'] and again.store.get(draft).state=='draft'
        assert not again.task_authorization and not again.preview
        assert {p.name:p.read_bytes() for p in a_src.iterdir() if p.is_file()}==before
    finally:again.close()


def test_archive_restore_and_delete_record_never_remove_files(tmp_path):
    src=source(tmp_path,'Original');root=tmp_path/'sandbox';s=make(root)
    try:
        row=add(s,src);tid=s.add_task(row['id'],'Persistent draft')['task_id']
        s.archive_task(tid,True);assert s.store.get(tid).archived
        s.archive_project(row['id'],True);assert not s.get_snapshot()['selected']
        with pytest.raises(ValueError):s.select_project(row['id'])
    finally:s.close()
    s=make(root)
    try:
        assert next(x for x in s.get_snapshot()['projects'] if x['id']==row['id'])['archived']
        assert s.store.get(tid).archived
        s.archive_project(row['id'],False);s.select_project(row['id']);s.archive_task(tid,False)
        assert s.store.get(tid).goal=='Persistent draft'
        s.delete_task(tid,True)
        assert Path(row['path']).is_dir() and (src/'main.py').is_file()
    finally:s.close()


def test_fallback_check_really_rejects_invalid_python(tmp_path):
    project=tmp_path/'check';project.mkdir();(project/'broken.py').write_text('def broken(\n')
    cmd=ensure_host_check(project)
    failed=subprocess.run(cmd,cwd=project,shell=True,capture_output=True,text=True)
    assert failed.returncode!=0
    (project/'broken.py').write_text('x=1\n')
    ok=subprocess.run(cmd,cwd=project,shell=True,capture_output=True,text=True)
    assert ok.returncode==0 and 'Functional behaviour NOT tested' in ok.stdout


def test_folder_picker_rpc_is_readonly(tmp_path):
    s=make(tmp_path/'sandbox')
    try:
        api=DesktopApi(s,on_choose_folder=lambda:str(tmp_path))
        before=len(s.projects)
        assert api.choose_project_folder()==dict(ok=True,data={'path':str(tmp_path)})
        assert len(s.projects)==before and not s.busy
    finally:s.close()


def test_add_project_button_rpc_chain_registers_plain_windows_folder(tmp_path):
    """Same RPC chain as «+ Добавить проект»: chooser → add_local_project → new selected project."""
    folder=tmp_path/'Мой проект';folder.mkdir()
    (folder/'app.py').write_text('print("hi")\n',encoding='utf-8')
    (folder/'README.md').write_text('# Plain folder, no git',encoding='utf-8')
    before={p.name:p.read_bytes() for p in folder.iterdir()}
    root=tmp_path/'sandbox';s=make(root)
    try:
        api=DesktopApi(s,on_choose_folder=lambda:str(folder))
        known={x['id'] for x in s.get_snapshot()['projects']}
        chosen=api.choose_project_folder()['data']['path']
        reply=api.add_local_project(chosen)
        assert reply['ok'] and reply['data']['operation_id']==s.get_snapshot()['operation_id']
        until(lambda:not s.busy)
        snap=s.get_snapshot()
        new=[x for x in snap['projects'] if x['id'] not in known]
        assert len(new)==1 and new[0]['source_origin']==str(folder.resolve())
        assert snap['selected']==new[0]['id'] and snap['message'].startswith('Подключён проект')
        assert Path(new[0]['path']).is_dir() and Path(new[0]['path'])!=folder
        assert api.begin_task(new[0]['id'])['ok'] and s.current_task is None
        assert api.add_local_project(chosen)['data']['existing'] is True and not s.busy
        rows=[x for x in s.get_snapshot()['projects'] if x['source_origin']==str(folder.resolve())]
        assert len(rows)==1 and s.get_snapshot()['selected']==new[0]['id']
        assert {p.name:p.read_bytes() for p in folder.iterdir()}==before
    finally:s.close()
    restarted=make(root)
    try:
        assert any(x['source_origin']==str(folder.resolve()) for x in restarted.get_snapshot()['projects'])
    finally:restarted.close()


def test_empty_fallback_does_not_pass_by_checking_itself(tmp_path):
    project=tmp_path/'empty';project.mkdir()
    cmd=ensure_host_check(project)
    run=subprocess.run(cmd,cwd=project,shell=True,capture_output=True,text=True)
    assert run.returncode!=0 and 'No automatic checks found' in run.stderr


def test_local_cursor_rules_are_preserved_as_instructions(tmp_path):
    src=source(tmp_path,'RulesProject')
    (src/'large.py').write_text('#'+'x'*150000+'\n')
    subprocess.run(['git','add','large.py'],cwd=src,capture_output=True,check=True)
    subprocess.run(['git','-c','user.name=Fixture','-c','user.email=t@localhost','commit','-m','large fixture'],cwd=src,capture_output=True,check=True)
    rules=src/'.cursor/rules';rules.mkdir(parents=True)
    (rules/'project.mdc').write_text('---\nalwaysApply: true\n---\nPreserve the existing UI.')
    s=make(tmp_path/'sandbox')
    try:
        row=add(s,src)
        assert (Path(row['path'])/'.cursor/rules/project.mdc').is_file()
        s.prepare_task(row['id'],'Read project rules');until(lambda:not s.busy)
        assert '.cursor/rules/project.mdc' in s.preview.payload
    finally:s.close()


def test_legacy_noop_check_is_preserved_but_never_used_for_acceptance(tmp_path):
    project=tmp_path/'legacy';project.mkdir()
    old=project/'bridge_host_check.py';old.write_text("print('BRIDGE_R3_HOST_CHECK_OK')\n")
    (project/'broken.py').write_text('def invalid(\n')
    cmd=ensure_host_check(project)
    assert 'bridge_host_check_static.py' in cmd
    assert old.read_text()=="print('BRIDGE_R3_HOST_CHECK_OK')\n"
    run=subprocess.run(cmd,cwd=project,shell=True,capture_output=True,text=True)
    assert run.returncode!=0
