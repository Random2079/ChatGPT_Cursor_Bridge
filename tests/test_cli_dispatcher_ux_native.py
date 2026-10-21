"""Actual Tcl/Tk controller regressions, isolated home and no external providers.

Opt in with DISPATCHER_NATIVE_TESTS=1. No CLI/CDP request may escape the fixture.
"""
import os
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("DISPATCHER_NATIVE_TESTS") != "1",
    reason="requires a Windows desktop/Tk; run explicitly",
)


@pytest.fixture(scope="module")
def desktop_root():
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def gui(tmp_path, monkeypatch, desktop_root):
    import tkinter as tk
    import gc
    gc.collect()
    import cli_dispatcher.app as mod
    import cli_dispatcher.ux as ux

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(ux, "list_codex_model_choices", lambda: ["", "offline-model"])
    monkeypatch.setattr(ux, "list_cursor_model_choices", lambda **kw: ["", "offline-model"])
    def forbidden(*args, **kwargs):
        raise AssertionError("A native GUI test attempted a real provider call")
    for provider in (mod.CodexCliProvider, mod.CursorCliProvider, mod.ChromeGptProvider):
        monkeypatch.setattr(provider, "send", forbidden)
    monkeypatch.setattr(mod.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(mod.messagebox, "showerror", lambda *a, **k: None)
    root = tk.Toplevel(desktop_root)
    root.withdraw()
    app = mod.CliChatApp(root)
    root.update()
    yield app
    for callback in root.tk.call("after", "info"):
        root.after_cancel(callback)
    root.destroy()
    del app
    gc.collect()


def test_native_starts_on_tasks_with_real_tab_ids(gui):
    assert gui.mode_var.get() == "Queue"
    assert gui.send_btn.cget("text") == "Добавить задачу"
    assert len(gui._ux.notebook.tabs()) == 4
    assert all(gui._ux.tab_ids.values())
    assert gui._shell_tab_key() == "tasks"


def test_native_tabs_select_chats_and_restore_queue(gui):
    from cli_dispatcher.ux import select_tab
    select_tab(gui._ux, "chats")
    gui.root.update()
    assert gui.mode_var.get() == "Single"
    assert gui.send_btn.cget("text") == "Отправить сообщение"
    select_tab(gui._ux, "tasks")
    gui.root.update()
    assert gui.mode_var.get() == "Queue"


def test_native_busy_does_not_allow_mode_change(gui):
    from cli_dispatcher.ux import select_tab
    gui._set_busy(True)
    # Even a queued tab callback must not route the in-flight completion elsewhere.
    gui._ux.notebook.event_generate("<<NotebookTabChanged>>")
    gui.root.update()
    assert gui.mode_var.get() == "Queue"
    assert str(gui.stop_btn.cget("state")) == "normal"
    gui._set_busy(False)
    select_tab(gui._ux, "chats")
    gui.root.update()
    assert gui.mode_var.get() == "Single"


def test_native_queue_accepts_second_task_while_first_busy(gui, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "_queue_kick_next", lambda: None)
    gui.project_var.set(str(tmp_path))
    gui.input.insert("1.0", "first task")
    gui._send()
    gui._set_busy(True)
    gui.input.insert("1.0", "second task")
    gui._send()
    assert [t.prompt for t in gui.queue_store.list_tasks()] == ["first task", "second task"]
    assert gui._busy


def test_native_single_success_persists_and_renders_result(gui, monkeypatch):
    from cli_dispatcher.providers.base import TurnResult
    from cli_dispatcher.ux import select_tab
    select_tab(gui._ux, "chats")
    gui.root.update()
    def send(prompt, **kw):
        kw["on_delta"]("Offline answer")
        return TurnResult(text="Offline answer", session_id="offline-session", model="offline-model")
    monkeypatch.setattr(gui.providers["Codex"], "send", send)
    gui.input.insert("1.0", "Offline question")
    gui._send()
    deadline = time.monotonic() + 3
    while gui._busy and time.monotonic() < deadline:
        gui.root.update()
        time.sleep(.01)
    assert not gui._busy
    assert "Offline answer" in gui.chat.get("1.0", "end")
    assert gui.store.get_session_id("Codex") == "offline-session"
    assert "offline-model" in gui.model_var.get()


def test_native_chrome_no_selection_never_connects(gui, monkeypatch):
    called = []
    monkeypatch.setattr(gui, "_chrome_connect_picked", lambda cid: called.append(cid))
    gui._chrome_connect_selected()
    assert called == []


def _pump(gui, until, timeout=8):
    deadline = time.monotonic() + timeout
    while not until() and time.monotonic() < deadline:
        gui.root.update()
        time.sleep(.01)
    assert until(), gui.status_var.get()


def test_native_queue_plan_approve_apply_report(gui, tmp_path, monkeypatch):
    """Real git worktree + real guarded apply; only agent replies are substituted."""
    import subprocess
    import cli_dispatcher.app as mod
    from cli_dispatcher.providers.base import TurnResult
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init"], ["config", "user.email", "offline@example.invalid"],
                 ["config", "user.name", "Offline test"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-m", "fixture"],
                   cwd=repo, check=True, capture_output=True)
    plan = """Plan: add marker.
```diff
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1 +1,2 @@
 hi
+offline-marker
```
"""
    replies = iter([TurnResult(text=plan, session_id="brain-offline"),
                    TurnResult(text="PASS\nOffline change verified", session_id="brain-offline")])
    monkeypatch.setattr(gui.providers["Codex"], "send", lambda *a, **k: next(replies))
    monkeypatch.setattr(gui.providers["Cursor"], "send",
                        lambda *a, **k: TurnResult(text="Offline notes", session_id="executor-offline"))
    monkeypatch.setattr(gui, "_confirm_changes", lambda text: True)
    gui.project_var.set(str(repo))
    gui.input.insert("1.0", "Add offline marker")
    gui._send()
    _pump(gui, lambda: not gui._busy)
    task = gui.queue_store.list_tasks()[0]
    assert task.state == "awaiting_approve"
    assert (repo / "README.md").read_text() == "hi\n"
    assert (Path(task.worktree) / "README.md").read_text() == "hi\n"
    assert str(gui.approve_btn.cget("state")) == "normal"
    gui.approve_btn.invoke()
    _pump(gui, lambda: not gui._busy)
    task = gui.queue_store.get(task.id)
    assert task.state == "done"
    assert "PASS" in task.report
    assert "PASS" in gui.chat.get("1.0", "end")
    assert (Path(task.worktree) / "README.md").read_text() == "hi\noffline-marker\n"
    assert (repo / "README.md").read_text() == "hi\n"


def test_native_uncertain_error_visible_and_resume_does_not_resend(gui, monkeypatch):
    from cli_dispatcher.providers.base import TurnResult
    from cli_dispatcher.ux import select_tab
    select_tab(gui._ux, "chats")
    gui.root.update()
    calls = []
    def send(prompt, **kw):
        calls.append(prompt)
        return TurnResult(text="", session_id="uncertain-offline", error="Confirmation lost",
                          outcome="uncertain")
    monkeypatch.setattr(gui.providers["Codex"], "send", send)
    gui.input.insert("1.0", "Offline uncertain")
    gui.send_btn.invoke()
    _pump(gui, lambda: not gui._busy)
    assert "Confirmation lost" in gui.chat.get("1.0", "end")
    gui.resume_btn.invoke()
    gui.root.update()
    assert calls == ["Offline uncertain"]
    assert gui.session_var.get() == "uncertain-offline"


def test_native_drafts_stay_with_their_chat(gui):
    from cli_dispatcher.ux import select_tab
    gui.input.insert("1.0", "Draft for tasks")
    select_tab(gui._ux, "chats")
    gui.root.update()
    assert gui.input.get("1.0", "end-1c") == ""
    gui.input.insert("1.0", "Draft for Codex")
    select_tab(gui._ux, "tasks")
    gui.root.update()
    assert gui.input.get("1.0", "end-1c") == "Draft for tasks"
    select_tab(gui._ux, "chats")
    gui.root.update()
    assert gui.input.get("1.0", "end-1c") == "Draft for Codex"


def test_native_empty_project_preserves_prompt_without_running(gui, monkeypatch):
    called = []
    monkeypatch.setattr(gui, "_queue_kick_next", lambda: called.append(True))
    gui.project_var.set("")
    gui.input.insert("1.0", "Keep this task")
    gui._send()
    assert called == []
    assert gui.queue_store.list_tasks() == []
    assert gui.input.get("1.0", "end-1c") == "Keep this task"


def test_native_approval_receives_full_patch_and_cancel_never_applies(gui, tmp_path, monkeypatch):
    from types import SimpleNamespace
    patch = 'full proposal\n' + ('line\n' * 500) + 'END-OF-PATCH'
    plan = SimpleNamespace(patch_error=None, can_approve=True, has_valid_patch=True,
                           patch_text=patch, patch_files=['README.md'], commands=[],
                           worktree=SimpleNamespace(path=tmp_path / 'isolated', repo=tmp_path))
    gui._safe_plan = plan
    seen = []
    monkeypatch.setattr(gui, '_confirm_changes', lambda text: seen.append(text) or False)
    gui._approve_safe_task()
    assert len(seen) == 1
    assert patch in seen[0]
    assert not gui._busy
    assert gui._safe_plan is plan


def test_native_chrome_connect_open_send_reply_and_reopen(gui, monkeypatch):
    from cli_dispatcher.providers.base import TurnResult
    calls = []
    provider = gui.providers['Chrome GPT']
    monkeypatch.setattr(provider, 'connect', lambda **kw: kw['pin'])
    monkeypatch.setattr(provider, 'send', lambda text, **kw: (calls.append((text, kw['session_id'])) or TurnResult(text='chrome reply', session_id=kw['session_id'], outcome='ok')))
    gui.chrome_pin_var.set('old-pin')
    gui._ux.chrome_chat_ids[:] = ['selected-pin']
    gui._ux.chrome_chat_list.insert('end', 'Dispatcher test')
    gui._ux.chrome_chat_list.selection_set(0)
    gui._chrome_connect_selected()
    _pump(gui, lambda: gui.store.get_session_id('Chrome GPT') == 'selected-pin')
    gui._open_connected_chrome_chat()
    gui.root.update()
    assert gui.provider_name.get() == 'Chrome GPT'
    assert gui.session_var.get() == 'selected-pin'
    gui.input.insert('1.0', 'test')
    gui._send()
    _pump(gui, lambda: not gui._busy)
    assert calls == [('test', 'selected-pin')]
    assert 'chrome reply' in gui.chat.get('1.0', 'end')
    meta = gui.store.list_chats(key='Chrome GPT')[0]
    gui.budget.set_pin('different-global-pin')
    gui.provider_name.set('Codex')
    gui._on_provider_change()
    gui._chat_id_by_list_index = [meta.id]
    gui.chats_list.delete(0, 'end')
    gui.chats_list.insert('end', meta.title)
    gui.chats_list.selection_set(0)
    gui._open_selected_chat()
    assert gui.provider_name.get() == 'Chrome GPT'
    assert gui.session_var.get() == 'selected-pin'


def test_native_technical_fields_and_models_are_readonly(gui):
    for widget in (gui.session_entry, gui.chrome_pin_entry, gui.codex_model_box, gui.cursor_model_box):
        assert str(widget.cget('state')) == 'readonly'
    gui.session_var.set('copy-me')
    gui.session_entry.delete(0, 'end')
    gui.session_entry.insert(0, 'changed')
    assert gui.session_var.get() == 'copy-me'


def test_native_first_run_connects_after_manual_message_without_provider_send(gui, monkeypatch):
    import cli_dispatcher.chrome_setup as setup_mod
    import bridge.cdp.launch as launch
    calls=[]
    class Setup:
        def __init__(self, **kw): pass
        def prepare(self):
            calls.append('prepare')
            return 'manual setup text'
        def check(self):
            calls.append('check')
            return 'owned-conversation'
    monkeypatch.setattr(setup_mod, 'ChromeSetup', Setup)
    monkeypatch.setattr(launch, 'probe_cdp', lambda port: {'cdp_ok': True})
    monkeypatch.setattr(launch, 'show_bridge_chrome_windows', lambda port: None)
    monkeypatch.setattr(gui.providers['Chrome GPT'], 'connect', lambda **kw: calls.append(('connect',kw['pin'])))
    gui.chrome_connect_btn.invoke()
    _pump(gui, lambda: gui.store.get_session_id('Chrome GPT') == 'owned-conversation')
    assert gui.provider_name.get() == 'Chrome GPT'
    assert gui.session_var.get() == 'owned-conversation'
    assert calls == ['prepare', 'check', ('connect', 'owned-conversation')]
    assert 'подключён' in gui.status_var.get()
    assert not gui.store.get_messages('Chrome GPT')  # no invented sent/received turn


def test_native_cancel_ignores_late_setup_result(gui):
    import threading
    cancel=threading.Event()
    gui._chrome_setup_cancel=cancel
    gui._chrome_connecting=True
    gui._cancel_chrome_setup()
    gui._ui_q.put(('chrome_first_done', (cancel, 'late-conversation')))
    gui._drain_ui()
    assert cancel.is_set()
    assert not gui.store.get_session_id('Chrome GPT')
    assert not gui._chrome_connecting


def test_native_setup_copy_contains_no_technical_address(gui):
    text=gui.chrome_setup_var.get()
    assert 'Подключить ChatGPT' in text
    assert '/c/' not in text and 'profile' not in text
    assert str(gui.chrome_connect_btn.cget('text')) == 'Подключить ChatGPT'


def test_native_chrome_worker_exception_finishes_and_blocks_retry(gui, monkeypatch):
    gui.store.open_chrome_conversation('failure-chat')
    gui._open_connected_chrome_chat()
    def fail(*args, **kw):
        raise RuntimeError('CDP worker crashed')
    monkeypatch.setattr(gui.providers['Chrome GPT'], 'send', fail)
    gui.input.insert('1.0','check-once')
    gui.send_btn.invoke()
    _pump(gui, lambda: not gui._busy)
    assert 'SEND_UNCERTAIN' in gui.status_var.get()
    assert gui.store._data['chrome_operations']['failure-chat']['state'] == 'uncertain'
    gui.input.insert('1.0','check-once')
    gui.send_btn.invoke()
    assert not gui._busy
    assert 'заблокирован' in gui.status_var.get()


def test_native_chrome_deadline_ignores_late_response(gui, monkeypatch):
    import threading
    from cli_dispatcher.providers.base import TurnResult
    gate=threading.Event()
    gui.store.open_chrome_conversation('slow-chat')
    gui._open_connected_chrome_chat()
    gui._chrome_total_timeout=.01
    calls=[]
    def delayed(*args, **kw):
        calls.append('submit')
        gate.wait(4)
        kw['on_delta']('late reply')
        return TurnResult(text='late reply', session_id='slow-chat')
    monkeypatch.setattr(gui.providers['Chrome GPT'], 'send', delayed)
    try:
        gui.input.insert('1.0','one')
        gui.send_btn.invoke()
        _pump(gui, lambda: not gui._busy)
        assert 'SEND_UNCERTAIN' in gui.status_var.get()
        gate.set()
        _pump(gui, lambda: gui._single_finished.is_set())
        gui._drain_ui()
        assert 'late reply' not in gui.chat.get('1.0','end')
        assert calls == ['submit']
        assert gui.store._data['chrome_operations']['slow-chat']['state'] == 'uncertain'
    finally:
        gate.set()


def test_native_copy_diagnostics_button_copies_failure_and_state(gui):
    import json
    gui.status_var.set('SEND_UNCERTAIN test')
    gui.copy_diagnostics_btn.invoke()
    data=json.loads(gui.root.clipboard_get())
    assert data['status'] == 'SEND_UNCERTAIN test'
    assert data['app'] == 'CLI Chat Dispatcher'
    assert 'workspace' in data and 'events' in data


def test_native_archive_restore_local_history_preserves_browser_binding(gui):
    gui.store.open_chrome_conversation('browser-conversation')
    gui._open_connected_chrome_chat()
    cid=gui.store.get_active_chat_id('Chrome GPT')
    gui.chats_list.selection_set(0)
    gui._manage_local_chat('archive')
    assert not gui.store.list_chats(key='Chrome GPT')
    assert gui.store.get_session_id('Chrome GPT') == 'browser-conversation'
    gui.show_archived_var.set(True)
    gui._refresh_chats_list()
    gui.chats_list.selection_set(0)
    gui._manage_local_chat('restore')
    assert gui.store.list_chats(key='Chrome GPT')[0].id == cid


def test_native_resume_does_not_unlock_chrome_uncertainty(gui):
    gui.store.open_chrome_conversation('blocked')
    gui._open_connected_chrome_chat()
    gui.store.chrome_begin('blocked','already attempted')
    gui._manual_resume()
    assert 'не снимает блокировку' in gui.status_var.get()
    assert gui.store._data['chrome_operations']['blocked']['state'] == 'pending'


def test_native_storage_error_ends_busy_but_keeps_safety_block(gui, monkeypatch):
    from cli_dispatcher.providers.base import TurnResult
    gui.store.open_chrome_conversation('disk-failure')
    gui._open_connected_chrome_chat()
    gui.store.chrome_begin('disk-failure','one')
    gui._set_busy(True)
    def failure(): raise OSError('disk full')
    monkeypatch.setattr(gui.store,'save',failure)
    gui._finish_single(TurnResult(text='reply',session_id='disk-failure'))
    assert not gui._busy
    assert 'SEND_UNCERTAIN' in gui.status_var.get()
    assert gui.store._data['chrome_operations']['disk-failure']['state'] == 'uncertain'


def test_native_diagnostic_uses_operation_not_selected_screen(gui,monkeypatch):
    import json
    from cli_dispatcher.providers.base import TurnResult
    gui.store.open_chrome_conversation('diag-chrome')
    gui._open_connected_chrome_chat()
    monkeypatch.setattr(gui.providers['Chrome GPT'],'send',lambda *a,**kw:TurnResult(text='',session_id='diag-chrome',outcome='uncertain',error='ACK ambiguous'))
    gui.input.insert('1.0','offline-test'); gui.send_btn.invoke()
    _pump(gui,lambda:not gui._busy)
    gui.provider_name.set('Cursor');gui.mode_var.set('Relay test')
    gui.copy_diagnostics_btn.invoke()
    d=json.loads(gui.root.clipboard_get())
    assert d['provider']=='Chrome GPT' and d['mode']=='Single'
    assert d['session']=='diag-chrome' and d['ui_selection']['provider']=='Cursor'
    assert d['operation']['detail']=='ACK ambiguous'
    from cli_dispatcher.session_store import SessionStore
    assert SessionStore(gui.store.path)._data['last_single_operation']['provider']=='Chrome GPT'


def test_native_old_uncertain_diagnostic_does_not_inherit_relay_tab(gui):
    import json
    gui.store.chrome_begin('old-uncertain','offline payload')
    gui.store.chrome_finish('old-uncertain',confirmed=False,detail='ambiguous_user_turn_delta')
    gui.provider_name.set('Cursor');gui.mode_var.set('Relay test')
    gui.copy_diagnostics_btn.invoke()
    data=json.loads(gui.root.clipboard_get())
    assert data['provider']=='Chrome GPT' and data['mode']=='Single'
    assert data['operation']['state']=='uncertain'
    assert data['ui_selection']['mode']=='Relay test'
