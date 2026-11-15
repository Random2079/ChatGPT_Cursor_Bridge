"""Temporary originals/copies only. No models, real user projects or live sends."""
from pathlib import Path
from types import SimpleNamespace
import json
import subprocess
import pytest
from cli_dispatcher.result_promotion import ResultPromotion,file_path
from cli_dispatcher.project_context import build_baseline
from cli_dispatcher.project_versions import workspace_manifest,manifest_digest
from cli_dispatcher.desktop_service import DesktopApi
from test_user_project_workflow import source,make,add,until
from test_project_versions import ready_record


@pytest.fixture
def setup(tmp_path):
    original=source(tmp_path,'Original');service=make(tmp_path/'sandbox')
    row=add(service,original);copy=Path(row['path'])
    baseline=build_baseline(copy,['.'])
    (copy/'main.py').write_text('value=2\n')
    (copy/'added.py').write_text('FEATURE=1\n')
    rec=ready_record(service,copy)
    artifact=dict(baseline=baseline,result_manifest=manifest_digest(workspace_manifest(copy)))
    service.store.merge_artifact(rec.id,artifact)
    yield SimpleNamespace(original=original,copy=copy,s=service,api=DesktopApi(service),rec=rec,artifact=artifact,
        module=service.result_promotion)
    service.close()


def prepare(x):return x.module.prepare(x.rec.id,x.copy,x.original,x.artifact,['.'],x.rec.test_cmd)
def ok(root):return SimpleNamespace(exit_code=0,stdout='OK',stderr='',skipped=False,stopped=False)


def test_real_rpc_preview_confirm_checks_restart_and_rollback(setup):
    x=setup;api=x.api
    before=(x.original/'main.py').read_bytes();index=(x.original/'.git/index').read_bytes()
    response=api.prepare_result_promotion(x.rec.id)
    assert response['ok'],response
    p=response['data']
    assert {e['path'] for e in p['changes']}=={'main.py','added.py'}
    assert (x.original/'main.py').read_bytes()==before and not (x.original/'added.py').exists()
    assert not api.confirm_result_promotion(x.rec.id,p['preview_id'],False)['ok']
    assert api.confirm_result_promotion(x.rec.id,p['preview_id'],True)['ok']
    until(lambda:not x.s.busy)
    status=x.s.get_task(x.rec.id)['promotion']
    assert status['state']=='applied',status
    assert (x.original/'main.py').read_text()=='value=2\n' and (x.original/'added.py').exists()
    assert (x.original/'.git/index').read_bytes()==index
    assert not api.confirm_result_promotion(x.rec.id,p['preview_id'],True)['ok']
    restored=ResultPromotion(x.s.data_dir)
    assert restored.preview is None and restored.status(x.rec.id)['state']=='applied'
    p=api.prepare_result_promotion(x.rec.id,True)['data']
    assert api.confirm_result_promotion(x.rec.id,p['preview_id'],True,True)['ok']
    until(lambda:not x.s.busy)
    assert x.module.status(x.rec.id)['state']=='rolled_back'
    assert (x.original/'main.py').read_bytes()==before and not (x.original/'added.py').exists()
    assert (x.copy/'main.py').read_text()=='value=2\n'


def test_original_conflict_and_unrelated_wip_are_preserved(setup):
    x=setup;(x.original/'main.py').write_text('owner edit\n')
    with pytest.raises(ValueError,match='Конфликт'):prepare(x)
    (x.original/'main.py').write_text('value=1\n');(x.original/'unrelated.txt').write_text('keep')
    p=prepare(x);(x.original/'main.py').write_text('new edit')
    with pytest.raises(ValueError):x.module.apply(p['preview_id'],True,x.rec.id,x.original,ok,lambda:False)
    assert (x.original/'main.py').read_text()=='new edit'
    assert (x.original/'unrelated.txt').read_text()=='keep'


def test_changed_result_scope_and_expired_permission(setup):
    x=setup;p=prepare(x);(x.copy/'main.py').write_text('unapproved')
    with pytest.raises(ValueError):x.module.apply(p['preview_id'],True,x.rec.id,x.original,ok,lambda:False)
    with pytest.raises(ValueError):prepare(x)
    (x.copy/'main.py').write_text('value=2\n')
    with pytest.raises(ValueError):x.module.prepare(x.rec.id,x.copy,x.original,x.artifact,['main.py'],x.rec.test_cmd)
    p=prepare(x);x.module.preview['expires']=0
    with pytest.raises(ValueError):x.module.apply(p['preview_id'],True,x.rec.id,x.original,ok,lambda:False)


def test_partial_write_failure_keeps_backup_and_requires_explicit_recovery(setup,monkeypatch):
    import cli_dispatcher.result_promotion as module
    x=setup;p=prepare(x);original_replace=module.replace;calls=[]
    def fail_second(*args):
        calls.append(args)
        if len(calls)==2:raise OSError('sharing violation')
        return original_replace(*args)
    monkeypatch.setattr(module,'replace',fail_second)
    status=x.module.apply(p['preview_id'],True,x.rec.id,x.original,ok,lambda:False)
    assert status['state']=='interrupted' and Path(status['backup']).exists()
    restored=ResultPromotion(x.s.data_dir)
    with pytest.raises(ValueError):restored.prepare(x.rec.id,x.copy,x.original,x.artifact,['.'],x.rec.test_cmd)
    monkeypatch.setattr(module,'replace',original_replace)
    p=restored.prepare_rollback(x.rec.id,x.original)
    restored.rollback(p['preview_id'],True,x.rec.id,x.original,lambda:False)
    assert (x.original/'main.py').read_text()=='value=1\n' and not (x.original/'added.py').exists()


def test_new_check_failure_and_post_promotion_owner_edit_block_rollback(setup):
    x=setup;p=prepare(x);checks=[]
    def check(root):
        checks.append(root)
        return ok(root) if len(checks)==1 else SimpleNamespace(exit_code=1,stdout='FAILED tests/test_app.py::new_failure',stderr='',skipped=False,stopped=False)
    status=x.module.apply(p['preview_id'],True,x.rec.id,x.original,check,lambda:False)
    assert status['state']=='check_failed' and status['checks']['new']==['tests/test_app.py::new_failure']
    p=x.module.prepare_rollback(x.rec.id,x.original)
    (x.original/'main.py').write_text('subsequent owner work')
    with pytest.raises(ValueError):x.module.rollback(p['preview_id'],True,x.rec.id,x.original,lambda:False)
    assert (x.original/'main.py').read_text()=='subsequent owner work'


def test_stop_never_grants_send_or_silently_retries(setup):
    x=setup;p=prepare(x)
    status=x.module.apply(p['preview_id'],True,x.rec.id,x.original,ok,lambda:True)
    assert status['state']=='interrupted' and (x.original/'main.py').read_text()=='value=1\n'
    with pytest.raises(ValueError):x.module.apply(p['preview_id'],True,x.rec.id,x.original,ok,lambda:False)
    p=x.module.prepare_rollback(x.rec.id,x.original)
    assert x.module.rollback(p['preview_id'],True,x.rec.id,x.original,lambda:False)['state']=='rolled_back'
    assert x.s.task_authorization is None


def test_deletion_and_original_untracked_collision(setup):
    x=setup;(x.copy/'main.py').unlink()
    x.artifact['result_manifest']=manifest_digest(workspace_manifest(x.copy))
    (x.original/'added.py').write_text('owner untracked file')
    with pytest.raises(ValueError):prepare(x)
    (x.original/'added.py').unlink();p=prepare(x)
    x.module.apply(p['preview_id'],True,x.rec.id,x.original,ok,lambda:False)
    assert not (x.original/'main.py').exists()
    p=x.module.prepare_rollback(x.rec.id,x.original)
    x.module.rollback(p['preview_id'],True,x.rec.id,x.original,lambda:False)
    assert (x.original/'main.py').read_text()=='value=1\n'


@pytest.mark.parametrize('path',['../outside.py','.git/config','.env','data/news.db','C:/outside.py','sub/file:stream','file.py.','NUL.py'])
def test_unsafe_paths_are_rejected(tmp_path,path):
    with pytest.raises(ValueError):file_path(tmp_path,path)


def test_copy_protected_files_and_missing_baseline_are_not_promoted(setup):
    x=setup;p=prepare(x)
    assert 'AGENTS.md' not in {e['path'] for e in p['changes']}
    with pytest.raises(ValueError):x.module.prepare(x.rec.id,x.copy,x.original,{},['.'],x.rec.test_cmd)
    x.s.busy=True
    try:assert not x.api.prepare_result_promotion(x.rec.id)['ok']
    finally:x.s.busy=False


def test_staged_original_edits_are_not_overwritten_even_with_clean_worktree_bytes(setup):
    x=setup;(x.original/'main.py').write_text('owner staged edit\n')
    subprocess.run(['git','add','main.py'],cwd=x.original,check=True,capture_output=True)
    (x.original/'main.py').write_text('value=1\n')
    with pytest.raises(ValueError,match='staged'):prepare(x)


def test_same_baseline_failures_are_reported_without_false_green(setup):
    x=setup;p=prepare(x)
    def red(root):return SimpleNamespace(exit_code=1,stdout='FAILED tests/test_existing.py::old',stderr='',skipped=False,stopped=False)
    status=x.module.apply(p['preview_id'],True,x.rec.id,x.original,red,lambda:False)
    assert status['state']=='applied' and status['checks']['baseline']==['tests/test_existing.py::old']
    assert status['checks']['exit_code']==1 and not status['checks']['new']


def test_owner_cancel_and_unavailable_check_never_apply(setup):
    x=setup;p=x.api.prepare_result_promotion(x.rec.id)['data']
    assert x.api.cancel_result_promotion(p['preview_id'])['ok']
    assert not x.api.confirm_result_promotion(x.rec.id,p['preview_id'],True)['ok']
    p=prepare(x)
    def skipped(root):return SimpleNamespace(exit_code=1,stdout='',stderr='',stopped=False,skipped=True)
    assert x.module.apply(p['preview_id'],True,x.rec.id,x.original,skipped,lambda:False)['state']=='interrupted'
    assert (x.original/'main.py').read_text()=='value=1\n' and not (x.original/'added.py').exists()


def test_internal_parent_must_be_present_before_dependent_task_can_be_promoted(tmp_path,monkeypatch):
    import cli_dispatcher.result_promotion as module
    original=tmp_path/'original';project=tmp_path/'copy';original.mkdir();project.mkdir()
    (original/'main.py').write_bytes(b'old')
    (project/'main.py').write_bytes(b'new');(project/'dependency.py').write_bytes(b'accepted earlier')
    manifest={'main.py':module.sha(b'new'),'dependency.py':module.sha(b'accepted earlier')}
    monkeypatch.setattr(module,'workspace_manifest',lambda p:manifest)
    def git(root,*args):
        if args[0]=='ls-tree':return b'100644 blob main\tmain.py\0' + b'100644 blob dep\tdependency.py\0'
        if args[:2]==('cat-file','blob'):return {'main':b'old','dep':b'accepted earlier'}[args[2]]
        raise AssertionError(args)
    monkeypatch.setattr(module,'git',git)
    mover=ResultPromotion(tmp_path/'state')
    artifact={'baseline':{'dirty':[],'head_revision':'a'*40}}
    with pytest.raises(ValueError,match='Основа принятой копии'):mover.prepare('task',project,original,artifact,['.'],'python check.py')
    (original/'dependency.py').write_bytes(b'accepted earlier')
    preview=mover.prepare('task',project,original,artifact,['.'],'python check.py')
    assert [e['path'] for e in preview['changes']]==['main.py']
