"""Accepted internal versions: real two-task loop, fake providers, no Chrome."""
from pathlib import Path
import subprocess
import pytest
from cli_dispatcher.desktop_r3 import make_r3_service
from cli_dispatcher.desktop_service import DesktopApi
from cli_dispatcher.project_loop import ProjectLoopRunner
from cli_dispatcher.project_versions import workspace_manifest, manifest_digest, fork_accepted, snapshot_workspace
from cli_dispatcher.providers.base import TurnResult
from tests.test_project_loop import FakeChrome, FakeCursor
from test_user_project_workflow import source, make, add, until


def complete_task(service, path, goal, edit):
    """Run production supervisor on a service-prepared copy, never real adapters."""
    preview=service.preview
    assert preview and Path(preview.project)==path
    runner=ProjectLoopRunner(service.store,
        FakeChrome([{"action":"execute","instruction":goal,"reason":"implement"},
                    {"action":"complete","reason":"verified"}]),
        FakeCursor(edit), provider_timeout_s=15)
    rec=runner.run(preview,approved=True)
    assert rec.state=="complete",rec.reason
    service._record_completed_version(rec)
    service.preview=service.preview_id=None
    return rec


def test_two_tasks_continue_accepted_work_and_survive_restart(tmp_path):
    src=source(tmp_path,"Original")
    original=(src/"main.py").read_bytes()
    s=make(tmp_path/"sandbox")
    try:
        row=add(s,src);pid=row["id"]
        s.prepare_task(pid,"First change");until(lambda:not s.busy)
        first=Path(s.preview.project)
        def edit_one(prompt,**kwargs):
            root=Path(kwargs["workspace"])
            (root/"main.py").write_text("value=2\n")
            (root/"feature.py").write_text("FEATURE=42\n")
            return TurnResult(text="first done",outcome="ok",session_id="fixture-cursor")
        rec1=complete_task(s,first,"First change",edit_one)
        with pytest.raises(ValueError):s.accept_task_result(rec1.id,False)
        assert not s.catalog.accepted_for(s._origin(first))
        assert DesktopApi(s).accept_task_result(rec1.id,True)["ok"]
        until(lambda:not s.busy)
        version1=s.catalog.accepted_for(s._origin(first))
        assert version1.get("task_id")==rec1.id,s.message
        (first/"unaccepted.py").write_text("keep old WIP")
        s.prepare_task(pid,"Second change");until(lambda:not s.busy)
        assert s.preview,s.message
        second=Path(s.preview.project)
        assert second!=first
        assert (second/"main.py").read_text()=="value=2\n"
        assert (second/"feature.py").read_text()=="FEATURE=42\n"
        assert not (second/"unaccepted.py").exists()
        def edit_two(prompt,**kwargs):
            root=Path(kwargs["workspace"])
            assert (root/"feature.py").read_text()=="FEATURE=42\n"
            (root/"main.py").write_text("value=3\n")
            return TurnResult(text="second done",outcome="ok",session_id="fixture-cursor")
        rec2=complete_task(s,second,"Second change",edit_two)
        s.accept_task_result(rec2.id,True);until(lambda:not s.busy)
        version2=s.catalog.accepted_for(s._origin(first))
        assert version2["task_id"]==rec2.id,s.message
        assert version2["parent_revision"]==version1["revision"]
        assert len([p for p in s.get_snapshot()["projects"] if not p["demo"]])==1
        assert s.get_task(rec1.id)["reports"]
        assert (first/"unaccepted.py").read_text()=="keep old WIP"
        assert (src/"main.py").read_bytes()==original
        root=s.sandbox_root
    finally:s.close()
    s=make(root)
    try:
        assert s.catalog.accepted_for(s._origin(second))["task_id"]==rec2.id
        s.prepare_task(pid,"Third preview only");until(lambda:not s.busy)
        assert s.preview,s.message
        assert Path(s.preview.project,"main.py").read_text()=="value=3\n"
        assert (src/"main.py").read_bytes()==original
        assert (Path(version1["path"])/"main.py").read_text()=="value=2\n"
    finally:s.close()


def ready_record(s,p):
    rec=s.store.create(project=str(p),goal="old checked result",chrome_session_id="offline-pin",
        test_cmd="python check_ok.py",allowed_paths=["."])
    rec.state=rec.phase="complete";rec.ready_to_promote=True;rec.last_task_related_passed=True
    s.store.update(rec)
    return rec


def test_reject_changed_result_failed_task_and_stale_acceptance(tmp_path):
    src=source(tmp_path,"Original");s=make(tmp_path/"sandbox")
    try:
        row=add(s,src);p=Path(row["path"]);rec=ready_record(s,p)
        s._record_completed_version(rec)
        (p/"new.py").write_text("unreviewed")
        with pytest.raises(ValueError,match="изменились"):s.accept_task_result(rec.id,True)
        assert not s.catalog.accepted_for(s._origin(p))
        rec.state="failed";s.store.update(rec)
        with pytest.raises(ValueError):s.accept_task_result(rec.id,True)
    finally:s.close()


def test_accepted_snapshot_tampering_cannot_fall_back_to_original(tmp_path):
    src=source(tmp_path,"Original");s=make(tmp_path/"sandbox")
    try:
        row=add(s,src);p=Path(row["path"]);rec=ready_record(s,p)
        s.accept_task_result(rec.id,True);until(lambda:not s.busy)
        version=s.catalog.accepted_for(s._origin(p));assert version,s.message
        (Path(version["path"])/"main.py").write_text("TAMPERED")
        s.prepare_task(row["id"],"Next task");until(lambda:not s.busy)
        assert s.preview is None
        assert "Принятая версия" in s.message
        assert (src/"main.py").read_text()=="value=1\n"
    finally:s.close()


def test_snapshot_preserves_untracked_code_and_deletions_but_blocks_secret_files(tmp_path):
    src=source(tmp_path,"Original");s=make(tmp_path/"sandbox")
    try:
        row=add(s,src);p=Path(row["path"])
        (p/"main.py").unlink()
        (p/"new.py").write_text("NEW=1\n")
        dest,meta=snapshot_workspace(p,s.sandbox_root,accepted=True)
        assert not (dest/"main.py").exists() and (dest/"new.py").exists()
        fork=fork_accepted(meta,s.sandbox_root)
        assert not (fork/"main.py").exists() and (fork/"new.py").exists()
        (p/".env").write_text("PRIVATE=1")
        with pytest.raises(ValueError,match="приватный"):snapshot_workspace(p,s.sandbox_root)
        assert not (src/"new.py").exists() and (src/"main.py").exists()
    finally:s.close()


def test_failed_recheck_and_old_result_cannot_replace_accepted_base(tmp_path):
    src=source(tmp_path,"Original");s=make(tmp_path/"sandbox")
    try:
        row=add(s,src);p=Path(row["path"])
        good=ready_record(s,p);old=ready_record(s,p)
        s.accept_task_result(good.id,True);until(lambda:not s.busy)
        accepted=s.catalog.accepted_for(s._origin(p));assert accepted,s.message
        with pytest.raises(ValueError,match="прежней версии"):s.accept_task_result(old.id,True)
        s.prepare_task(row["id"],"Next");until(lambda:not s.busy)
        candidate=Path(s.preview.project);s.preview=s.preview_id=None
        bad=ready_record(s,candidate)
        s.store.merge_artifact(bad.id,{"accepted_parent_revision":accepted["revision"]})
        (candidate/"check_ok.py").write_text("raise SystemExit(1)")
        s.accept_task_result(bad.id,True);until(lambda:not s.busy)
        assert s.catalog.accepted_for(s._origin(p))==accepted
        assert "не пройдена" in s.message
    finally:s.close()


def test_cancel_acceptance_does_not_publish_snapshot(tmp_path):
    src=source(tmp_path,"Original");s=make(tmp_path/"sandbox")
    try:
        row=add(s,src);p=Path(row["path"]);rec=ready_record(s,p)
        result=s.accept_task_result(rec.id,True)
        s.stop_task(result["operation_id"]);until(lambda:not s.busy)
        assert not s.catalog.accepted_for(s._origin(p))
        assert (src/"main.py").read_text()=="value=1\n"
    finally:s.close()
