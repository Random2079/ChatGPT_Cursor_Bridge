"""Project-task scenario must survive Chrome GPT connect / abort / tab hops.

Offline (no CDP/Send) + optional native Tk. Live Send is never exercised.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from cli_dispatcher import ux as dispatcher_ux


@pytest.fixture(autouse=True)
def isolated_dispatcher_home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))


_BARE_ROOT = None


def _bare_root():
    """Reuse one Tk root — destroying between tests breaks later Tcl inits on Windows."""
    global _BARE_ROOT
    import tkinter as tk

    if _BARE_ROOT is not None:
        try:
            _BARE_ROOT.winfo_exists()
            return _BARE_ROOT
        except tk.TclError:
            _BARE_ROOT = None
    try:
        _BARE_ROOT = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    _BARE_ROOT.withdraw()
    return _BARE_ROOT


def _bare_app():
    """Minimal CliChatApp shell for unit tests without full Tk build."""
    import tkinter as tk

    from cli_dispatcher.app import CliChatApp

    root = _bare_root()
    host = tk.Frame(root)
    host.pack()
    app = CliChatApp.__new__(CliChatApp)
    app.root = root
    app.mode_var = tk.StringVar(master=root, value="Project task")
    app.provider_name = tk.StringVar(master=root, value="Chrome GPT")
    app.project_var = tk.StringVar(master=root, value=r"C:\Dev\DS\fake_proj")
    app.test_cmd_var = tk.StringVar(master=root, value="python check_ok.py")
    app.status_var = tk.StringVar(master=root, value="")
    app.chrome_pin_var = tk.StringVar(master=root, value="")
    app.chrome_setup_var = tk.StringVar(master=root, value="")
    app.input = tk.Text(host, height=2, width=40)
    app.input.insert("1.0", "ship the feature")
    app._project_ui = SimpleNamespace(
        scope=tk.StringVar(master=root, value="src/"), refresh_choices=lambda: None
    )
    app.project_chat_ids = [None, "pin-abc"]
    app.project_chat_box = SimpleNamespace(current=lambda *a: 1 if a else None)
    app._ux = SimpleNamespace(
        task_kind_var=tk.StringVar(
            master=root,
            value=dispatcher_ux.TASK_KIND_DISPLAY[dispatcher_ux.TASK_KIND_PROJECT],
        ),
        _last_tab=dispatcher_ux.TAB_TASKS,
        notebook=SimpleNamespace(select=lambda: "tasks-id"),
        tab_ids={
            dispatcher_ux.TAB_CHATS: "chats-id",
            dispatcher_ux.TAB_TASKS: "tasks-id",
            dispatcher_ux.TAB_SETTINGS: "settings-id",
        },
    )
    app._chrome_return_mode = None
    app._chrome_return_tab = None
    app._chrome_return_snapshot = None
    app._chrome_picking = False
    app._chrome_connecting = False
    app._busy = False
    app._project_loop_active = False
    app._project_preparing = False
    app._is_project_mode = lambda: app.mode_var.get() == "Project task"
    app._sync_shell_from_mode = MagicMock()
    app._on_mode_change = MagicMock()
    app._set_chrome_setup = MagicMock()
    app._chrome_select_project_chat_pin = MagicMock(
        side_effect=lambda cid: CliChatApp._chrome_select_project_chat_pin(app, cid)
    )
    app._chrome_remember_return_context = (
        lambda: CliChatApp._chrome_remember_return_context(app)
    )
    app._chrome_clear_return_context = lambda: CliChatApp._chrome_clear_return_context(app)
    app._chrome_restore_return_context = (
        lambda **kw: CliChatApp._chrome_restore_return_context(app, **kw)
    )
    app._shell_tab_key = lambda: (
        dispatcher_ux.TAB_CHATS
        if app._ux._last_tab == dispatcher_ux.TAB_CHATS
        else dispatcher_ux.TAB_TASKS
    )
    app._apply_mode_from_shell = lambda: CliChatApp._apply_mode_from_shell(app)
    app._bare_host = host
    return app, host


def _cleanup_bare(host) -> None:
    try:
        host.destroy()
    except Exception:  # noqa: BLE001
        pass


def test_remember_snapshot_keeps_project_fields():
    app, host = _bare_app()
    try:
        app._chrome_remember_return_context()
        assert app._chrome_return_mode == "Project task"
        snap = app._chrome_return_snapshot
        assert snap["project"].endswith("fake_proj")
        assert snap["goal"] == "ship the feature"
        assert snap["test_cmd"] == "python check_ok.py"
        assert snap["scope"] == "src/"
    finally:
        _cleanup_bare(host)


def test_apply_mode_from_shell_does_not_force_queue_or_single_during_chrome_pick():
    app, host = _bare_app()
    try:
        app._chrome_remember_return_context()
        app._ux._last_tab = dispatcher_ux.TAB_CHATS
        app._chrome_picking = True
        app._ux.task_kind_var.set(
            dispatcher_ux.TASK_KIND_DISPLAY[dispatcher_ux.TASK_KIND_QUEUE]
        )
        app.mode_var.set("Single")
        app._apply_mode_from_shell()
        assert app.mode_var.get() == "Project task"
        assert app._ux.task_kind_var.get() == dispatcher_ux.TASK_KIND_DISPLAY[
            dispatcher_ux.TASK_KIND_PROJECT
        ]
        assert app._chrome_return_mode == "Project task"
    finally:
        _cleanup_bare(host)


def test_restore_after_connect_returns_project_and_pins_chat():
    app, host = _bare_app()
    try:
        app._chrome_remember_return_context()
        app._ux._last_tab = dispatcher_ux.TAB_CHATS
        app.mode_var.set("Single")
        app.project_var.set("")
        app.test_cmd_var.set("")
        app.input.delete("1.0", "end")
        app._project_ui.scope.set("")
        ok = app._chrome_restore_return_context(cid="pin-abc")
        assert ok is True
        assert app.mode_var.get() == "Project task"
        assert app.project_var.get().endswith("fake_proj")
        assert app.test_cmd_var.get() == "python check_ok.py"
        assert app.input.get("1.0", "end-1c") == "ship the feature"
        assert app._project_ui.scope.get() == "src/"
        assert app._chrome_return_mode is None
        app._sync_shell_from_mode.assert_called_with("Project task", select_tab=True)
        app._chrome_select_project_chat_pin.assert_called_with("pin-abc")
    finally:
        _cleanup_bare(host)


def _stub_chrome_apply_deps(app):
    app.store = SimpleNamespace(
        open_chrome_conversation=MagicMock(),
        get_active_chat_id=lambda _k: "local-1",
        _find_chat=lambda _id: {"id": "local-1", "title": "Chrome GPT"},
        rename_chat=MagicMock(),
        append_message=MagicMock(),
    )
    app.budget = SimpleNamespace(set_pin=MagicMock())
    app.providers = {
        "Chrome GPT": SimpleNamespace(
            connection_info={"title": "QA chat", "draft": False, "streaming": False}
        )
    }
    app.chrome_picker = SimpleNamespace(pack_forget=MagicMock())
    app.chrome_seed_row = SimpleNamespace(pack_forget=MagicMock())
    app._append_view = MagicMock()
    app._sync_chrome_ui = MagicMock()
    app._load_history = MagicMock()
    app._refresh_budget_label = MagicMock()


def test_apply_chrome_connection_restores_project_not_single():
    from cli_dispatcher.app import CliChatApp

    app, host = _bare_app()
    try:
        app._chrome_remember_return_context()
        _stub_chrome_apply_deps(app)
        restored = []

        def restore(*, cid=None):
            restored.append(cid)
            app.mode_var.set("Project task")
            app._chrome_clear_return_context()
            return True

        app._chrome_restore_return_context = restore
        CliChatApp._apply_chrome_connection(app, "pin-abc")
        assert restored == ["pin-abc"]
        assert app.mode_var.get() == "Project task"
        assert app._chrome_state == "ready"
        assert app._chrome_verified_pin == "pin-abc"
        assert "Проектной задаче" in (app.status_var.get() or "")
        assert app.mode_var.get() != "Single"
        assert app.store.open_chrome_conversation.call_count == 1
        assert app.store.append_message.call_count == 1
    finally:
        _cleanup_bare(host)


def test_apply_chrome_connection_without_return_falls_back_to_single():
    from cli_dispatcher.app import CliChatApp

    app, host = _bare_app()
    try:
        app.mode_var.set("Single")
        app._chrome_return_mode = None
        _stub_chrome_apply_deps(app)
        CliChatApp._apply_chrome_connection(app, "pin-xyz")
        assert app.mode_var.get() == "Single"
        app._sync_shell_from_mode.assert_called_with("Single", select_tab=True)
    finally:
        _cleanup_bare(host)


def test_abort_chrome_ops_restores_project_fields():
    from cli_dispatcher.app import CliChatApp

    app, host = _bare_app()
    try:
        app._chrome_remember_return_context()
        app._chrome_picking = True
        app._chrome_connecting = True
        app._chrome_op_id = 3
        app.chrome_picker = SimpleNamespace(pack_forget=MagicMock())
        app.chrome_seed_row = SimpleNamespace(pack_forget=MagicMock())
        app._sync_chrome_ui = MagicMock()
        app.mode_var.set("Single")
        app.project_var.set("")
        CliChatApp._abort_chrome_ops(app, "cancelled")
        assert app.mode_var.get() == "Project task"
        assert app.project_var.get().endswith("fake_proj")
        assert app._chrome_picking is False
        assert app._chrome_connecting is False
        assert "Проектная задача" in app.status_var.get()
    finally:
        _cleanup_bare(host)


def test_source_guards_project_return_paths():
    """Static guard: connect must not unconditionally force Single when returning."""
    from cli_dispatcher import app as app_mod

    src = Path(app_mod.__file__).read_text(encoding="utf-8")
    apply_fn = src[
        src.index("def _apply_chrome_connection") : src.index("def _history_key")
    ]
    assert "_chrome_restore_return_context" in apply_fn
    assert 'self.mode_var.set("Single")' in apply_fn
    restore_i = apply_fn.index("_chrome_restore_return_context")
    single_i = apply_fn.index('self.mode_var.set("Single")')
    assert restore_i < single_i
    choose = src[src.index("def _chrome_choose_chat") : src.index("def _chrome_setup_steps_text")]
    assert "_chrome_remember_return_context" in choose
    assert 'self.mode_var.set("Single")' not in choose


def _native_window(tmp_path, monkeypatch):
    """Full CliChatApp on a Toplevel of the shared bare root (no second Tk())."""
    import tkinter as tk

    from cli_dispatcher.app import CliChatApp
    from cli_dispatcher import ux as ux_mod
    import cli_dispatcher.app as mod

    monkeypatch.setattr(
        "cli_dispatcher.session_store.default_data_dir", lambda: tmp_path / "data"
    )
    monkeypatch.setattr(ux_mod, "list_codex_model_choices", lambda: ["", "offline"])
    monkeypatch.setattr(ux_mod, "list_cursor_model_choices", lambda **kw: ["", "offline"])
    monkeypatch.setattr(mod.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(mod.messagebox, "showerror", lambda *a, **k: None)
    for provider in (mod.CodexCliProvider, mod.CursorCliProvider, mod.ChromeGptProvider):
        monkeypatch.setattr(
            provider, "send", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no send"))
        )
    monkeypatch.setattr(mod.ChromeGptProvider, "connect", lambda self, *, pin: pin)
    monkeypatch.setattr(
        mod.ChromeGptProvider, "restore", lambda self, pin: self.connect(pin=pin)
    )
    monkeypatch.setattr(mod.ChromeGptProvider, "list_pinned_targets", lambda self: [])
    desktop = _bare_root()
    window = tk.Toplevel(desktop)
    window.withdraw()
    gui = CliChatApp(window)
    window.update()
    return gui, window


@pytest.mark.skipif(os.environ.get("DISPATCHER_NATIVE_TESTS") != "1", reason="native Tk opt-in")
def test_native_project_connect_preserves_scenario_and_fields(tmp_path, monkeypatch):
    import tkinter as tk

    gui, window = _native_window(tmp_path, monkeypatch)
    try:
        gui.mode_var.set("Project task")
        gui._on_mode_change()
        window.update()
        proj = str(tmp_path / "proj")
        Path(proj).mkdir()
        gui.project_var.set(proj)
        gui.test_cmd_var.set("git status --short")
        gui.input.delete("1.0", tk.END)
        gui.input.insert("1.0", "goal text stay")
        if hasattr(gui._project_ui, "scope"):
            gui._project_ui.scope.set("cli_dispatcher/")

        gui._chrome_choose_chat()
        window.update()
        assert gui._chrome_return_mode == "Project task"
        assert gui.mode_var.get() == "Project task"
        assert gui._shell_tab_key() == dispatcher_ux.TAB_CHATS
        assert gui.mode_var.get() != "Queue"

        dispatcher_ux.select_tab(gui._ux, dispatcher_ux.TAB_TASKS)
        window.update()
        assert gui.mode_var.get() == "Project task"
        dispatcher_ux.select_tab(gui._ux, dispatcher_ux.TAB_CHATS)
        window.update()
        assert gui.mode_var.get() == "Project task"

        gui.providers["Chrome GPT"].connection_info = {
            "title": "Native QA",
            "draft": False,
            "streaming": False,
        }
        gui._apply_chrome_connection("native-pin-001")
        window.update()
        assert gui.mode_var.get() == "Project task"
        assert gui._shell_tab_key() == dispatcher_ux.TAB_TASKS
        assert gui.project_var.get() == proj
        assert gui.test_cmd_var.get() == "git status --short"
        assert gui.input.get("1.0", "end-1c") == "goal text stay"
        assert gui._chrome_verified_pin == "native-pin-001"
        assert "native-pin-001" in (gui.project_chat_ids or [])
        assert gui.project_chat_box.current() == gui.project_chat_ids.index("native-pin-001")
        assert gui._chrome_return_mode is None
    finally:
        gui._cancel_chrome_setup()
        window.destroy()


@pytest.mark.skipif(os.environ.get("DISPATCHER_NATIVE_TESTS") != "1", reason="native Tk opt-in")
def test_native_abort_reconnect_keeps_project_fields(tmp_path, monkeypatch):
    import tkinter as tk

    gui, window = _native_window(tmp_path, monkeypatch)
    try:
        gui.mode_var.set("Project task")
        gui._on_mode_change()
        window.update()
        gui.project_var.set(str(tmp_path / "p2"))
        gui.test_cmd_var.set("python -m pytest -q")
        gui.input.delete("1.0", tk.END)
        gui.input.insert("1.0", "abort keeps me")

        gui._chrome_choose_chat()
        window.update()
        gui._abort_chrome_ops("user cancel")
        window.update()
        assert gui.mode_var.get() == "Project task"
        assert gui._shell_tab_key() == dispatcher_ux.TAB_TASKS
        assert gui.input.get("1.0", "end-1c") == "abort keeps me"
        assert gui.test_cmd_var.get() == "python -m pytest -q"

        gui._chrome_choose_chat()
        window.update()
        assert gui.mode_var.get() == "Project task"
        gui.providers["Chrome GPT"].connection_info = {
            "title": "Reconnect",
            "draft": False,
            "streaming": False,
        }
        gui._apply_chrome_connection("reconnect-pin")
        window.update()
        assert gui.mode_var.get() == "Project task"
        assert gui.input.get("1.0", "end-1c") == "abort keeps me"
        assert gui._chrome_verified_pin == "reconnect-pin"
    finally:
        gui._cancel_chrome_setup()
        window.destroy()
