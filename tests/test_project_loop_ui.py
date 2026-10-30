"""Real Tk + fake-provider project workflow. No browser or desktop input."""
import threading
import time
import pytest
from test_cli_dispatcher_ux_native import gui, desktop_root
from test_project_loop import repo, FakeChrome, FakeCursor
from cli_dispatcher import project_ui
from cli_dispatcher.providers.base import TurnResult

pytestmark=pytest.mark.skipif(__import__('os').environ.get('DISPATCHER_NATIVE_TESTS')!='1',reason='private Tk desktop required')

def pump(gui, predicate, timeout=18):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        gui.root.update()
        if predicate():return
        time.sleep(.01)
    raise AssertionError('GUI workflow did not settle')

def arrange(gui, repo):
    pin='separate-project-pin'
    gui.store.open_chrome_conversation(pin)
    gui._chrome_state='ready';gui._chrome_verified_pin=pin
    gui.mode_var.set('Project task');gui._on_mode_change();gui.root.update()
    gui.project_var.set(str(repo));gui.test_cmd_var.set('python check_ok.py')
    gui.input.insert('1.0','bump VALUE')
    return pin

def fake_runner(monkeypatch, chrome, cursor):
    real=project_ui.ProjectLoopRunner
    monkeypatch.setattr(project_ui,'ProjectLoopRunner',lambda store,_chrome,_cursor,**kw:real(store,chrome,cursor,**kw))

def test_project_preview_cancel_never_sends(gui,repo,monkeypatch):
    arrange(gui,repo)
    previews=[]
    monkeypatch.setattr(gui,'_show_text_window',lambda title,text,**kw:(previews.append(text) or False))
    monkeypatch.setattr(project_ui,'ProjectLoopRunner',lambda *a,**k:pytest.fail('runner created before approval'))
    gui._send();pump(gui,lambda:not gui._busy)
    assert len(previews)==1 and 'VALUE = 1' in previews[0]
    assert not gui.project_store.list()
    assert 'Ничего не отправлено' in gui.status_var.get()

def test_project_confirm_runs_complete_fake_cycle_and_retains_report(gui,repo,monkeypatch):
    arrange(gui,repo)
    chrome=FakeChrome([{'action':'execute','instruction':'edit app','reason':'test'},
                       {'action':'complete','instruction':'','reason':'accepted'}])
    fake_runner(monkeypatch,chrome,FakeCursor())
    confirmations=[]
    def confirm(*args,**kwargs):
        confirmations.append(kwargs['approval_label'])
        gui._send()  # a second Start while the modal is open cannot race approval
        return True
    monkeypatch.setattr(gui,'_show_text_window',confirm)
    gui._send();pump(gui,lambda:not gui._busy)
    records=gui.project_store.list()
    assert len(records)==1 and records[0].state=='complete'
    assert len(chrome.sent)==2 and confirmations==['Подтвердить и запустить']
    assert (repo/'app.py').read_text()=='VALUE = 2\n'
    assert 'Checks' in gui.chat.get('1.0','end') and 'exit=0' in gui.chat.get('1.0','end')
    gui.chats_list.selection_set(0);gui._on_left_list_activate()
    assert 'accepted' in gui.chat.get('1.0','end')

def test_project_unverified_or_uncertain_chat_cannot_start(gui,repo,monkeypatch):
    pin=arrange(gui,repo)
    monkeypatch.setattr(gui,'_show_text_window',lambda *a,**k:pytest.fail('unexpected approval'))
    gui._chrome_verified_pin=None;gui._send()
    assert not gui._busy and not gui.project_store.list()
    gui._chrome_verified_pin=pin;gui.store.chrome_begin(pin,'old uncertain payload')
    gui._send()
    assert not gui._busy and 'Прежняя отправка' in gui.status_var.get()

def test_project_cancel_preparing_ignores_late_preview(gui,repo,monkeypatch):
    arrange(gui,repo)
    gate=threading.Event();started=threading.Event();calls=[]
    real=project_ui.prepare_project
    def slow(*a,**kw):
        calls.append(1);started.set();gate.wait(4);return real(*a,**kw)
    monkeypatch.setattr(project_ui,'prepare_project',slow)
    monkeypatch.setattr(gui,'_show_text_window',lambda *a,**k:pytest.fail('late approval appeared'))
    gui._send();assert started.wait(2);gui._send();gui._stop();gate.set()
    pump(gui,lambda:not gui._busy)
    end=time.monotonic()+1
    while time.monotonic()<end:gui.root.update();time.sleep(.01)
    assert len(calls)==1 and not gui.project_store.list()

def test_project_stop_keeps_shared_send_locked_until_done(gui,repo,monkeypatch):
    arrange(gui,repo)
    started=threading.Event()
    def slow(prompt,session_id=None,should_stop=None):
        started.set()
        while not should_stop():time.sleep(.01)
        return TurnResult(text='',stopped=True,outcome='stopped')
    chrome=FakeChrome([slow]);fake_runner(monkeypatch,chrome,FakeCursor())
    monkeypatch.setattr(gui,'_show_text_window',lambda *a,**k:True)
    gui._send();pump(gui,started.is_set)
    gui._send();assert len(chrome.sent)==1
    gui.mode_var.set('Single');gui._on_mode_change()
    assert gui.mode_var.get()=='Project task'
    gui._stop();pump(gui,lambda:not gui._busy)
    assert gui.project_store.list()[0].state=='stopped' and len(chrome.sent)==1

def test_project_scope_changes_after_preview_stop_before_send(gui,repo,monkeypatch):
    arrange(gui,repo)
    chrome=FakeChrome([]);fake_runner(monkeypatch,chrome,FakeCursor())
    def changed(*a,**kw):
        (repo/'app.py').write_text('concurrent edit\n');return True
    monkeypatch.setattr(gui,'_show_text_window',changed)
    gui._send();pump(gui,lambda:not gui._busy)
    assert not chrome.sent and 'snapshot' in gui.status_var.get()

def test_project_switch_back_preserves_legacy_queue(gui,repo):
    arrange(gui,repo)
    gui.mode_var.set('Queue');gui._on_mode_change();gui.root.update()
    assert gui.send_btn.cget('text')=='Добавить задачу'
    assert 'Codex' in gui.queue_roles_label.cget('text')
    gui.mode_var.set('Single');gui._on_mode_change();gui.root.update()
    assert gui._history_key()!='project_loop'


def test_project_scenario_is_visible_and_can_be_selected_again(gui,repo):
    gui._ux.task_kind_var.set('Проектная задача')
    gui.tasks_scenario_box.event_generate('<<ComboboxSelected>>')
    gui.root.deiconify();gui.root.update()
    assert gui._is_project_mode() and gui._shell_tab_key()=='tasks'
    # Main path: catalog home + GPT status; technical chat combobox stays hidden.
    assert hasattr(gui, 'projects_home') and gui.projects_home.winfo_ismapped()
    assert hasattr(gui, 'gpt_link_var')
    assert not gui.project_chat_box.winfo_ismapped()
    assert gui.project_scope_entry.winfo_ismapped()
    gui.mode_var.set('Queue');gui._on_mode_change();gui.root.update()
    gui.mode_var.set('Project task');gui._on_mode_change();gui.root.update()
    assert gui.project_scope_entry.winfo_ismapped()
    assert gui.projects_home.winfo_ismapped()


def test_project_draft_does_not_replace_manual_chat_draft(gui,repo):
    gui.input.insert('1.0','manual chat draft')
    arrange(gui,repo)
    assert gui.input.get('1.0','end-1c')=='bump VALUE'
    gui.mode_var.set('Single');gui._on_mode_change();gui.root.update()
    assert gui.input.get('1.0','end-1c')=='manual chat draft'
    gui.mode_var.set('Project task');gui._on_mode_change();gui.root.update()
    assert gui.input.get('1.0','end-1c')=='bump VALUE'


def test_project_restart_surfaces_pending_without_resending(gui,repo,monkeypatch,desktop_root):
    import tkinter as tk
    from cli_dispatcher.app import CliChatApp
    rec=gui.project_store.create(project=str(repo),goal='recover',chrome_session_id='project-pin',test_cmd='python check_ok.py')
    gui.project_store.set_pending(rec.id,phase='coordinator',operation_id='old-send',kind='chrome_send')
    gui.store._data['last_mode']='Project task';gui.store._data['last_shell_tab']='tasks';gui.store.save()
    window=tk.Toplevel(desktop_root);window.withdraw()
    try:
        restarted=CliChatApp(window);window.update()
        saved=restarted.project_store.get(rec.id)
        assert saved.state=='needs_user' and not restarted._busy
        assert not restarted._project_loop_active and restarted._project_runner is None
        assert 'перезапуска' in restarted.status_var.get()
    finally:
        for callback in window.tk.call('after','info'):
            command=window.tk.call('after','info',callback)[0]
            if command in (window._tclCommands or []):window.after_cancel(callback)
        window.destroy()
