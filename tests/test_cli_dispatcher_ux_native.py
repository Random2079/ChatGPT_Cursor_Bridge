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
    # Connection/restore are now real read-only operations. Isolate them too,
    # not just send: GUI regressions must never launch or inspect a live browser.
    import bridge.cdp.launch as launch
    import bridge.cdp.client as client
    import cli_dispatcher.chrome_setup as setup
    monkeypatch.setattr(launch, "probe_cdp", lambda port: {"cdp_ok": True})
    for module, name in ((launch, "start_bridge_chrome"), (launch, "show_bridge_chrome_windows"),
                         (client, "list_targets"), (setup, "create_tab")):
        monkeypatch.setattr(module, name, forbidden)
    monkeypatch.setattr(mod.ChromeGptProvider, "connect", lambda self, *, pin: pin)
    monkeypatch.setattr(mod.ChromeGptProvider, "restore", lambda self, pin: self.connect(pin=pin))
    monkeypatch.setattr(mod.ChromeGptProvider, "list_pinned_targets", lambda self: [])
    monkeypatch.setattr(mod.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(mod.messagebox, "showerror", lambda *a, **k: None)
    root = tk.Toplevel(desktop_root)
    root.withdraw()
    app = mod.CliChatApp(root)
    root.update()
    yield app
    app._cancel_chrome_setup()
    _pump(app, lambda: not getattr(app, "_chrome_connecting", False))
    for callback in root.tk.call("after", "info"):
        root.after_cancel(callback)
    root.destroy()
    del app
    gc.collect()


def test_native_starts_on_chat_with_real_tab_ids(gui):
    assert gui.mode_var.get() == "Single"
    assert gui.send_btn.cget("text") == "Отправить"
    assert len(gui._ux.notebook.tabs()) == 3
    assert all(gui._ux.tab_ids.values())
    assert gui._shell_tab_key() == "chats"


def test_native_tabs_select_chats_and_restore_queue(gui):
    from cli_dispatcher.ux import select_tab
    select_tab(gui._ux, "chats")
    gui.root.update()
    assert gui.mode_var.get() == "Single"
    assert gui.send_btn.cget("text") == "Отправить"
    select_tab(gui._ux, "tasks")
    gui.root.update()
    assert gui.mode_var.get() == "Queue"


def test_native_busy_does_not_allow_mode_change(gui):
    from cli_dispatcher.ux import select_tab
    gui._set_busy(True)
    # Even a queued tab callback must not route the in-flight completion elsewhere.
    gui._ux.notebook.event_generate("<<NotebookTabChanged>>")
    gui.root.update()
    assert gui.mode_var.get() == "Single"
    assert str(gui.stop_btn.cget("state")) == "normal"
    gui._set_busy(False)
    select_tab(gui._ux, "chats")
    gui.root.update()
    assert gui.mode_var.get() == "Single"


def test_native_queue_accepts_second_task_while_first_busy(gui, tmp_path, monkeypatch):
    from cli_dispatcher.ux import select_tab
    select_tab(gui._ux, "tasks")
    gui.root.update()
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
    from cli_dispatcher.ux import select_tab
    select_tab(gui._ux, "tasks")
    gui.root.update()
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
    select_tab(gui._ux, "tasks")
    gui.root.update()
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
    from cli_dispatcher.ux import select_tab
    select_tab(gui._ux, "tasks")
    gui.root.update()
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
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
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
    connect_calls = []
    monkeypatch.setattr(gui, '_chrome_connect_picked', lambda *a, **k: connect_calls.append((a, k)))
    gui._open_selected_chat()
    assert connect_calls == []
    assert gui.provider_name.get() == 'Chrome GPT'
    assert gui.session_var.get() == 'selected-pin'
    assert gui.store.get_active_chat_id('Chrome GPT') == meta.id
    assert 'локальная история' in gui.status_var.get().lower()


def test_native_open_local_history_paths_share_handler_and_stay_offline(gui, monkeypatch):
    from cli_dispatcher.session_store import ChatMessage

    chrome_connect = []
    monkeypatch.setattr(gui, '_chrome_connect_picked', lambda *a, **k: chrome_connect.append((a, k)))
    # Button and list activation share _on_left_list_activate (wired in ux.py).
    assert gui.chats_list.bind('<Double-Button-1>')
    assert gui.chats_list.bind('<Return>')

    gui.store.append_message(
        'Chrome GPT',
        ChatMessage(role='user', text='local chrome marker', provider='Chrome GPT'),
    )
    gui.store.set_session_id('Chrome GPT', 'offline-chrome-pin')
    chrome_meta = gui.store.list_chats(key='Chrome GPT')[0]
    chrome_id = chrome_meta.id

    gui.provider_name.set('Codex')
    gui._on_provider_change()
    gui._chat_id_by_list_index = [chrome_id]
    gui.chats_list.delete(0, 'end')
    gui.chats_list.insert('end', chrome_meta.title)
    gui.chats_list.selection_set(0)
    gui._on_left_list_activate()
    assert chrome_connect == []
    assert not getattr(gui, '_chrome_connecting', False)
    assert gui.provider_name.get() == 'Chrome GPT'
    assert gui.session_var.get() == 'offline-chrome-pin'
    assert gui.store.get_active_chat_id('Chrome GPT') == chrome_id
    assert 'local chrome marker' in gui.chat.get('1.0', 'end')
    assert not (gui._chrome_state == 'ready' and gui._chrome_verified_pin == 'offline-chrome-pin')
    assert 'Подключить' in gui.status_var.get()

    gui.store.append_message(
        'Codex',
        ChatMessage(role='user', text='cli local marker', provider='Codex'),
    )
    gui.store.set_session_id('Codex', 'cli-sess-keep')
    first = gui.store.get_active_chat_id('Codex')
    gui.store.start_new_chat('Codex')
    gui.store.append_message(
        'Codex',
        ChatMessage(role='user', text='other chat', provider='Codex'),
    )
    assert gui.store.get_active_chat_id('Codex') != first
    gui._chat_id_by_list_index = [first]
    gui.chats_list.delete(0, 'end')
    gui.chats_list.insert('end', 'Codex kept')
    gui.chats_list.selection_set(0)
    gui.open_selected_btn.invoke()
    assert gui.store.get_session_id('Codex') == 'cli-sess-keep'
    assert gui.store.get_active_chat_id('Codex') == first
    assert gui.session_var.get() == 'cli-sess-keep'
    assert 'cli local marker' in gui.chat.get('1.0', 'end')

    chats_before = {c.id for c in gui.store.list_chats(include_archived=True)}
    gui._chat_id_by_list_index = ['missing-local-id']
    gui.chats_list.delete(0, 'end')
    gui.chats_list.insert('end', 'ghost')
    gui.chats_list.selection_set(0)
    gui._open_selected_chat()
    assert 'не найдена' in gui.status_var.get().lower()
    assert {c.id for c in gui.store.list_chats(include_archived=True)} == chats_before
    assert gui.store.path.is_file()
    assert chrome_id in chats_before
    gui.store.open_chat(chrome_id)
    assert any(m.text == 'local chrome marker' for m in gui.store.get_messages('Chrome GPT'))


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
    gui._chrome_first_run()
    _pump(gui, lambda: gui.store.get_session_id('Chrome GPT') == 'owned-conversation')
    assert gui.provider_name.get() == 'Chrome GPT'
    assert gui.session_var.get() == 'owned-conversation'
    assert calls == ['prepare', 'check', ('connect', 'owned-conversation')]
    assert 'проверен' in gui.status_var.get()
    # System readiness line is OK; connect must not invent a user/assistant turn.
    msgs = gui.store.get_messages('Chrome GPT')
    assert all(m.role == 'system' for m in msgs)
    assert not any(m.role in ('user', 'assistant') for m in msgs)
    assert 'Подключено' in gui.chat.get('1.0', 'end')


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
    assert 'Подключиться' in text
    assert '/c/' not in text and 'profile' not in text
    assert str(gui.chrome_connect_btn.cget('text')) == 'Подключиться'


def test_native_chrome_worker_exception_finishes_and_blocks_retry(gui, monkeypatch):
    gui.store.open_chrome_conversation('failure-chat')
    gui._open_connected_chrome_chat()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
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
    assert str(gui.send_btn.cget('state')) == 'disabled'
    assert 'SEND_UNCERTAIN' in gui.chrome_connection_var.get()


def test_native_chrome_deadline_ignores_late_response(gui, monkeypatch):
    import threading
    from cli_dispatcher.providers.base import TurnResult
    gate=threading.Event()
    gui.store.open_chrome_conversation('slow-chat')
    gui._open_connected_chrome_chat()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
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
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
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
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    gui.store.chrome_begin('blocked','already attempted')
    gui._manual_resume()
    assert 'не снимает блокировку' in gui.status_var.get()
    assert gui.store._data['chrome_operations']['blocked']['state'] == 'pending'


def test_native_storage_error_ends_busy_but_keeps_safety_block(gui, monkeypatch):
    from cli_dispatcher.providers.base import TurnResult
    gui.store.open_chrome_conversation('disk-failure')
    gui._open_connected_chrome_chat()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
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
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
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


def test_native_main_connect_discovers_then_opens_selected_tab_without_send(gui, monkeypatch):
    gui.root.deiconify()
    gui.root.update()
    from cli_dispatcher.ux import select_tab
    from cli_dispatcher import ux as dispatcher_ux
    provider = gui.providers['Chrome GPT']
    monkeypatch.setattr(provider, 'list_pinned_targets', lambda: [
        {'conversation_id': 'explicit-tab', 'title': 'Test conversation', 'target_id': 'target', 'url': 'https://chatgpt.com/c/explicit-tab'}])
    select_tab(gui._ux, 'chats'); gui.root.update()
    gui.provider_name.set('Chrome GPT'); gui._on_provider_change()
    gui.input.insert('1.0', 'draft must survive connection')
    assert gui.send_btn.cget('text') == 'Подключиться'
    assert 'Сейчас:' in gui.chrome_progress_var.get()
    assert 'Далее:' in gui.chrome_progress_var.get()
    gui.send_btn.invoke()  # Connect must work even with NO prompt; never sends it.
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    assert gui._shell_tab_key() == 'chats'
    assert gui._ux.chrome_chat_ids == ['explicit-tab']
    assert not gui.store.get_session_id('Chrome GPT')
    assert 'ждём вас' in gui.chrome_progress_var.get().lower()
    assert dispatcher_ux.CHROME_BTN_CONNECT_SELECTED in gui.chrome_connection_var.get()
    gui._ux.chrome_chat_list.selection_set(0)
    gui._ux.chrome_chat_list.event_generate('<<ListboxSelect>>')
    gui.root.update()
    assert gui.send_btn.cget('text') == dispatcher_ux.CHROME_BTN_CONNECT_SELECTED
    gui.chrome_connect_btn.invoke()
    _pump(gui, lambda: gui._chrome_verified_pin == 'explicit-tab')
    assert gui._shell_tab_key() == 'chats'
    assert gui.session_var.get() == gui.chrome_pin_var.get() == 'explicit-tab'
    assert gui.send_btn.cget('text') == 'Отправить'
    assert '/c/explicit-tab' in gui.selected_chat_var.get()
    assert 'Проверено' in gui.chrome_connection_var.get()
    assert 'Подключено' in gui.chrome_progress_var.get()
    assert not gui.resume_btn.winfo_manager()
    # Connect may leave a system readiness line in local history — never a user turn/send.
    msgs = gui.store.get_messages('Chrome GPT')
    assert all(m.role == 'system' for m in msgs)
    assert not any(m.role == 'user' for m in msgs)
    assert 'Подключено' in gui.chat.get('1.0', 'end')
    assert not gui.store._data.get('chrome_operations')


def test_native_slow_connect_ignores_double_click_and_provider_change(gui, monkeypatch):
    import threading
    from cli_dispatcher import ux as dispatcher_ux
    from cli_dispatcher.ux import select_tab

    gate = threading.Event()
    calls = []

    def slow_connect(*, pin):
        calls.append(pin)
        gate.wait(4)
        return pin

    select_tab(gui._ux, 'chats')
    gui.root.update()
    gui.provider_name.set('Chrome GPT')
    gui._on_provider_change()
    gui._ux.chrome_chat_ids[:] = ['only-once']
    gui._ux.chrome_chat_list.insert('end', 'Only once')
    gui._ux.chrome_chat_list.selection_set(0)
    gui._chrome_picking = True
    gui._chrome_wait_user = True
    gui._chrome_flow_step = 2
    gui._sync_chrome_ui()
    monkeypatch.setattr(gui.providers['Chrome GPT'], 'connect', slow_connect)
    try:
        gui.send_btn.invoke()
        gui.send_btn.invoke()
        gui._chrome_connect_selected()
        gui.provider_name.set('Codex')
        gui._on_provider_change()
        assert gui.provider_name.get() == 'Chrome GPT'
        assert str(gui.provider_box.cget('state')) == 'disabled'
        assert 'выполняется' in gui.chrome_progress_var.get().lower()
        assert len(calls) == 1
        gate.set()
        _pump(gui, lambda: gui._chrome_verified_pin == 'only-once')
        assert calls == ['only-once']
        assert gui.send_btn.cget('text') == 'Отправить'
        assert gui.session_var.get() == 'only-once'
    finally:
        gate.set()


def test_native_connect_fail_restores_controls_with_stage(gui, monkeypatch):
    from cli_dispatcher.ux import select_tab

    select_tab(gui._ux, 'chats')
    gui.root.update()
    gui.provider_name.set('Chrome GPT')
    gui._on_provider_change()
    monkeypatch.setattr(
        gui.providers['Chrome GPT'],
        'connect',
        lambda **kw: (_ for _ in ()).throw(RuntimeError('cdp target missing')),
    )
    gui._ux.chrome_chat_ids[:] = ['broken']
    gui._ux.chrome_chat_list.insert('end', 'Broken')
    gui._ux.chrome_chat_list.selection_set(0)
    gui._chrome_picking = True
    gui._chrome_connect_selected()
    _pump(gui, lambda: gui._chrome_state == 'error')
    detail = gui.chrome_connection_var.get().lower()
    assert 'проверк' in detail or 'открытие выбранного' in detail
    assert 'cdp target missing' in gui.chrome_connection_var.get()
    assert 'Подключиться' in gui.chrome_connection_var.get()
    assert gui.send_btn.cget('text') == 'Подключиться'
    assert str(gui.send_btn.cget('state')) == 'normal'
    assert str(gui.provider_box.cget('state')) == 'readonly'


def test_native_discovery_fail_unlocks_connect_button(gui, monkeypatch):
    """Stage-1 CDP failure must not leave primary stuck as disabled «Подключить выбранный»."""
    from cli_dispatcher.ux import select_tab

    select_tab(gui._ux, 'chats')
    gui.root.update()
    gui.provider_name.set('Chrome GPT')
    gui._on_provider_change()
    monkeypatch.setattr(
        gui.providers['Chrome GPT'],
        'list_pinned_targets',
        lambda: (_ for _ in ()).throw(RuntimeError('Chrome недоступен')),
    )
    gui.send_btn.invoke()  # «Подключиться» → discovery worker
    _pump(gui, lambda: gui._chrome_state == 'error')
    assert not gui._chrome_picking
    assert not gui._chrome_connecting
    assert 'боковой панели' in gui.chrome_connection_var.get().lower() or 'панел' in gui.chrome_connection_var.get().lower()
    assert gui.send_btn.cget('text') == 'Подключиться'
    assert str(gui.send_btn.cget('state')) == 'normal'
    assert 'Не подключён' in gui.chat.get('1.0', 'end')


def test_native_hide_blocked_until_verified_and_offline_hint_uses_connect(gui, monkeypatch):
    from cli_dispatcher import ux as dispatcher_ux
    from cli_dispatcher.session_store import ChatMessage
    import cli_dispatcher.app as app_mod

    shown = []
    monkeypatch.setattr(app_mod.messagebox, 'showinfo', lambda *a, **k: shown.append(a))
    gui.provider_name.set('Chrome GPT')
    gui._on_provider_change()
    gui.chrome_pin_var.set('only-pin-field')
    gui._chrome_state = 'unchecked'
    gui._chrome_verified_pin = None
    # Hide must not succeed on a pin field alone.
    gui._chrome_hide_window()
    assert shown
    assert dispatcher_ux.CHROME_BTN_CONNECT in gui.chrome_setup_var.get()
    assert gui._chrome_state != 'ready'

    gui.store.append_message(
        'Chrome GPT',
        ChatMessage(role='user', text='offline marker', provider='Chrome GPT'),
    )
    gui.store.set_session_id('Chrome GPT', 'offline-hint-pin')
    meta = gui.store.list_chats(key='Chrome GPT')[0]
    gui._chat_id_by_list_index = [meta.id]
    gui.chats_list.delete(0, 'end')
    gui.chats_list.insert('end', meta.title)
    gui.chats_list.selection_set(0)
    gui._open_selected_chat()
    assert dispatcher_ux.CHROME_BTN_CONNECT in gui.status_var.get()
    assert 'Подключить ChatGPT' not in gui.status_var.get()


def test_native_cancel_ignores_late_connect_result(gui, monkeypatch):
    import threading

    gate = threading.Event()

    def slow_connect(*, pin):
        gate.wait(4)
        return 'late-other-chat'

    monkeypatch.setattr(gui.providers['Chrome GPT'], 'connect', slow_connect)
    gui._chrome_connect_picked('wanted')
    op = gui._chrome_op_id
    gui.stop_btn.invoke()
    assert not gui._chrome_connecting
    assert gui._chrome_op_id != op
    gate.set()
    _pump(gui, lambda: True)
    gui._drain_ui()
    assert gui.store.get_session_id('Chrome GPT') in (None, '')
    assert gui._chrome_verified_pin is None


def test_native_first_run_seed_wait_visible_on_chats(gui, monkeypatch):
    import cli_dispatcher.chrome_setup as setup_mod
    import bridge.cdp.launch as launch
    import threading

    ready = threading.Event()

    class Setup:
        def __init__(self, **kw):
            pass

        def prepare(self):
            return 'unique-seed-text'

        def check(self):
            ready.wait(4)
            return None

    monkeypatch.setattr(setup_mod, 'ChromeSetup', Setup)
    monkeypatch.setattr(launch, 'probe_cdp', lambda port: {'cdp_ok': True})
    monkeypatch.setattr(launch, 'show_bridge_chrome_windows', lambda port: None)
    gui._chrome_first_run()
    _pump(gui, lambda: bool(gui.chrome_seed_var.get()))
    assert gui._shell_tab_key() == 'chats'
    assert gui.chrome_seed_row.winfo_manager()
    assert gui.chrome_seed_var.get() == 'unique-seed-text'
    assert 'ждём вас' in gui.chrome_progress_var.get().lower()
    assert 'ОДИН РАЗ' in gui.chrome_connection_var.get()
    assert 'Шаг 2/4' in gui.chrome_setup_var.get()
    gui._cancel_chrome_setup()
    ready.set()
    _pump(gui, lambda: not gui._chrome_connecting)
    assert not gui.chrome_seed_row.winfo_manager()


def test_native_restart_restores_exact_history_not_global_pin_and_preserves_uncertain(gui, monkeypatch):
    import copy
    import tkinter as tk
    from cli_dispatcher.app import CliChatApp
    from cli_dispatcher.session_store import ChatMessage
    from cli_dispatcher import ux as dispatcher_ux
    from cli_dispatcher.ux import select_tab
    first = gui.store.open_chrome_conversation('saved-a')
    gui.store.rename_chat(first, 'Saved A')
    gui.store.append_message('Chrome GPT', ChatMessage('assistant', 'history A', 'Chrome GPT'))
    gui.store.open_chrome_conversation('saved-b')
    gui.store.append_message('Chrome GPT', ChatMessage('assistant', 'history B', 'Chrome GPT'))
    gui.store.chrome_begin('old-uncertain', 'old payload')
    gui.store.chrome_finish('old-uncertain', confirmed=False, detail='keep me')
    uncertain = copy.deepcopy(gui.store._data['chrome_operations'])
    gui.store.open_chat(first)
    gui.budget.set_pin('different-global-pin')
    gui.store._data['last_chat_provider'] = 'Chrome GPT'
    gui.store.save()
    window = tk.Toplevel(gui.root.master)
    window.withdraw()
    restarted = CliChatApp(window)
    calls = []
    monkeypatch.setattr(restarted.providers['Chrome GPT'], 'restore', lambda pin: (calls.append(pin) or pin))
    monkeypatch.setattr(
        restarted.providers['Chrome GPT'],
        'list_pinned_targets',
        lambda: [{
            'conversation_id': 'saved-a',
            'title': 'Saved A',
            'target_id': 't-a',
            'url': 'https://chatgpt.com/c/saved-a',
        }],
    )
    try:
        window.deiconify()  # Listbox selection events require a mapped test window.
        select_tab(restarted._ux, 'chats'); window.update()
        assert restarted.provider_name.get() == 'Chrome GPT'
        assert restarted.session_var.get() == 'saved-a'
        assert 'history A' in restarted.chat.get('1.0', 'end')
        assert 'history B' not in restarted.chat.get('1.0', 'end')
        assert restarted._chrome_verified_pin is None
        assert 'не проверено' in restarted.chrome_connection_var.get()
        assert restarted.send_btn.cget('text') == 'Подключиться'
        # Saved session must NOT skip picker — discover → explicit select → Connect Selected.
        restarted.send_btn.invoke()
        _pump(restarted, lambda: not getattr(restarted, '_chrome_connecting', False))
        assert calls == []
        assert restarted._chrome_picking
        assert restarted._ux.chrome_chat_ids == ['saved-a']
        restarted._ux.chrome_chat_list.selection_set(0)
        restarted._ux.chrome_chat_list.event_generate('<<ListboxSelect>>')
        window.update()
        assert restarted.send_btn.cget('text') == dispatcher_ux.CHROME_BTN_CONNECT_SELECTED
        restarted.send_btn.invoke()
        _pump(restarted, lambda: restarted._chrome_verified_pin == 'saved-a')
        assert calls == ['saved-a']
        assert restarted.store.get_active_chat_id('Chrome GPT') == first
        assert restarted.session_var.get() == restarted.chrome_pin_var.get() == 'saved-a'
        assert restarted._chrome_verified_pin == 'saved-a'
        assert restarted.store._data['chrome_operations'] == uncertain
        assert restarted.send_btn.cget('text') == 'Отправить'
    finally:
        for callback in window.tk.call('after', 'info'):
            command = window.tk.call('after', 'info', callback)[0]
            if command in (window._tclCommands or []):
                window.after_cancel(callback)
        window.destroy()


def test_native_failed_restore_keeps_history_and_draft_without_send_operation(gui, monkeypatch):
    from cli_dispatcher.session_store import ChatMessage
    gui.store.open_chrome_conversation('saved-failure')
    gui.store.append_message('Chrome GPT', ChatMessage('assistant', 'keep history'))
    def fail(pin):
        raise RuntimeError('browser unavailable')
    monkeypatch.setattr(gui.providers['Chrome GPT'], 'restore', fail)
    gui._open_connected_chrome_chat()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    assert 'Не подключён' in gui.chrome_connection_var.get()
    assert gui.send_btn.cget('text') == 'Подключиться'
    assert 'keep history' in gui.chat.get('1.0', 'end')
    assert not gui.store._data.get('chrome_operations')
    assert gui.store.get_session_id('Chrome GPT') == 'saved-failure'


def test_native_uncertain_reopen_is_visible_blocked_and_never_cleared(gui):
    import copy
    gui.store.open_chrome_conversation('blocked-saved')
    gui.store.chrome_begin('blocked-saved', 'old uncertain payload')
    before = copy.deepcopy(gui.store._data['chrome_operations'])
    gui._open_connected_chrome_chat()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    assert gui.store._data['chrome_operations'] == before
    assert 'SEND_UNCERTAIN' in gui.chrome_connection_var.get()
    assert str(gui.send_btn.cget('state')) == 'disabled'
    assert not gui.resume_btn.winfo_manager()


def test_native_selected_page_stays_visible_during_and_after_send(gui, monkeypatch):
    from cli_dispatcher.ux import select_tab
    from cli_dispatcher.providers.base import TurnResult
    select_tab(gui._ux, 'chats'); gui.root.update()
    gui.root.deiconify(); gui.root.update()
    page = gui._shell_pages['chats']
    selected = gui._ux.notebook.select()
    try:
        gui._set_busy(True); gui.root.update()
        assert gui._ux.notebook.select() == selected
        assert page.winfo_ismapped()
        gui._set_busy(False); gui.root.update()
        assert gui._ux.notebook.select() == selected
        assert page.winfo_ismapped()
        monkeypatch.setattr(gui.providers['Codex'], 'send', lambda *a, **kw: TurnResult(text='visible answer', session_id='session'))
        gui.input.insert('1.0', 'question'); gui.send_btn.invoke()
        _pump(gui, lambda: not gui._busy)
        gui.root.update()
        assert page.winfo_ismapped()
        assert gui._ux.notebook.select() == selected
        assert 'visible answer' in gui.chat.get('1.0', 'end')
    finally:
        gui.root.withdraw()


@pytest.mark.parametrize('flag', ['draft', 'streaming'])
def test_native_busy_browser_or_draft_requires_readiness_check_without_submit(gui, flag):
    gui.store.open_chrome_conversation('not-ready')
    gui.providers['Chrome GPT'].connection_info = {flag: True}
    gui._open_connected_chrome_chat()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    gui.input.insert('1.0', 'preserve this draft')
    assert gui.send_btn.cget('text') == 'Проверить готовность'
    gui.send_btn.invoke()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    assert not gui.store._data.get('chrome_operations')
    assert gui.input.get('1.0', 'end-1c') == 'preserve this draft'
    msgs = gui.store.get_messages('Chrome GPT')
    assert all(m.role == 'system' for m in msgs)
    assert not any(m.role in ('user', 'assistant') for m in msgs)


def test_native_launch_builds_app_once_when_optional_taskbar_fails(gui, monkeypatch):
    import tkinter as tk
    import cli_dispatcher.app as mod
    import cli_dispatcher.win_taskbar as taskbar
    window = tk.Toplevel(gui.root.master)
    window.withdraw()
    original = mod.CliChatApp
    built = []
    def build(root):
        app = original(root)
        built.append(app)
        return app
    def fail(*a):
        raise OSError('optional taskbar failed')
    monkeypatch.setattr(mod.tk, 'Tk', lambda: window)
    monkeypatch.setattr(mod, 'CliChatApp', build)
    monkeypatch.setattr(taskbar, 'icon_path', lambda: None)
    monkeypatch.setattr(taskbar, 'apply_to_tk_root', fail)
    monkeypatch.setattr(window, 'call', window.tk.call, raising=False)
    monkeypatch.setattr(window, 'mainloop', lambda: window.update())
    try:
        mod.main()
        assert len(built) == 1
        assert len(built[0]._ux.notebook.tabs()) == 3
        assert built[0].send_btn.cget('text') == 'Отправить'
    finally:
        for callback in window.tk.call('after', 'info'):
            command = window.tk.call('after', 'info', callback)[0]
            if command in (window._tclCommands or []):
                window.after_cancel(callback)
        window.destroy()


def test_native_connect_with_saved_session_cannot_skip_picker(gui, monkeypatch):
    """Saved local history is not verified readiness — Connect must open sidebar picker."""
    from cli_dispatcher import ux as dispatcher_ux
    from cli_dispatcher.ux import select_tab

    restores = []
    gui.store.open_chrome_conversation('saved-local')
    gui.provider_name.set('Chrome GPT')
    gui._on_provider_change()
    select_tab(gui._ux, 'chats')
    gui.root.update()
    assert gui._chrome_verified_pin is None
    assert gui.send_btn.cget('text') == 'Подключиться'
    monkeypatch.setattr(
        gui.providers['Chrome GPT'],
        'restore',
        lambda pin: restores.append(pin) or pin,
    )
    monkeypatch.setattr(
        gui.providers['Chrome GPT'],
        'list_pinned_targets',
        lambda: [{
            'conversation_id': 'sidebar-row',
            'title': 'From sidebar',
            'target_id': 't1',
            'url': 'https://chatgpt.com/c/sidebar-row',
        }],
    )
    gui.send_btn.invoke()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    assert restores == []
    assert gui._chrome_picking
    assert gui.chrome_picker.winfo_manager()
    assert gui._ux.chrome_chat_ids == ['sidebar-row']
    assert dispatcher_ux.CHROME_BTN_CONNECT_SELECTED in (
        gui.send_btn.cget('text'),
        gui.chrome_connection_var.get(),
    )


def test_native_primary_connect_selected_reachable_at_960x620_with_picker_and_long_error(gui):
    """Primary Connect Selected must stay inside the supported window with picker + long error."""
    from cli_dispatcher import ux as dispatcher_ux
    from cli_dispatcher.ux import select_tab

    gui.root.geometry('960x620')
    gui.root.minsize(960, 620)
    gui.root.deiconify()
    gui.root.update_idletasks()
    gui.root.update()
    select_tab(gui._ux, 'chats')
    gui.provider_name.set('Chrome GPT')
    gui._on_provider_change()
    gui._chrome_picking = True
    gui._chrome_wait_user = True
    gui._chrome_flow_step = 2
    gui._chrome_detail = (
        "Не подключён · этап «открытие выбранного чата / проверка»: "
        "ChatGPT conversation mismatch — pinned='6ad9065a-8d94-83ed-82dd-f713b472d8df' "
        "current=None href='about:blank' — refuse (Bridge-only chat required). "
        "История сохранена. Дальше: исправьте причину и снова нажмите «Подключиться». "
        + ("техническая деталь · " * 24)
    )
    gui._ux.chrome_chat_ids[:] = ['a', 'b', 'c']
    gui._ux.chrome_chat_list.delete(0, 'end')
    for title in ('Chat one', 'Chat two', 'Chat three'):
        gui._ux.chrome_chat_list.insert('end', title)
    after = gui.chrome_progress_label if hasattr(gui, 'chrome_progress_label') else gui.chrome_chat_status
    if not gui.chrome_picker.winfo_manager():
        gui.chrome_picker.pack(fill='x', pady=4, after=after)
    gui._ux.chrome_chat_list.selection_set(1)
    gui._sync_chrome_ui()
    gui._layout_shell_page('chats')
    gui.root.update_idletasks()
    gui.root.update()
    assert gui.chrome_picker.winfo_ismapped()
    assert gui._ux.chrome_chat_list.winfo_ismapped()
    assert gui._ux.chrome_chat_list.winfo_height() >= 40
    assert gui._ux.chrome_chat_list.winfo_rooty() + gui._ux.chrome_chat_list.winfo_height() <= gui.root.winfo_rooty() + gui.root.winfo_height()
    assert gui.send_btn.cget('text') == dispatcher_ux.CHROME_BTN_CONNECT_SELECTED
    gui.root.update_idletasks()
    btn_bottom = gui.send_btn.winfo_rooty() + gui.send_btn.winfo_height()
    root_bottom = gui.root.winfo_rooty() + gui.root.winfo_height()
    assert gui.send_btn.winfo_height() > 0
    assert btn_bottom <= root_bottom + 2, (
        f'primary button below window: btn_bottom={btn_bottom} root_bottom={root_bottom}'
    )
    assert gui.send_btn.winfo_rooty() >= gui.root.winfo_rooty() - 2
    gui.root.withdraw()
