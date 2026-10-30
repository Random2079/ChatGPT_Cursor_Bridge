"""Offline + native UX for «Мои проекты» home screen."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cli_dispatcher.project_loop_store import ProjectLoopStore


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))


def test_store_rename_delete_reorder_protects_active(tmp_path: Path):
    store = ProjectLoopStore(tmp_path / "project_tasks.json")
    a = store.create(project="/p", goal="one", chrome_session_id="c", test_cmd="git status")
    b = store.create(project="/p", goal="two", chrome_session_id="c", test_cmd="git status")
    c = store.create(project="/p", goal="three", chrome_session_id="c", test_cmd="git status")
    for rec in (a, b, c):
        rec.state = "complete"
        rec.phase = "complete"
        store.update(rec)
    store.rename_task(b.id, "Beta task")
    assert store.get(b.id).title == "Beta task"
    assert store.reorder_tasks([c.id, b.id, a.id])
    assert [t.id for t in store.list()] == [c.id, b.id, a.id]
    store.acquire_lease(b.id, holder="test")
    assert store.delete_task(b.id, confirm=True) is False
    assert store.move_task(b.id, direction=-1) is False
    store.release_lease(b.id)
    assert store.delete_task(b.id, confirm=True) is True
    assert store.get(b.id) is None


def test_tab_title_is_my_projects():
    from cli_dispatcher import ux as dispatcher_ux

    assert dispatcher_ux.TAB_TITLES[dispatcher_ux.TAB_TASKS] == "Мои проекты"


@pytest.mark.skipif(os.environ.get("DISPATCHER_NATIVE_TESTS") != "1", reason="native Tk opt-in")
def test_native_projects_home_persists_and_binds_chat(tmp_path, monkeypatch):
    import tkinter as tk

    import cli_dispatcher.app as mod
    from cli_dispatcher import ux as ux_mod
    from cli_dispatcher.app import CliChatApp

    monkeypatch.setattr(
        "cli_dispatcher.session_store.default_data_dir", lambda: tmp_path / "data"
    )
    monkeypatch.setattr(ux_mod, "list_codex_model_choices", lambda: ["", "offline"])
    monkeypatch.setattr(ux_mod, "list_cursor_model_choices", lambda **kw: ["", "offline"])
    monkeypatch.setattr(mod.messagebox, "showinfo", lambda *a, **k: None)
    for provider in (mod.CodexCliProvider, mod.CursorCliProvider, mod.ChromeGptProvider):
        monkeypatch.setattr(
            provider, "send", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no send"))
        )
    monkeypatch.setattr(mod.ChromeGptProvider, "connect", lambda self, *, pin: pin)
    monkeypatch.setattr(
        mod.ChromeGptProvider, "restore", lambda self, pin: self.connect(pin=pin)
    )
    monkeypatch.setattr(mod.ChromeGptProvider, "list_pinned_targets", lambda self: [])

    root_dir = tmp_path / "DS"
    proj = root_dir / "DemoProj"
    proj.mkdir(parents=True)
    (proj / ".git").mkdir()

    root = tk.Tk()
    root.withdraw()
    try:
        gui = CliChatApp(root)
        root.deiconify()
        root.geometry("960x620")
        root.update()
        gui.mode_var.set("Project task")
        gui._on_mode_change()
        root.update()
        assert gui._shell_tab_key() == "tasks"
        assert gui.projects_home.winfo_ismapped()
        assert not gui.project_chat_box.winfo_ismapped()

        gui.projects_root_var.set(str(root_dir))
        gui._project_ui.refresh_projects()
        root.update()
        assert any("DemoProj" in v for v in gui.projects_box.cget("values"))
        gui.project_var.set(str(proj.resolve()))
        gui._project_ui.catalog.set_selected(str(proj.resolve()))
        gui._project_ui.remember_pin_for_project("home-pin-99")
        gui._chrome_state = "ready"
        gui._chrome_verified_pin = "home-pin-99"
        gui._project_ui.sync_gpt_status()
        assert "подключ" in gui.gpt_link_var.get().lower() or "home-pin" in gui.gpt_link_var.get()

        # Persistence on disk (restart-safe catalog file)
        from cli_dispatcher.project_catalog import ProjectCatalog

        reloaded = ProjectCatalog(gui._project_ui.catalog.path)
        assert Path(reloaded.root) == root_dir
        assert reloaded.binding_for(str(proj.resolve())).chrome_session_id == "home-pin-99"

        # History management
        rec = gui.project_store.create(
            project=str(proj), goal="task A", chrome_session_id="home-pin-99", test_cmd="git status"
        )
        rec.state = "complete"
        rec.phase = "complete"
        gui.project_store.update(rec)
        gui._refresh_project_list()
        root.update()
        assert gui.project_history_bar.winfo_manager()
        gui.chats_list.selection_set(0)
        gui.project_store.rename_task(rec.id, "Readable name")
        gui._refresh_project_list()
        assert "Readable name" in gui.chats_list.get(0)

        # Resize smoke
        gui.root.geometry("1200x800")
        root.update()
        assert gui._body.panes()
        assert hasattr(gui, "logs_btn")
    finally:
        try:
            gui._cancel_chrome_setup()
        except Exception:
            pass
        root.destroy()
