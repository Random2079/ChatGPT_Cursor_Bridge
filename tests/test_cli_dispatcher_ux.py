"""Offline tests for Dispatcher Tk UX shell — no live CLI/CDP."""

from __future__ import annotations

from pathlib import Path
import os
import pytest


@pytest.fixture(autouse=True)
def isolated_dispatcher_home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))


from cli_dispatcher import ux as dispatcher_ux


def _tk_root():
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    return root


def test_tab_mode_mapping() -> None:
    assert dispatcher_ux.tab_for_mode("Queue") == (dispatcher_ux.TAB_TASKS, "Queue")
    assert dispatcher_ux.tab_for_mode("Safe task")[0] == dispatcher_ux.TAB_SETTINGS
    assert dispatcher_ux.tab_for_mode("Single")[0] == dispatcher_ux.TAB_CHATS
    assert dispatcher_ux.tab_for_mode("Relay test")[0] == dispatcher_ux.TAB_SETTINGS
    assert dispatcher_ux.mode_for_tab(dispatcher_ux.TAB_CHATS, "Очередь") == "Single"
    assert dispatcher_ux.normalize_task_kind("Одна задача") == "Safe task"


def test_primary_labels_cover_modes() -> None:
    for mode in ("Queue", "Safe task", "Single", "Relay test"):
        assert mode in dispatcher_ux.PRIMARY_LABEL


def test_chrome_button_order_in_source() -> None:
    src = Path(dispatcher_ux.__file__).read_text(encoding="utf-8")
    show_i = src.index(f'CHROME_BTN_SHOW = "{dispatcher_ux.CHROME_BTN_SHOW}"')
    refresh_i = src.index(f'CHROME_BTN_REFRESH = "{dispatcher_ux.CHROME_BTN_REFRESH}"')
    connect_i = src.index(f'CHROME_BTN_CONNECT = "{dispatcher_ux.CHROME_BTN_CONNECT}"')
    selected_i = src.index(
        f'CHROME_BTN_CONNECT_SELECTED = "{dispatcher_ux.CHROME_BTN_CONNECT_SELECTED}"'
    )
    hide_i = src.index(f'CHROME_BTN_HIDE = "{dispatcher_ux.CHROME_BTN_HIDE}"')
    assert show_i < refresh_i < connect_i < selected_i < hide_i


def test_connect_worker_stays_visible_no_background(tmp_path: Path) -> None:
    from cli_dispatcher import app as app_mod

    src = Path(app_mod.__file__).read_text(encoding="utf-8")
    ready = src[src.index("def _chrome_ready") : src.index("def _chrome_connect_picked")]
    assert "background=False" in ready
    assert "background=True" not in ready
    assert "minimize_bridge_chrome_windows" not in ready
    hide = src[src.index("def _chrome_hide_window") : src.index("def _chrome_ready")]
    assert "minimize_bridge_chrome_windows" in hide
    assert "def _chrome_refresh_chat_list" in src


@pytest.mark.skipif(os.environ.get("DISPATCHER_NATIVE_TESTS") != "1", reason="native Tk opt-in")
def test_gui_busy_blocks_tab_switch(tmp_path: Path, monkeypatch) -> None:
    from cli_dispatcher.app import CliChatApp

    monkeypatch.setattr(
        "cli_dispatcher.session_store.default_data_dir", lambda: tmp_path / "data"
    )
    root = _tk_root()
    try:
        app = CliChatApp(root)
        app._busy = True
        app._ux._last_tab = dispatcher_ux.TAB_TASKS
        dispatcher_ux.select_tab(app._ux, dispatcher_ux.TAB_CHATS)
        app._on_shell_tab_changed()
        assert app._shell_tab_key() == dispatcher_ux.TAB_TASKS
    finally:
        root.destroy()


@pytest.mark.skipif(os.environ.get("DISPATCHER_NATIVE_TESTS") != "1", reason="native Tk opt-in")
def test_default_mode_chat_and_primary_button(tmp_path: Path, monkeypatch) -> None:
    from cli_dispatcher.app import CliChatApp

    monkeypatch.setattr(
        "cli_dispatcher.session_store.default_data_dir", lambda: tmp_path / "data"
    )
    root = _tk_root()
    try:
        app = CliChatApp(root)
        assert app.mode_var.get() == "Single"
        assert app.send_btn.cget("text") == dispatcher_ux.PRIMARY_LABEL["Single"]
        assert app._shell_tab_key() == dispatcher_ux.TAB_CHATS
        assert len(app._ux.notebook.tabs()) == 3
    finally:
        root.destroy()


@pytest.mark.skipif(os.environ.get("DISPATCHER_NATIVE_TESTS") != "1", reason="native Tk opt-in")
def test_set_busy_disables_notebook(tmp_path: Path, monkeypatch) -> None:
    from cli_dispatcher.app import CliChatApp

    monkeypatch.setattr(
        "cli_dispatcher.session_store.default_data_dir", lambda: tmp_path / "data"
    )
    root = _tk_root()
    try:
        app = CliChatApp(root)
        app._set_busy(True)
        tabs = app._ux.notebook.tabs()
        assert tabs
        assert app._ux.notebook.select() == tabs[0]
        assert str(app._ux.notebook.tab(tabs[0], "state")) == "normal"
        assert all(str(app._ux.notebook.tab(t, "state")) == "disabled" for t in tabs[1:])
        app._set_busy(False)
        assert str(app._ux.notebook.tab(tabs[0], "state")) == "normal"
        assert str(app.stop_btn.cget("state")) == "disabled"
    finally:
        root.destroy()




@pytest.mark.skipif(os.environ.get("DISPATCHER_NATIVE_TESTS") != "1", reason="native Tk opt-in")
def test_chrome_setup_copy_uses_button_constants() -> None:
    import tkinter as tk

    from cli_dispatcher.app import CliChatApp

    root = tk.Tk()
    root.withdraw()
    try:
        app = CliChatApp.__new__(CliChatApp)
        app.root = root
        app.chrome_setup_var = tk.StringVar(value="")
        steps = CliChatApp._chrome_setup_steps_text(app)
        assert dispatcher_ux.CHROME_BTN_CONNECT in steps
        assert "не отправляются" in steps
        CliChatApp._set_chrome_setup(app, 2, "тест")
        line = app.chrome_setup_var.get()
        assert "Шаг 2/4" in line
        assert "тест" in line
        assert "Сейчас:" in dispatcher_ux.chrome_flow_progress(2, waiting_user=True)
        assert "Далее:" in dispatcher_ux.chrome_flow_progress(2, waiting_user=True)
    finally:
        root.destroy()
