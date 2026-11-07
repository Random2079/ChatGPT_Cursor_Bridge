"""Offline product regressions; no real Chrome/provider."""
from pathlib import Path
import pytest
from cli_dispatcher.desktop_service import DesktopService, DesktopApi, user_problem
from cli_dispatcher.desktop_fixture import fixture_command
from cli_dispatcher.project_catalog import ProjectCatalog
from test_user_project_workflow import source, make, add, until


def test_readding_origin_preserves_wip_and_no_extra_copy(tmp_path, monkeypatch):
    src = source(tmp_path, "origin")
    s = make(tmp_path/"sandbox")
    try:
        row = add(s,src)
        copy = Path(row["path"])
        (copy/"wip.txt").write_text("KEEP",encoding="utf8")
        a = s.add_task(row["id"],"first")["task_id"]
        b = s.add_task(row["id"],"second")["task_id"]
        monkeypatch.setattr("cli_dispatcher.desktop_r3.materialize_disposable_copy",
                            lambda *a,**kw: pytest.fail("re-add must not create a copy"))
        result = s.add_local_project(str(src/"."))
        assert result["existing"]
        assert len([p for p in s.get_snapshot()["projects"] if not p["demo"]]) == 1
        assert (copy/"wip.txt").read_text()=="KEEP"
        assert s.store.get(a).project == s.store.get(b).project == str(copy)
        assert (src/"main.py").read_text()=="value=1\n"
    finally: s.close()


def test_alias_tasks_focus_restart_and_draft_uses_own_copy(tmp_path):
    root=tmp_path/"state"; origin=tmp_path/"original"; origin.mkdir()
    copies=[tmp_path/n for n in ("a","b","other")]
    for p in copies: p.mkdir(); (p/"wip.txt").write_text(p.name)
    cat=ProjectCatalog(root/"project_catalog.json")
    for p in copies[:2]: cat.update_binding(str(p),source_origin=str(origin))
    s=DesktopService(root,copies,lambda _:pytest.fail("no models"),fixture_command())
    try:
        ids=[s._project_id_for(p) for p in copies]
        snap=s.get_snapshot()
        assert len(snap["projects"])==2
        first=s.add_task(ids[0],"first")["task_id"]
        second=s.add_task(ids[1],"second")["task_id"]
        # selecting older task in another alias must restore that exact task
        assert DesktopApi(s).focus_task(first)["ok"]
        s.select_project(ids[2]);s.select_project(ids[0])
        assert s.current_task==first
        assert len({t["project_id"] for t in s.get_snapshot()["tasks"]})==1
        assert s.store.get(second).project==str(copies[1])
        s.focus_task(second)
        seen=[]
        def prep(project,*a,**kw):
            seen.append(project)
            raise ValueError("offline prepare probe")
        s.prepare=prep
        s.prepare_task(ids[0],"second",second)
        until(lambda:not s.busy)
        assert seen==[copies[1]]
        s.focus_task(first)
    finally: s.close()
    s=DesktopService(root,copies,lambda _:None,fixture_command())
    try:
        assert s.current_task==first
        assert [p.joinpath("wip.txt").read_text() for p in copies]==["a","b","other"]
    finally:s.close()


def test_missing_upload_control_never_clicks_generic_plus(monkeypatch):
    from bridge.adapters.chatgpt_file_attach import CdpFileAttach, NoEligibleFileInput
    class Cdp:
        def call(self,*a,**k):return {}
    helper=CdpFileAttach(Cdp())
    monkeypatch.setattr(helper,"_dismiss_open_menus",lambda:None)
    monkeypatch.setattr(helper,"_query_attach_candidates",lambda:[{"why":"aria_or_text","aria":"Добавить файлы и другое"}])
    monkeypatch.setattr(helper,"resolve_attach_trigger_node",lambda:pytest.fail("must not fall back to plus"))
    with pytest.raises(NoEligibleFileInput):helper.ensure_upload_from_computer_trigger()


@pytest.mark.parametrize("failure",["chooser","ready"])
def test_unconfirmed_attachment_stops_before_insert_and_send(tmp_path,monkeypatch,failure):
    from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
    from bridge.adapters.base import AdapterSendUncertain
    from bridge.adapters.chatgpt_file_attach import AttachmentTimeout
    calls=[]
    class Helper:
        last_phase="chooser_event"
        def __init__(self,cdp):pass
        def attach_via_file_chooser(self,*a,**kw):
            calls.append("attach")
            if failure=="chooser":raise AttachmentTimeout("Page.fileChooserOpened not received within 10.0s")
        def wait_attachment_ready(self,*a,**kw):
            calls.append("ready");raise AttachmentTimeout("upload not settled")
    monkeypatch.setattr("bridge.adapters.chatgpt_file_attach.CdpFileAttach",Helper)
    ad=ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
    ad._cdp=None;ad.pinned_conversation_id="pin"
    ad._assert_pin=lambda *a:None
    def evaluate(*a,phase,**kw):
        calls.append(phase)
        return {"href":"https://chatgpt.com/c/pin","id":"pin","turns":[]}
    ad._evaluate_send_phase=evaluate
    path=tmp_path/"context.txt";path.write_text("context")
    from bridge.host_send_gate import HostSendDenied
    from bridge import host_send_gate
    with pytest.raises(HostSendDenied):
        ad._send_phases("prompt",cancel=None,btn_timeout=.1,ack_timeout=.1,poll=.001,attachment=path)
    assert calls==[]
    # paste_and_send opens this permit only after the host grant. The attachment
    # stop still has to win before insert.
    token=host_send_gate._opened.set("prompt")
    try:
        with pytest.raises(AdapterSendUncertain):
            ad._send_phases("prompt",cancel=None,btn_timeout=.1,ack_timeout=.1,poll=.001,attachment=path)
    finally:
        host_send_gate._opened.reset(token)
    assert calls.count("attach")==1
    assert "insert" not in calls and "click_send" not in calls
    assert "прикрепление" in user_problem("chrome uncertain: TXT attach not confirmed")
