"""Windows Tk chat dispatcher — Codex / Cursor CLI + optional Chrome GPT."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from cli_dispatcher import ux as dispatcher_ux
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.budget import BudgetStore
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider, resolve_chrome_pin
from cli_dispatcher.providers.codex_cli import CodexCliProvider
from cli_dispatcher.providers.cursor_cli import CursorCliProvider
from cli_dispatcher.relay import (
    MAX_RELAYS,
    RELAY_HISTORY_KEY,
    run_relay,
)
from cli_dispatcher.safe_task import (
    MAX_STEPS_DEFAULT,
    MAX_STEPS_HARD_CAP,
    SAFE_TASK_HISTORY_KEY,
    PlanResult,
    apply_approved_plan,
    build_task_report,
    run_plan,
)
from cli_dispatcher.cli_events import CliEvent
from cli_dispatcher.model_info import UNKNOWN
from cli_dispatcher.model_prefs import (
    ModelPrefs,
    display_model_label,
    list_codex_model_choices,
    list_cursor_model_choices,
)
from cli_dispatcher.project_ui import ProjectTaskController
from cli_dispatcher.project_context import prepare_project
from cli_dispatcher.project_loop import ProjectLoopRunner, validate_approved_test_cmd
from cli_dispatcher.project_loop_store import ProjectLoopStore
from cli_dispatcher.queue_runner import QueueRunner, QueueStepResult
from cli_dispatcher.session_store import ChatMessage, SessionStore
from cli_dispatcher.task_queue import QUEUE_HISTORY_KEY, TaskQueueStore
from cli_dispatcher.transcript_log import logs_dir, write_snapshot
from cli_dispatcher.worktree_ops import create_task_worktree


def _default_workspace() -> Path:
    return Path.home() / ".cli_chat_dispatcher" / "workspace"


class CliChatApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("CLI Chat Dispatcher — диспетчер чатов")
        self.root.minsize(960, 620)
        self.root.geometry("960x620")

        self.store = SessionStore()
        self._single_context = dict(self.store._data.get("last_single_operation") or {})
        self.queue_store = TaskQueueStore()
        # Inherit SessionStore data dir (tests may patch store.path, not only HOME).
        self.project_store = ProjectLoopStore(self.store.path.parent / "project_tasks.json")
        self.model_prefs = ModelPrefs()
        self.budget = BudgetStore()
        self.workspace = _default_workspace()
        self.workspace.mkdir(parents=True, exist_ok=True)

        chrome = ChromeGptProvider(
            self.workspace,
            port=self.budget.prefs.chrome_port,
            pin=self.budget.prefs.chrome_pin,
        )
        self.providers = {
            "Codex": CodexCliProvider(
                self.workspace, model=self.model_prefs.effective("Codex")
            ),
            "Cursor": CursorCliProvider(
                self.workspace, model=self.model_prefs.effective("Cursor")
            ),
            "Chrome GPT": chrome,
        }
        self.mode_var = tk.StringVar(value="Single")
        self.provider_name = tk.StringVar(value="Codex")
        self.session_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Не подключено · готов к настройке")
        self.model_var = tk.StringVar(value=f"Model: {UNKNOWN}")
        self.codex_model_var = tk.StringVar(value=self.model_prefs.get("Codex"))
        self.cursor_model_var = tk.StringVar(value=self.model_prefs.get("Cursor"))
        self.chrome_pin_var = tk.StringVar(value=self.budget.prefs.chrome_pin or "")
        self.chrome_setup_var = tk.StringVar(value="")
        self.budget_var = tk.StringVar(value=self.budget.summary_line())
        self.escalate_var = tk.BooleanVar(value=self.budget.prefs.allow_auto_escalation)
        self._busy = False
        self._chrome_verified_pin = None
        self._chrome_state = "unchecked"
        self._chrome_detail = "Подключение не проверено"
        self._chrome_connecting = False
        self._chrome_picking = False
        self._chrome_wait_user = False
        self._chrome_pick_id = None  # last explicit sidebar row; survives layout resize
        self._chrome_flow_step = 1
        self._chrome_op_id = 0
        self._chrome_setup_cancel = None
        # Preserve «Проектная задача» across Chats picker / connect (no auto Queue/Single).
        self._chrome_return_mode: str | None = None
        self._chrome_return_tab: str | None = None
        self._chrome_return_snapshot: dict | None = None
        self._last_chat_provider = self.store._data.get("last_chat_provider", "Codex")
        self.provider_name.set(self._last_chat_provider if self._last_chat_provider in self.providers else "Codex")
        self._single_token = None
        self._single_finished = threading.Event()
        self._single_finished.set()
        self._chrome_total_timeout = 120.0
        self._stop_flag = threading.Event()
        self._ui_q: queue.Queue[tuple] = queue.Queue()
        self._stream_mark: str | None = None
        self._active_provider: list[str] = []
        self._relay_running = False
        self._safe_plan: PlanResult | None = None
        self._queue_runner: QueueRunner | None = None
        self._queue_task_ids: list[str] = []
        self._project_task_ids: list[str] = []
        self._project_runner: ProjectLoopRunner | None = None
        self._project_loop_active = False
        self._project_preparing = False
        self._project_gen = 0
        self._project_started_mono: float | None = None
        self._resume_ready = False
        self._last_user_prompt: str | None = None
        self.project_var = tk.StringVar(value="")
        self.test_cmd_var = tk.StringVar(value="git status --short")
        self.max_steps_var = tk.StringVar(value=str(MAX_STEPS_DEFAULT))
        self.show_archived_var = tk.BooleanVar(value=False)
        self._chat_id_by_list_index: list[str] = []

        self._project_ui = ProjectTaskController(self)
        self._build()
        self._refresh_budget_label()
        notes = self.queue_store.recover_after_restart()
        # recover() already ran inside ProjectLoopStore.__init__; surface needs_user only.
        recovered_project = [
            t
            for t in self.project_store.list()
            if t.state == "needs_user"
            and "recovered" in ((t.reason or "") + (t.error or "")).lower()
        ]
        self._load_history()
        if recovered_project:
            self.status_var.set(
                f"Проектная задача после перезапуска: needs_user · {len(recovered_project)} "
                "(автопродолжение запрещено)"
            )
            if hasattr(self, "project_status_var"):
                self.project_status_var.set(
                    "После перезапуска активный цикл помечен needs_user — без автозапуска."
                )
        elif notes:
            self.status_var.set("Queue recovered · " + "; ".join(notes[:2]))
        self.root.after(80, self._drain_ui)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build(self) -> None:
        dispatcher_ux.build_dispatcher_ui(self)
        self._sync_shell_from_mode(self.mode_var.get(), select_tab=True)

    def _shell_tab_key(self) -> str:
        sel = self._ux.notebook.select()
        for key, tid in self._ux.tab_ids.items():
            if str(tid) == str(sel):
                return key
        return self._ux._last_tab

    def _on_shell_tab_changed(self) -> None:
        if (
            self._busy
            or getattr(self, "_chrome_connecting", False)
            or getattr(self, "_project_loop_active", False)
            or getattr(self, "_project_preparing", False)
        ):
            dispatcher_ux.select_tab(self._ux, self._ux._last_tab)
            return
        prev = getattr(self._ux, "_last_tab", None)
        tab = self._shell_tab_key()
        # Leaving Tasks while in Project task (e.g. to pick a Chrome chat) must not
        # forget the scenario — connect/abort restores it.
        if (
            prev == dispatcher_ux.TAB_TASKS
            and tab != dispatcher_ux.TAB_TASKS
            and self.mode_var.get() == "Project task"
        ):
            self._chrome_remember_return_context()
        self._ux._last_tab = tab
        if hasattr(self, "scenario_hint_var") and tab in dispatcher_ux.SCENARIO_HINT:
            self.scenario_hint_var.set(dispatcher_ux.SCENARIO_HINT[tab])
        self._layout_shell_page(tab)
        if tab == dispatcher_ux.TAB_SETTINGS:
            if self.mode_var.get() not in ("Relay test", "Safe task"):
                return
            if self.mode_var.get() == "Relay test":
                self._on_relay_starter_change()
        self._apply_mode_from_shell()

    def _chrome_remember_return_context(self) -> None:
        """Snapshot Project-task UI so Chrome connect does not force Queue/Single.

        Refresh while still on Project task; keep the last snapshot once the picker
        left Tasks (mode may still say Project, but fields are not the picker source).
        """
        on_project = self.mode_var.get() == "Project task" or self._is_project_mode()
        if not on_project:
            return
        # Already snapped and user is on Chats picker — do not clobber with empty page widgets.
        if (
            getattr(self, "_chrome_return_mode", None) == "Project task"
            and getattr(self, "_shell_tab_key", lambda: "")() == dispatcher_ux.TAB_CHATS
        ):
            return
        scope = ""
        ctl = getattr(self, "_project_ui", None)
        if ctl is not None and getattr(ctl, "scope", None) is not None:
            try:
                scope = str(ctl.scope.get() or "")
            except Exception:  # noqa: BLE001
                scope = ""
        goal = ""
        if hasattr(self, "input"):
            try:
                goal = self.input.get("1.0", "end-1c")
            except Exception:  # noqa: BLE001
                goal = ""
        self._chrome_return_mode = "Project task"
        self._chrome_return_tab = dispatcher_ux.TAB_TASKS
        self._chrome_return_snapshot = {
            "project": self.project_var.get() if hasattr(self, "project_var") else "",
            "goal": goal,
            "test_cmd": self.test_cmd_var.get() if hasattr(self, "test_cmd_var") else "",
            "scope": scope,
            "task_kind": dispatcher_ux.TASK_KIND_DISPLAY[dispatcher_ux.TASK_KIND_PROJECT],
        }

    def _chrome_clear_return_context(self) -> None:
        self._chrome_return_mode = None
        self._chrome_return_tab = None
        self._chrome_return_snapshot = None

    def _chrome_select_project_chat_pin(self, cid: str) -> None:
        ctl = getattr(self, "_project_ui", None)
        if ctl is not None and hasattr(ctl, "refresh_choices"):
            ctl.refresh_choices()
        if ctl is not None and hasattr(ctl, "remember_pin_for_project") and cid:
            ctl.remember_pin_for_project(cid)
        ids = getattr(self, "project_chat_ids", None) or []
        if cid and cid in ids and hasattr(self, "project_chat_box"):
            try:
                self.project_chat_box.current(ids.index(cid))
            except Exception:  # noqa: BLE001
                pass

    def _chrome_restore_return_context(self, *, cid: str | None = None) -> bool:
        """Return to «Проектная задача» after Chrome pick/connect/abort. No Send."""
        if getattr(self, "_chrome_return_mode", None) != "Project task":
            self._chrome_clear_return_context()
            return False
        snap = dict(getattr(self, "_chrome_return_snapshot", None) or {})
        if hasattr(self, "project_var"):
            self.project_var.set(snap.get("project") or self.project_var.get())
        if hasattr(self, "test_cmd_var") and snap.get("test_cmd") is not None:
            self.test_cmd_var.set(snap.get("test_cmd") or self.test_cmd_var.get())
        ctl = getattr(self, "_project_ui", None)
        if ctl is not None and getattr(ctl, "scope", None) is not None and "scope" in snap:
            try:
                ctl.scope.set(snap.get("scope") or ctl.scope.get())
            except Exception:  # noqa: BLE001
                pass
        if hasattr(self, "input") and "goal" in snap:
            try:
                self.input.delete("1.0", tk.END)
                self.input.insert("1.0", snap.get("goal") or "")
            except Exception:  # noqa: BLE001
                pass
        self.provider_name.set("Chrome GPT")
        self.mode_var.set("Project task")
        if hasattr(self, "_ux"):
            self._ux.task_kind_var.set(
                snap.get("task_kind")
                or dispatcher_ux.TASK_KIND_DISPLAY[dispatcher_ux.TASK_KIND_PROJECT]
            )
        self._sync_shell_from_mode("Project task", select_tab=True)
        self._on_mode_change()
        if cid:
            self._chrome_select_project_chat_pin(cid)
        self._chrome_clear_return_context()
        return True

    def _layout_shell_page(self, tab: str) -> None:
        """Reserve actions first; notebook height follows its selected page only.

        Cap notebook growth so the compose panel (primary Connect / Connect Selected)
        stays reachable at the supported 960×620 size even with picker + long errors.
        """
        if not hasattr(self, "_shell_pages"):
            return
        self._selected_page = tab
        page = self._shell_pages[tab]
        settings_only = tab == dispatcher_ux.TAB_SETTINGS and self.mode_var.get() not in (
            "Relay test",
            "Safe task",
        )
        if settings_only:
            self._body.pack_forget()
            self._compose_panel.pack_forget()
            self._ux.notebook.pack_configure(fill=tk.BOTH, expand=True)
        else:
            self._ux.notebook.pack_configure(fill=tk.X, expand=False)
            self._compose_panel.pack(side=tk.BOTTOM, fill=tk.X, padx=0)
            self._body.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)
        self.root.update_idletasks()
        req = int(page.winfo_reqheight() or 0)
        if not settings_only and self._compose_panel.winfo_ismapped():
            root_h = max(int(self.root.winfo_height() or 0), 620)
            compose_h = int(self._compose_panel.winfo_reqheight() or 0)
            # Keep compose (primary Connect) on-screen; leave room for picker rows.
            # header/status ≈80px; body floor ≈80px — do not crush the listbox to 0.
            max_nb = max(220, root_h - compose_h - 80 - 80)
            req = min(req, max_nb)
        self._ux.notebook.configure(height=req)

    def _on_relay_starter_change(self) -> None:
        if self._shell_tab_key() != dispatcher_ux.TAB_SETTINGS:
            return
        starter = self.relay_starter_box.get().strip() or "Codex"
        if starter in self.providers:
            self.provider_name.set(starter)
        self.mode_var.set("Relay test")
        self._on_mode_change()

    def _apply_mode_from_shell(self) -> None:
        if self._busy or getattr(self, "_project_loop_active", False) or getattr(self, "_project_preparing", False):
            return
        tab = self._shell_tab_key()
        if tab == dispatcher_ux.TAB_SETTINGS and self.mode_var.get() not in (
            "Relay test",
            "Safe task",
        ):
            return
        # Chrome picker lives on Chats; do not erase «Проектная задача» into Single/Queue.
        if (
            getattr(self, "_chrome_return_mode", None) == "Project task"
            and (
                getattr(self, "_chrome_picking", False)
                or getattr(self, "_chrome_connecting", False)
                or tab == dispatcher_ux.TAB_CHATS
            )
        ):
            if self.mode_var.get() != "Project task":
                self.mode_var.set("Project task")
            if hasattr(self, "_ux"):
                self._ux.task_kind_var.set(
                    dispatcher_ux.TASK_KIND_DISPLAY[dispatcher_ux.TASK_KIND_PROJECT]
                )
            return
        kind = dispatcher_ux.normalize_task_kind(self._ux.task_kind_var.get())
        mode = dispatcher_ux.mode_for_tab(tab, kind)
        if self.mode_var.get() != mode:
            if mode == "Single":
                self.provider_name.set(self._last_chat_provider if self._last_chat_provider in self.providers else "Codex")
            self.mode_var.set(mode)
        self._on_mode_change()

    def _sync_shell_from_mode(self, mode: str, *, select_tab: bool = False) -> None:
        tab, kind = dispatcher_ux.tab_for_mode(mode)
        self._ux.task_kind_var.set(dispatcher_ux.TASK_KIND_DISPLAY.get(kind, kind))
        if select_tab:
            dispatcher_ux.select_tab(self._ux, tab)
        if tab == dispatcher_ux.TAB_SETTINGS and hasattr(self, "relay_starter_box"):
            starter = self.provider_name.get()
            if starter in ("Codex", "Cursor"):
                self.relay_starter_box.set(starter)
        dispatcher_ux.sync_primary_button(self)
        self.resume_btn.configure(text="Продолжить очередь" if mode == "Queue" else "Продолжить чат")
        if hasattr(self, "safe_agent_row"):
            self.safe_agent_row.pack_forget()
            if mode == "Safe task":
                self.safe_agent_row.pack(fill=tk.X)
            if mode == "Queue":
                self.steps_entry.grid_remove()
                self.queue_step_cap_label.grid()
            elif mode == "Project task":
                self.queue_step_cap_label.grid_remove()
                self.steps_entry.grid_remove()
            else:
                self.queue_step_cap_label.grid_remove()
                self.steps_entry.grid()
                self.steps_entry.configure(state=tk.NORMAL)
        if hasattr(self, "project_chat_row"):
            if mode == "Project task":
                # Main path uses catalog + «Подключить GPT…»; keep technical combobox hidden.
                self.project_chat_row.grid_remove()
                self.project_status_label.grid(row=4, column=0, columnspan=4, sticky=tk.W, pady=(4, 0))
                if hasattr(self, "_task_options_open"):
                    self._task_options_open.set(True)
                    # Force collapsible body visible for test_cmd (project needs meaningful check).
                    parent = self.test_entry.master
                    if parent and not parent.winfo_ismapped():
                        parent.pack(fill=tk.X)
            else:
                self.project_chat_row.grid_remove()
                self.project_status_label.grid_remove()
        if hasattr(self, "_shell_pages"):
            self._layout_shell_page(self._shell_tab_key())

    def _store_key(self) -> str:
        return self._history_key()

    def _on_model_pref(self, provider: str) -> None:
        if provider == "Codex":
            val = self.codex_model_var.get().strip()
        else:
            val = self.cursor_model_var.get().strip()
        if self.model_prefs.get(provider) == val:
            return
        self.model_prefs.set(provider, val)
        prov = self.providers.get(provider)
        if prov is not None and hasattr(prov, "set_model_override"):
            prov.set_model_override(val or None)  # type: ignore[misc]
        self._refresh_model_label()
        shown = display_model_label(provider, self.model_prefs)
        self.status_var.set(
            f"{provider} model → {shown}"
            + (" (CLI -m/--model)" if val else " (config/default)")
        )

    def _refresh_cursor_models(self) -> None:
        if getattr(self, "_models_loading", False):
            return
        self._models_loading = True
        self.status_var.set("Загружаем доступные модели Cursor…")
        def worker() -> None:
            try:
                self._ui_q.put(("model_choices", list_cursor_model_choices(refresh=True)))
            except Exception as exc:
                self._ui_q.put(("model_choices_error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _advanced_model(self, provider: str) -> None:
        from tkinter import simpledialog
        value = simpledialog.askstring(
            "Расширенные настройки модели",
            f"{provider}: точный ID модели. Поддержка вручную введённого ID не проверена.\n"
            "Пустая строка вернёт настройки CLI. Применяется только к новым запросам.",
            initialvalue=self.model_prefs.get(provider), parent=self.root,
        )
        if value is not None:
            variable = self.codex_model_var if provider == "Codex" else self.cursor_model_var
            variable.set(value.strip())
            self._on_model_pref(provider)

    def _refresh_model_label(self, model: str | None = None) -> None:
        name = self.provider_name.get()
        if self._is_queue_mode() or self._is_relay_mode() or self._is_safe_mode():
            cdx = display_model_label("Codex", self.model_prefs)
            cur = display_model_label("Cursor", self.model_prefs)
            self.model_var.set(f"Модели: Codex={cdx} · Cursor={cur}")
            return
        if model:
            shown = model
        else:
            shown = display_model_label(name, self.model_prefs)
            prov = self.providers.get(name)
            if prov is not None and getattr(prov, "last_model", None):
                # Prefer last live report when no override
                if not self.model_prefs.get(name):
                    shown = prov.last_model or shown
            shown = shown or UNKNOWN
        self.model_var.set(f"Модель: {shown}")

    def _set_resume_enabled(self, enabled: bool) -> None:
        self._resume_ready = enabled
        self.resume_btn.configure(state=tk.NORMAL if enabled else tk.DISABLED)

    def _manual_resume(self) -> None:
        """Safe manual resume: keep session_id, do NOT auto-resend last prompt.

        In Queue mode: unpause and start the next waiting task (no auto-retry of failed).
        """
        if self._busy:
            messagebox.showinfo("Busy", "Stop the current turn first.")
            return
        if self._is_queue_mode():
            self.queue_store.set_paused(False)
            self._append_view(
                "system",
                "Queue unpaused · starting next waiting task (if any)",
                tag="system",
                prefix="queue",
            )
            self.store.append_message(
                QUEUE_HISTORY_KEY,
                ChatMessage(
                    role="system",
                    text="queue unpaused · start next waiting",
                    provider="Queue",
                ),
            )
            self.status_var.set("Queue unpaused")
            self._queue_kick_next()
            return
        sid = self.session_var.get().strip()
        if self.provider_name.get() == "Chrome GPT":
            op = self.store._data.get("chrome_operations", {}).get(sid, {})
            if op.get("state") in ("pending", "uncertain"):
                self.status_var.set("SEND_UNCERTAIN: Resume не снимает блокировку. Сначала проверьте результат в браузере.")
                return
        if not sid:
            messagebox.showinfo(
                "Resume",
                "No session ID to resume. Open a saved chat or wait until a session starts.",
            )
            return
        self._set_resume_enabled(False)
        self.status_var.set(
            f"Resume ready · session={sid[:20]}… · Send to continue (no auto-retry)"
        )
        self._append_event(
            CliEvent(
                "session",
                "manual resume armed",
                f"session={sid} · will use on next Send; last prompt not auto-resent",
                provider=self.provider_name.get(),
            )
        )
        self._append_view(
            "system",
            f"Manual Resume armed for session {sid}. Press Send with a new/continued message "
            f"(previous request was NOT auto-retried).",
            tag="system",
            prefix="sys",
        )
        self.store.append_message(
            self._store_key(),
            ChatMessage(
                role="system",
                text=f"manual resume armed · session={sid} · no auto-retry",
                provider=self.provider_name.get(),
            ),
        )

    def _refresh_chats_list(self) -> None:
        if self._is_queue_mode():
            self._refresh_queue_list()
            return
        if self._is_project_mode():
            self._refresh_project_list()
            return
        key = self._store_key()
        active = self.store.get_active_chat_id(key)
        self.chats_list.delete(0, tk.END)
        self._chat_id_by_list_index = []
        self._queue_task_ids = []
        self._project_task_ids = []
        for meta in self.store.list_chats(key=key, include_archived=self.show_archived_var.get()):
            mark = "● " if meta.id == active else "  "
            if (self.store._find_chat(meta.id) or {}).get("archived"):
                mark += "[архив] "
            sid = (meta.session_id or "—")[:10]
            label = f"{mark}{meta.title} · {meta.updated_at[:10]} · #{meta.id[:6]} · {meta.message_count} сообщ."
            self.chats_list.insert(tk.END, label)
            self._chat_id_by_list_index.append(meta.id)

    def _copy_diagnostics(self) -> None:
        import json
        import platform
        operation = self.store._data.get("last_single_operation") or {}
        unresolved = [{"provider": "Chrome GPT", "mode": "Single", "session": cid, **op}
                      for cid, op in self.store._data.get("chrome_operations", {}).items()
                      if op.get("state") in ("pending", "uncertain")]
        if not operation and unresolved:
            operation = max(unresolved, key=lambda op: op.get("started", ""))
        data = {
            "unresolved_chrome_operations": unresolved,
            "operation": operation,
            "ui_selection": {"provider": self.provider_name.get(), "mode": self.mode_var.get(), "session": self.session_var.get()},
            "app": "CLI Chat Dispatcher", "workspace": str(Path(__file__).resolve().parent.parent),
            "python": platform.python_version(), "provider": operation.get("provider", self.provider_name.get()),
            "mode": operation.get("mode", self.mode_var.get()), "status": self.status_var.get(), "busy": self._busy,
            "session": operation.get("session", self.session_var.get()), "setup": self.chrome_setup_var.get(),
            "worker_finished": self._single_finished.is_set(),
            "operations": self.store._data.get("chrome_operations", {}),
            "events": self.events.get("1.0", "end-1c")[-12000:],
        }
        self.root.clipboard_clear()
        self.root.clipboard_append(json.dumps(data, ensure_ascii=False, indent=2))
        self.status_var.set("Диагностика скопирована. Перед пересылкой проверьте содержимое: события могут содержать текст задачи.")

    def _manage_local_chat(self, action: str) -> None:
        if self._is_project_mode():
            self.status_var.set("Здесь проектные задачи; история чатов не изменяется.")
            return
        if self._busy or getattr(self, "_chrome_connecting", False) or self._is_queue_mode():
            self.status_var.set("Управление доступно для локальной истории чатов после завершения запроса.")
            return
        selected = self.chats_list.curselection()
        if not selected:
            self.status_var.set("Выберите запись локальной истории слева.")
            return
        cid = self._chat_id_by_list_index[int(selected[0])]
        if action == "rename":
            from tkinter import simpledialog
            title = simpledialog.askstring("Название локальной истории", "Новое название (в ChatGPT ничего не изменится):", parent=self.root)
            if title:
                self.store.rename_chat(cid, title)
        else:
            self.store.archive_chat(cid, archived=action == "archive")
        self._refresh_chats_list()

    def _chrome_result_checked(self) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False) or not self._single_finished.is_set():
            self.status_var.set("Операция ещё завершается. Разблокировка пока недоступна.")
            return
        cid = self.store.get_session_id("Chrome GPT")
        if cid and messagebox.askyesno("Проверка результата", "Вы проверили в браузере, отправилось ли последнее сообщение?\n"
                "Это разрешит НОВЫЕ сообщения, но не повтор спорного текста. Доставка не будет объявлена подтверждённой.", parent=self.root):
            self.store.chrome_checked(cid)
            self.status_var.set("Проверка отмечена. Ничего не отправлено; повтор спорного текста запрещён.")
            self._sync_chrome_ui()

    def _refresh_queue_list(self) -> None:
        self.chats_list.delete(0, tk.END)
        self._chat_id_by_list_index = []
        self._queue_task_ids = []
        self._project_task_ids = []
        aid = self.queue_store.active_id()
        for task in self.queue_store.list_tasks():
            mark = "● " if task.id == aid else "  "
            state = {"waiting": "Ожидает", "planning": "Составляет план", "awaiting_approve": "Нужно подтверждение",
                     "applying": "Применяет патч", "executing": "Замечания Cursor", "reviewing": "Проверка Codex",
                     "done": "Готово", "failed": "Ошибка", "stopped": "Остановлено"}.get(task.state, task.state)
            label = f"{mark}[{state}] {task.title}"
            self.chats_list.insert(tk.END, label)
            self._queue_task_ids.append(task.id)

    def _is_project_mode(self) -> bool:
        return self.mode_var.get() == "Project task"

    def _open_selected_project_task(self) -> None:
        self._project_ui.open_selected()

    def _refresh_project_list(self) -> None:
        self.chats_list.delete(0, tk.END)
        self._chat_id_by_list_index = []
        self._queue_task_ids = []
        self._project_task_ids = []
        aid = self.project_store.active_id()
        for task in self.project_store.list():
            mark = "● " if task.id == aid else "  "
            state = {
                "complete": "Готово",
                "needs_user": "Нужно решение",
                "stopped": "Остановлено",
                "failed": "Ошибка",
                "error": "Ошибка",
                "running": "Работает",
                "prepare": "Подготовка",
                "coordinator": "Координатор",
                "executor": "Cursor",
                "host_tests": "Проверки",
            }.get(task.state, task.state)
            title = (task.title or task.goal or "").replace("\n", " ")[:48] or "(без цели)"
            label = f"{mark}[{state}] r{task.executor_count}/{task.max_executor} · {title}"
            self.chats_list.insert(tk.END, label)
            self._project_task_ids.append(task.id)

    def _on_left_list_activate(self) -> None:
        if self._is_queue_mode():
            self._open_selected_queue_task()
        elif self._is_project_mode():
            self._open_selected_project_task()
        else:
            self._open_selected_chat()

    def _open_selected_queue_task(self) -> None:
        sel = self.chats_list.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if idx < 0 or idx >= len(self._queue_task_ids):
            return
        task = self.queue_store.get(self._queue_task_ids[idx])
        if not task:
            return
        lines = [
            f"id={task.id}",
            f"state={task.state}",
            f"project={task.project}",
            f"worktree={task.worktree or '—'}",
            f"error={task.error or '—'}",
            "",
            "## Actions",
            *(task.actions[-20:] or ["(none)"]),
        ]
        if task.report:
            lines.extend(["", "## Report", task.report])
        elif task.plan_text:
            lines.extend(["", "## Plan", task.plan_text])
        self._show_text_window("Результат задачи — " + task.title, "\n".join(lines))
        if task.state == "awaiting_approve" and not self._busy:
            self._restore_queue_approve_gate(task_id=task.id)

    def _show_text_window(
        self,
        title: str,
        text: str,
        *,
        confirm: bool = False,
        approval_label: str | None = None,
    ) -> bool:
        """Full scrollable proposal/report; closing never approves an operation."""
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry("850x600")
        win.minsize(600, 400)
        win.transient(self.root)
        result = [False]
        controls = ttk.Frame(win, padding=8)
        controls.pack(side=tk.BOTTOM, fill=tk.X)
        viewer = scrolledtext.ScrolledText(win, wrap=tk.WORD, font=("Consolas", 10), padx=8, pady=8)
        viewer.pack(fill=tk.BOTH, expand=True)
        viewer.insert("1.0", text)
        viewer.configure(state=tk.DISABLED)
        def approve():
            result[0] = True
            win.destroy()
        if confirm:
            label = approval_label or "Подтвердить изменения"
            ttk.Button(controls, text=label, command=approve).pack(side=tk.LEFT)
        ttk.Button(controls, text="Отмена" if confirm else "Закрыть", command=win.destroy).pack(side=tk.RIGHT)
        if confirm:
            win.grab_set()
            win.wait_window()
        return result[0]

    def _confirm_changes(self, text: str) -> bool:
        return self._show_text_window("Проверьте полный патч и команды", text, confirm=True)

    def _open_selected_chat(self) -> None:
        """Show selected local history only — never auto-connect or start Chrome."""
        if (
            self._busy
            or getattr(self, "_chrome_connecting", False)
            or getattr(self, "_chrome_picking", False)
        ):
            messagebox.showinfo("Busy", "Stop the current turn first.")
            return
        if self._is_queue_mode():
            self._open_selected_queue_task()
            return
        sel = self.chats_list.curselection()
        if not sel:
            self.status_var.set("Выберите чат в локальной истории и нажмите «Открыть выбранное».")
            messagebox.showinfo("Chats", "Select a chat in the list.")
            return
        idx = int(sel[0])
        if idx < 0 or idx >= len(self._chat_id_by_list_index):
            self.status_var.set("Выбранная строка не соответствует локальной записи. Список не менялся.")
            return
        chat_id = self._chat_id_by_list_index[idx]
        meta = self.store.open_chat(chat_id)
        if meta is None:
            self.status_var.set(
                "Локальная запись не найдена. История на диске не удалялась; обновите список."
            )
            self._refresh_chats_list()
            return
        # Align mode/provider with opened chat when possible
        if meta.mode in ("Single", "Relay test", "Safe task", "Queue"):
            self.mode_var.set(meta.mode)
        if meta.key in self.providers and meta.mode == "Single":
            self.provider_name.set(meta.key)
        elif meta.provider in self.providers and meta.mode == "Single":
            self.provider_name.set(meta.provider)
        self._sync_shell_from_mode(meta.mode, select_tab=True)
        self._on_mode_change()
        self._append_event(
            CliEvent(
                "session",
                "opened saved chat",
                f"{meta.title} · session={meta.session_id or '—'}",
                provider=meta.provider or meta.key,
            )
        )
        count = meta.message_count
        if count == 0:
            detail = f"Локальная история пуста: {meta.title}"
        else:
            detail = f"Открыта локальная история: {meta.title} · сообщений: {count}"
        if meta.key == "Chrome GPT":
            detail += (
                f" · просмотр offline; для отправки нажмите «{dispatcher_ux.CHROME_BTN_CONNECT}»"
            )
        self.status_var.set(detail)

    def _clear_events(self) -> None:
        self.events.configure(state=tk.NORMAL)
        self.events.delete("1.0", tk.END)
        self.events.configure(state=tk.DISABLED)

    def _append_event(self, ev: CliEvent) -> None:
        if hasattr(self, "agent_activity_var"):
            self.agent_activity_var.set(f"{ev.provider or 'Диспетчер'}: {ev.summary} · {ev.detail[:140]}")
        tag = ev.kind if ev.kind in ("error", "tool", "result", "session", "stage") else "stage"
        self.events.configure(state=tk.NORMAL)
        self.events.insert(tk.END, ev.line() + "\n", tag)
        self.events.configure(state=tk.DISABLED)
        self.events.see(tk.END)

    def _emit_cli_event(self, ev: CliEvent) -> None:
        self._ui_q.put(("cli_event", ev))

    def _browse_project(self) -> None:
        path = filedialog.askdirectory(
            title="Select git project folder",
            mustexist=True,
            initialdir=self.project_var.get().strip() or "C:\\Dev\\DS",
        )
        if path:
            self.project_var.set(path)
            self.status_var.set(f"Project: {path}")

    def _bind_entry_clipboard(self, widget: ttk.Entry) -> None:
        """ttk.Entry also drops Ctrl+V on RU layout — bind by keycode + context menu."""

        def paste(_event: tk.Event | None = None):
            data = self._clipboard_text()
            if not data:
                return "break"
            try:
                if widget.selection_present():
                    widget.delete(tk.SEL_FIRST, tk.SEL_LAST)
            except tk.TclError:
                pass
            widget.insert(tk.INSERT, data.strip().strip('"'))
            return "break"

        def copy(_event: tk.Event | None = None):
            try:
                if widget.selection_present():
                    text = widget.selection_get()
                    self.root.clipboard_clear()
                    self.root.clipboard_append(text)
            except tk.TclError:
                pass
            return "break"

        def on_ctrl(event: tk.Event):
            code = getattr(event, "keycode", None)
            if code == 86:
                return paste(event)
            if code == 67:
                return copy(event)
            if code == 65:
                widget.select_range(0, tk.END)
                widget.icursor(tk.END)
                return "break"
            return None

        widget.bind("<<Paste>>", paste)
        widget.bind("<Control-v>", paste)
        widget.bind("<Control-V>", paste)
        widget.bind("<Shift-Insert>", paste)
        widget.bind("<Control-KeyPress>", on_ctrl)
        menu = tk.Menu(widget, tearoff=0)
        menu.add_command(label="Paste", command=lambda: paste())
        menu.add_command(label="Copy", command=lambda: copy())

        def popup(event: tk.Event) -> None:
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        widget.bind("<Button-3>", popup)

    def _bind_chat_clipboard(self, widget: scrolledtext.ScrolledText) -> None:
        widget.bind("<Control-c>", self._copy_chat_selection)
        widget.bind("<Control-C>", self._copy_chat_selection)
        widget.bind("<Control-KeyPress>", self._on_chat_ctrl_key)
        menu = tk.Menu(widget, tearoff=0)
        menu.add_command(label="Copy selection", command=lambda: self._copy_chat_selection())
        menu.add_command(label="Copy full log", command=self._copy_log)
        menu.add_command(label="Open logs folder", command=self._open_logs_folder)

        def _popup(event: tk.Event) -> None:
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        widget.bind("<Button-3>", _popup)

    def _on_chat_ctrl_key(self, event: tk.Event):
        if getattr(event, "keycode", None) == 67:  # C
            return self._copy_chat_selection(event)
        return None

    def _copy_chat_selection(self, event: tk.Event | None = None):
        try:
            self.chat.configure(state=tk.NORMAL)
            try:
                text = self.chat.get("sel.first", "sel.last")
            except tk.TclError:
                text = ""
            finally:
                self.chat.configure(state=tk.DISABLED)
        except tk.TclError:
            text = ""
        if not text:
            return self._copy_log()
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set("Copied selection")
        return "break"

    def _mode_label(self) -> str:
        if self._is_relay_mode():
            return "Relay test"
        if self._is_safe_mode():
            return "Safe task"
        if self._is_queue_mode():
            return "Queue"
        return f"Single/{self.provider_name.get()}"

    def _history_export_text(self) -> str:
        key = self._history_key()
        path = write_snapshot(
            mode=self._mode_label(),
            status=self.status_var.get(),
            sessions=self.session_var.get(),
            messages=self.store.get_messages(key),
        )
        return path.read_text(encoding="utf-8")

    def _copy_log(self) -> None:
        text = self._history_export_text()
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set(f"Log copied · saved under {logs_dir()}")

    def _open_logs_folder(self) -> None:
        path = logs_dir()
        path.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.run(["xdg-open", str(path)], check=False)

    def _save_transcript(self) -> Path:
        return write_snapshot(
            mode=self._mode_label(),
            status=self.status_var.get(),
            sessions=self.session_var.get(),
            messages=self.store.get_messages(self._history_key()),
        )

    def _bind_input_clipboard(self, widget: scrolledtext.ScrolledText) -> None:
        """Tk on Windows often drops Ctrl+V (esp. RU layout) — bind by keycode too."""
        widget.bind("<<Paste>>", self._paste_into_input)
        widget.bind("<Control-v>", self._paste_into_input)
        widget.bind("<Control-V>", self._paste_into_input)
        widget.bind("<Shift-Insert>", self._paste_into_input)
        widget.bind("<Control-KeyPress>", self._on_input_ctrl_key)
        menu = tk.Menu(widget, tearoff=0)
        menu.add_command(label="Paste", command=lambda: self._paste_into_input())
        menu.add_command(label="Copy", command=lambda: self._copy_from_input())
        menu.add_command(label="Cut", command=lambda: self._cut_from_input())
        menu.add_separator()
        menu.add_command(
            label="Select all",
            command=lambda: (widget.tag_add("sel", "1.0", "end-1c"), widget.mark_set(tk.INSERT, "1.0")),
        )

        def _popup(event: tk.Event) -> None:
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        widget.bind("<Button-3>", _popup)

    def _on_input_ctrl_key(self, event: tk.Event):
        # Physical keycodes survive RU/EN layout switch (V=86, C=67, X=88, A=65).
        code = getattr(event, "keycode", None)
        if code == 86:
            return self._paste_into_input(event)
        if code == 67:
            return self._copy_from_input(event)
        if code == 88:
            return self._cut_from_input(event)
        if code == 65:
            self.input.tag_add("sel", "1.0", "end-1c")
            return "break"
        return None

    def _clipboard_text(self) -> str:
        try:
            return self.root.clipboard_get()
        except tk.TclError:
            return ""

    def _paste_into_input(self, event: tk.Event | None = None):
        data = self._clipboard_text()
        if not data:
            return "break"
        try:
            self.input.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        self.input.insert(tk.INSERT, data)
        return "break"

    def _copy_from_input(self, event: tk.Event | None = None):
        try:
            text = self.input.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        return "break"

    def _cut_from_input(self, event: tk.Event | None = None):
        self._copy_from_input(event)
        try:
            self.input.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        return "break"

    def _is_relay_mode(self) -> bool:
        return self.mode_var.get() == "Relay test"

    def _is_safe_mode(self) -> bool:
        return self.mode_var.get() == "Safe task"

    def _is_queue_mode(self) -> bool:
        return self.mode_var.get() == "Queue"

    def _is_chrome_gpt(self) -> bool:
        return self.provider_name.get() == "Chrome GPT"

    def _refresh_budget_label(self) -> None:
        counts = self.budget.prefs.request_counts
        self.budget_var.set("Попытки отправки в чатах: " + " · ".join(f"{p}: {n}" for p, n in counts.items()))

    def _on_escalate_toggle(self) -> None:
        self.budget.set_auto_escalation(bool(self.escalate_var.get()))
        self._refresh_budget_label()
        self.status_var.set(
            "Auto-escalate "
            + ("ENABLED (not used by Queue yet)" if self.escalate_var.get() else "OFF")
        )

    def _show_chrome_row(self, show: bool) -> None:
        """Chrome controls live on the Agents tab; keep no-op for compatibility."""
        _ = show

    def _sync_chrome_ui(self) -> None:
        """One source of connection truth; saved IDs are not proof of connection."""
        if not hasattr(self, "chrome_connection_var"):
            return
        cid = self.store.get_session_id("Chrome GPT") or ""
        meta = self.store._find_chat(self.store.get_active_chat_id("Chrome GPT")) or {}
        # Project-task Chrome pick keeps mode «Project task»; still show Chrome connect UI
        # while the Chats picker/connect is active — not after returning to Tasks.
        chrome_flow = bool(
            getattr(self, "_chrome_picking", False)
            or getattr(self, "_chrome_connecting", False)
            or (
                getattr(self, "_chrome_return_mode", None) == "Project task"
                and self._shell_tab_key() == dispatcher_ux.TAB_CHATS
            )
        )
        is_chrome = self.provider_name.get() == "Chrome GPT" and (
            self.mode_var.get() == "Single" or chrome_flow
        )
        connecting = bool(getattr(self, "_chrome_connecting", False))
        wait_user = bool(getattr(self, "_chrome_wait_user", False))
        picking = bool(getattr(self, "_chrome_picking", False))
        # Network/work pulse only while a real worker runs; user-wait is separate.
        checking = connecting and not wait_user
        verified = bool(cid and self._chrome_verified_pin == cid and self._chrome_state == "ready")
        needs_check = self._chrome_needs_ready_check()
        op = self.store._data.get("chrome_operations", {}).get(cid, {})
        blocked = op.get("state") in ("pending", "uncertain")
        title = meta.get("title") or "Без названия"
        # This label names the selected browser conversation, not a local row ID.
        chrome_label = f"Chrome GPT · {title} · /c/{cid}" if cid else "Chrome GPT · чат не выбран"
        self.chrome_selected_var.set(chrome_label)
        if self.mode_var.get() == "Single":
            key = self.provider_name.get()
            active = self.store._find_chat(self.store.get_active_chat_id(key)) or {}
            self.selected_chat_var.set(chrome_label if is_chrome else f"{key} · {active.get('title') or 'Новый чат'}")
        detail = self._chrome_detail
        if blocked:
            detail = "SEND_UNCERTAIN: результат прежней отправки не определён. Отправка заблокирована; проверьте браузер."
        elif self._chrome_state == "error":
            detail = self._chrome_detail
        elif wait_user or picking:
            detail = self._chrome_detail or (
                "Выберите разговор в списке и нажмите «Подключить выбранный чат»."
                if picking else detail
            )
        elif checking:
            detail = self._chrome_detail or "Подключение выполняется…"
        elif not verified:
            detail = "Сохранённый чат выбран; подключение не проверено" if cid else "Браузер и чат не подключены"
        # Keep the primary route readable; full detail remains in technical diagnostics/log.
        shown_detail = detail if len(detail) <= 240 else detail[:237] + "…"
        self.chrome_connection_var.set(shown_detail)
        step = int(getattr(self, "_chrome_flow_step", 1) or 1)
        if verified and not needs_check and not blocked:
            step = 4
        elif picking or wait_user:
            step = max(step, 2)
        self._chrome_flow_step = step
        progress = dispatcher_ux.chrome_flow_progress(
            step, waiting_user=wait_user or picking, busy=checking
        )
        if hasattr(self, "chrome_progress_var"):
            self.chrome_progress_var.set(progress)
        if not self._busy and self.mode_var.get() == "Single":
            self.current_task_var.set("Сейчас: " + self.selected_chat_var.get())
            self.agent_activity_var.set(
                "Chrome GPT: " + detail if is_chrome else
                "Агент не выполняет запрос; сессия продолжится при отправке сообщения."
            )
        primary_busy = checking or self._busy
        seed_wait = wait_user and not picking
        no_pick = picking and not self._ux.chrome_chat_list.curselection()
        if picking and not checking:
            primary_text = dispatcher_ux.CHROME_BTN_CONNECT_SELECTED
        elif checking:
            primary_text = "Проверяем…"
        elif seed_wait:
            primary_text = "Ждём действие в браузере"
        elif verified and needs_check:
            primary_text = "Проверить готовность"
        elif verified:
            primary_text = "Отправить"
        else:
            primary_text = dispatcher_ux.CHROME_BTN_CONNECT
        primary_disabled = primary_busy or blocked or no_pick or seed_wait
        self.chrome_connect_btn.configure(
            text=primary_text if primary_text != "Отправить" else dispatcher_ux.CHROME_BTN_CONNECT,
            state=tk.DISABLED if primary_disabled else tk.NORMAL,
        )
        if not hasattr(self, "send_btn"):
            return  # During UI construction.
        if hasattr(self, "_composer_actions"):
            # No message input is needed before explicit connection. Reserve the
            # action row instead of letting duplicate hints/input hide the picker.
            connecting_view = is_chrome and (not verified or picking or checking)
            if connecting_view:
                self.composer_hint_label.pack_forget()
                self.input_label.pack_forget()
                self.input.pack_forget()
            else:
                self.composer_hint_label.pack(anchor=tk.W, pady=(0, dispatcher_ux.PAD_S), before=self._composer_actions)
                self.input_label.pack(anchor=tk.W, before=self._composer_actions)
                self.input.pack(fill=tk.X, pady=(4, dispatcher_ux.PAD_S), before=self._composer_actions)
        if is_chrome:
            if self._shell_tab_key() == dispatcher_ux.TAB_CHATS:
                if not self.chrome_chat_status.winfo_manager():
                    self.chrome_chat_status.pack(anchor=tk.W, pady=(dispatcher_ux.PAD_S, 0))
                if hasattr(self, "chrome_progress_label") and not self.chrome_progress_label.winfo_manager():
                    self.chrome_progress_label.pack(anchor=tk.W, pady=(2, 0), after=self.chrome_chat_status)
            if seed_wait:
                self.change_chrome_btn.pack_forget()
            else:
                self.change_chrome_btn.pack(side=tk.LEFT, padx=8)
            self.new_chat_btn.pack_forget()
            self.send_btn.configure(
                text="Отправка заблокирована" if blocked else primary_text,
                state=tk.DISABLED if primary_disabled else tk.NORMAL,
            )
            if hasattr(self, "_ux") and hasattr(self._ux, "empty_state_var"):
                self._ux.empty_state_var.set(progress + " · " + detail)
            self.hint.configure(text="Ответ появится справа; слева только локальная история выбранного провайдера.")
            self.change_chrome_btn.configure(
                state=tk.DISABLED if (primary_busy or seed_wait) else tk.NORMAL
            )
        else:
            self.chrome_chat_status.pack_forget()
            if hasattr(self, "chrome_progress_label"):
                self.chrome_progress_label.pack_forget()
            self.change_chrome_btn.pack_forget()
            if self.mode_var.get() == "Single":
                self.new_chat_btn.pack(side=tk.LEFT)
        if self.mode_var.get() == "Single":
            self.resume_btn.pack_forget()  # Send already continues the saved session.
        elif self.mode_var.get() == "Queue" and self.queue_store.is_paused():
            if not self.resume_btn.winfo_manager():
                self.resume_btn.pack(side=tk.LEFT, padx=8)
        else:
            self.resume_btn.pack_forget()
        # Freeze provider/history during worker, seed wait, or chat picking to avoid mixed results.
        lock_lists = self._busy or checking or seed_wait or picking
        self.provider_box.configure(state=tk.DISABLED if lock_lists else "readonly")
        self.chats_list.configure(state=tk.DISABLED if lock_lists else tk.NORMAL)
        self.open_selected_btn.configure(state=tk.DISABLED if lock_lists else tk.NORMAL)
        if hasattr(self, "stop_btn") and not self._busy:
            if checking or seed_wait or picking:
                self.stop_btn.configure(state=tk.NORMAL)
                if not self.stop_btn.winfo_manager():
                    self.stop_btn.pack(side=tk.LEFT, padx=8, after=self.send_btn)
            else:
                self.stop_btn.configure(state=tk.DISABLED)
                self.stop_btn.pack_forget()
        if not getattr(self, "_chrome_layout_pending", False):
            self._chrome_layout_pending = True
            self.root.after_idle(self._refresh_chrome_layout)

    def _chrome_needs_ready_check(self) -> bool:
        info = self.providers["Chrome GPT"].connection_info
        return bool(info.get("streaming") or info.get("draft"))

    def _refresh_chrome_layout(self) -> None:
        self._chrome_layout_pending = False
        self._layout_shell_page(self._shell_tab_key())

    def _chrome_main_action(self) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False):
            return
        if getattr(self, "_chrome_picking", False):
            self._chrome_connect_selected()
            return
        # Draft/streaming on an already verified pin → re-check same conversation.
        # Saved local history alone is NOT fresh selection / verified readiness:
        # normal disconnected Connect always discovers sidebar → explicit pick.
        cid = (self.store.get_session_id("Chrome GPT") or "").strip()
        if (
            cid
            and self._chrome_state == "ready"
            and self._chrome_verified_pin == cid
            and self._chrome_needs_ready_check()
        ):
            self._chrome_connect_picked(cid, restore=True)
            return
        self._chrome_choose_chat()

    def _chrome_choose_chat(self) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False):
            return
        self._chrome_remember_return_context()
        self.provider_name.set("Chrome GPT")
        dispatcher_ux.select_tab(self._ux, dispatcher_ux.TAB_CHATS)
        self._ux._last_tab = dispatcher_ux.TAB_CHATS
        self._layout_shell_page(dispatcher_ux.TAB_CHATS)
        self._chrome_picking = True
        self._chrome_wait_user = False
        self._chrome_flow_step = 1
        self._chrome_detail = "Chrome: список разговоров загружается…"
        # Keep scenario identity while the Chats picker is open.
        if getattr(self, "_chrome_return_mode", None) == "Project task":
            self.mode_var.set("Project task")
            self._ux.task_kind_var.set(
                dispatcher_ux.TASK_KIND_DISPLAY[dispatcher_ux.TASK_KIND_PROJECT]
            )
        # Pack Chrome status/progress before picker (Project mode used to hide them).
        self._sync_chrome_ui()
        after = self.chrome_chat_status
        if hasattr(self, "chrome_progress_label") and self.chrome_progress_label.winfo_manager():
            after = self.chrome_progress_label
        elif hasattr(self, "chrome_progress_label") and self.chrome_chat_status.winfo_manager():
            self.chrome_progress_label.pack(
                anchor=tk.W, pady=(2, 0), after=self.chrome_chat_status
            )
            after = self.chrome_progress_label
        if after.winfo_manager():
            self.chrome_picker.pack(fill=tk.X, pady=4, after=after)
        else:
            self.chrome_picker.pack(fill=tk.X, pady=4)
        self.chrome_seed_row.pack_forget()
        self._chrome_refresh_chat_list()

    def _chrome_setup_steps_text(self) -> str:
        return dispatcher_ux.chrome_setup_steps_text()

    def _begin_chrome_op(self, *, step: int, detail: str, wait_user: bool = False) -> int:
        """Start one connect/list op; returns generation id for late-result guards."""
        self._chrome_op_id = int(getattr(self, "_chrome_op_id", 0) or 0) + 1
        self._chrome_connecting = True
        self._chrome_wait_user = wait_user
        self._chrome_flow_step = step
        self._chrome_state = "checking" if not wait_user else self._chrome_state
        self._chrome_detail = detail
        self._set_chrome_setup(step, detail)
        return self._chrome_op_id

    def _chrome_op_is_current(self, op_id: int | None) -> bool:
        return op_id is not None and int(op_id) == int(getattr(self, "_chrome_op_id", 0) or 0)

    def _abort_chrome_ops(self, detail: str = "Подключение отменено. Можно начать снова.") -> None:
        cancel = getattr(self, "_chrome_setup_cancel", None)
        if cancel is not None:
            cancel.set()
        self._chrome_setup_cancel = None
        self._chrome_op_id = int(getattr(self, "_chrome_op_id", 0) or 0) + 1
        self._chrome_connecting = False
        self._chrome_wait_user = False
        self._chrome_picking = False
        self._chrome_state = "unchecked"
        self._chrome_verified_pin = None
        self._chrome_flow_step = 1
        self._chrome_detail = detail
        if hasattr(self, "chrome_seed_row"):
            self.chrome_seed_row.pack_forget()
        if hasattr(self, "chrome_picker"):
            self.chrome_picker.pack_forget()
        self._set_chrome_setup(1, detail)
        restored = self._chrome_restore_return_context(cid=None)
        if restored:
            self.status_var.set(
                "Подключение отменено. Сценарий «Проектная задача» и поля сохранены."
            )
        self._sync_chrome_ui()

    def _set_chrome_setup(self, step: int, detail: str) -> None:
        """Keep step number visible on Chats and mirrored in technical settings."""
        try:
            step_n = max(1, min(int(step or 1), 4))
        except (TypeError, ValueError):
            step_n = 1
        self._chrome_flow_step = step_n
        line = f"Шаг {step_n}/4 — {detail}"
        self.chrome_setup_var.set(line)
        if hasattr(self, "chrome_progress_var"):
            wait_user = bool(getattr(self, "_chrome_wait_user", False) or getattr(self, "_chrome_picking", False))
            busy = bool(getattr(self, "_chrome_connecting", False) and not wait_user)
            self.chrome_progress_var.set(
                dispatcher_ux.chrome_flow_progress(step_n, waiting_user=wait_user, busy=busy)
            )

    def _populate_chrome_chat_list(self, chats: list[dict]) -> None:
        from cli_dispatcher.providers.chrome_gpt import format_chrome_chat_label

        lb = self._ux.chrome_chat_list
        lb.delete(0, tk.END)
        self._ux.chrome_chat_ids = []
        n = 0
        for c in chats:
            cid = str(c.get("conversation_id") or "").strip()
            if not cid:
                continue
            n += 1
            lb.insert(tk.END, format_chrome_chat_label(c, index=n))
            self._ux.chrome_chat_ids.append(cid)

    def _chrome_refresh_chat_list(self) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False):
            messagebox.showinfo("Занято", "Сначала нажмите «Стоп».")
            return
        prov = self.providers.get("Chrome GPT")
        if not isinstance(prov, ChromeGptProvider):
            return
        port = int(self.budget.prefs.chrome_port or prov.port or 9222)
        op_id = self._begin_chrome_op(
            step=1, detail="Список разговоров загружается (боковая панель ChatGPT)…"
        )
        self._chrome_picking = True
        self._sync_chrome_ui()
        self.status_var.set(f"{dispatcher_ux.CHROME_BTN_REFRESH}…")

        def worker() -> None:
            try:
                from bridge.cdp.launch import probe_cdp, start_bridge_chrome

                if not probe_cdp(port).get("cdp_ok"):
                    start_bridge_chrome(port=port, background=False)
                    if not probe_cdp(port).get("cdp_ok"):
                        raise RuntimeError(
                            "Chrome недоступен. Проверьте запуск браузера и вход в ChatGPT."
                        )
                self._ui_q.put(
                    (
                        "chrome_status",
                        {
                            "op": op_id,
                            "detail": "Chrome подключён. Читаем названия из боковой панели (без открытия чатов)…",
                            "step": 1,
                        },
                    )
                )
                chats = prov.list_pinned_targets()
                meta = getattr(prov, "_last_discover_meta", {}) or {}
                self._ui_q.put(
                    (
                        "chrome_chat_list",
                        {
                            "chats": chats,
                            "op": op_id,
                            "source": meta.get("source") or "sidebar",
                            "empty_reason": meta.get("empty_reason"),
                            "chrome_connected": True,
                        },
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(("chrome_connect_fail", {"error": str(exc), "op": op_id, "stage": 1}))

        threading.Thread(target=worker, daemon=True).start()

    def _on_chrome_list_select(self) -> None:
        """User highlighted a sidebar row — still needs explicit connect (no auto-open)."""
        if not getattr(self, "_chrome_picking", False):
            self._sync_chrome_ui()
            return
        sel = self._ux.chrome_chat_list.curselection()
        if not sel:
            self._chrome_detail = (
                "Требуется действие: выберите разговор в списке и нажмите "
                f"«{dispatcher_ux.CHROME_BTN_CONNECT_SELECTED}»."
            )
            self._chrome_wait_user = True
            self._sync_chrome_ui()
            return
        idx = int(sel[0])
        pin = self._ux.chrome_chat_ids[idx] if 0 <= idx < len(self._ux.chrome_chat_ids) else ""
        label = ""
        try:
            label = self._ux.chrome_chat_list.get(idx)
        except tk.TclError:
            label = pin
        self._chrome_flow_step = 2
        self._chrome_wait_user = True
        self._chrome_detail = (
            f"Чат выбран: {label}. Требуется действие пользователя — "
            f"«{dispatcher_ux.CHROME_BTN_CONNECT_SELECTED}» (откроется только этот разговор)."
        )
        self._set_chrome_setup(2, self._chrome_detail)
        self._sync_chrome_ui()

    def _chrome_connect_selected(self) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False):
            self.status_var.set("Дождитесь завершения текущей операции перед подключением.")
            return
        pin = ""
        sel = self._ux.chrome_chat_list.curselection()
        if sel:
            idx = int(sel[0])
            if 0 <= idx < len(self._ux.chrome_chat_ids):
                pin = self._ux.chrome_chat_ids[idx]
        if pin:
            self.chrome_pin_var.set(pin)
            self._chrome_connect_picked(pin)
            return
        self._chrome_detail = "Выберите чат в списке и нажмите «Подключить выбранный чат»."
        self._chrome_flow_step = 2
        self._chrome_wait_user = True
        self._sync_chrome_ui()
        self.status_var.set("Выберите чат в списке браузера и нажмите «Подключить выбранный чат».")

    def _open_connected_chrome_chat(self) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False):
            return
        cid = self.store.get_session_id("Chrome GPT")
        if not cid:
            self._chrome_choose_chat()
            return
        self._chrome_remember_return_context()
        self.provider_name.set("Chrome GPT")
        if getattr(self, "_chrome_return_mode", None) != "Project task":
            self.mode_var.set("Single")
            self._sync_shell_from_mode("Single", select_tab=True)
            self._on_mode_change()
        self._chrome_connect_picked(cid, restore=True)

    def _normalize_chrome_pin(self, raw: str) -> str:
        pin = (raw or "").strip()
        if "/c/" in pin:
            pin = pin.split("/c/", 1)[1].split("?", 1)[0].split("/", 1)[0].strip()
        return pin

    def _chrome_show_window(self) -> None:
        """Bring Bridge Chrome (.chrome-bridge) on-screen — technical action, no send."""
        port = int(self.budget.prefs.chrome_port or 9222)
        show_name = dispatcher_ux.CHROME_BTN_SHOW
        self._set_chrome_setup(1, f"{show_name}…")
        self.status_var.set(f"{show_name}…")
        op_id = int(getattr(self, "_chrome_op_id", 0) or 0)

        def worker() -> None:
            try:
                from bridge.cdp.launch import (
                    probe_cdp,
                    show_bridge_chrome_windows,
                    start_bridge_chrome,
                )

                if not probe_cdp(port).get("cdp_ok"):
                    self._ui_q.put(("status", f"Запуск Bridge Chrome :{port}…"))
                    launch = start_bridge_chrome(
                        port=port,
                        log=lambda m: self._ui_q.put(("status", m)),
                        background=False,
                    )
                    if launch.get("error") and not probe_cdp(port).get("cdp_ok"):
                        self._ui_q.put(
                            (
                                "chrome_connect_fail",
                                {
                                    "error": (
                                        f"{show_name}: не удалось запустить браузер — {launch['error']}. "
                                        "Личный Chrome не используется."
                                    ),
                                    "stage": 1,
                                    "op": op_id,
                                },
                            )
                        )
                        return
                out = show_bridge_chrome_windows(
                    port, log=lambda m: self._ui_q.put(("status", m))
                )
                if out.get("error") and not out.get("changed"):
                    self._ui_q.put(
                        (
                            "chrome_connect_fail",
                            {
                                "error": f"{show_name} не удался: {out['error']}. Нажмите «{show_name}» снова.",
                                "stage": 1,
                                "op": op_id,
                            },
                        )
                    )
                    return
                self._ui_q.put(
                    (
                        "chrome_setup",
                        (
                            2,
                            f"Браузер открыт. Дальше на вкладке «Чат»: «{dispatcher_ux.CHROME_BTN_CONNECT}» "
                            f"→ выберите вкладку → «{dispatcher_ux.CHROME_BTN_CONNECT_SELECTED}».",
                        ),
                    )
                )
                self._ui_q.put(
                    (
                        "status",
                        f"Браузер открыт. Нажмите «{dispatcher_ux.CHROME_BTN_CONNECT}» в диспетчере.",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(
                    ("chrome_connect_fail", {"error": str(exc), "stage": 1, "op": op_id})
                )

        threading.Thread(target=worker, daemon=True).start()

    def _chrome_hide_window(self) -> None:
        """Minimize Bridge Chrome after setup — explicit only; no send."""
        port = int(self.budget.prefs.chrome_port or 9222)
        hide_name = dispatcher_ux.CHROME_BTN_HIDE
        pin = (self.chrome_pin_var.get() or "").strip()
        if not pin or self._chrome_state != "ready" or self._chrome_verified_pin != pin:
            messagebox.showinfo(
                hide_name,
                "Сначала завершите подключение:\n"
                f"1) «{dispatcher_ux.CHROME_BTN_CONNECT}»\n"
                f"2) выберите вкладку → «{dispatcher_ux.CHROME_BTN_CONNECT_SELECTED}»\n"
                f"3) дождитесь «Подключено ✅»\n"
                f"4) затем «{hide_name}»",
            )
            self._set_chrome_setup(
                2,
                f"«{hide_name}» недоступно до успешного «{dispatcher_ux.CHROME_BTN_CONNECT}».",
            )
            return
        self._set_chrome_setup(4, f"{hide_name}…")
        self.status_var.set(f"{hide_name}…")
        op_id = int(getattr(self, "_chrome_op_id", 0) or 0)

        def worker() -> None:
            try:
                from bridge.cdp.launch import minimize_bridge_chrome_windows, probe_cdp

                if not probe_cdp(port).get("cdp_ok"):
                    self._ui_q.put(
                        (
                            "chrome_connect_fail",
                            {
                                "error": (
                                    f"«{hide_name}»: Bridge Chrome не запущен. "
                                    f"Нажмите «{dispatcher_ux.CHROME_BTN_SHOW}», если окно нужно снова."
                                ),
                                "stage": 1,
                                "op": op_id,
                            },
                        )
                    )
                    return
                out = minimize_bridge_chrome_windows(
                    port, log=lambda m: self._ui_q.put(("status", m))
                )
                if out.get("error") and not out.get("changed") and not out.get("minimized"):
                    self._ui_q.put(
                        (
                            "chrome_connect_fail",
                            {
                                "error": f"«{hide_name}» не удался: {out['error']}",
                                "stage": 4,
                                "op": op_id,
                            },
                        )
                    )
                    return
                self._ui_q.put(
                    (
                        "chrome_setup",
                        (
                            4,
                            f"«{hide_name}» выполнен · Bridge Chrome в панели задач · "
                            "подключение сохранено · «Отправить» работает",
                        ),
                    )
                )
                self._ui_q.put(
                    (
                        "status",
                        f"«{hide_name}» · Bridge Chrome свёрнут · личный Chrome не трогали",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(
                    ("chrome_connect_fail", {"error": str(exc), "stage": 4, "op": op_id})
                )

        threading.Thread(target=worker, daemon=True).start()

    def _chrome_ready(self) -> None:
        """Compatibility entry point; never auto-pick chats by title."""
        self._chrome_first_run()

    def _chrome_first_run(self) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False):
            self.status_var.set("Подождите, текущая операция ещё выполняется.")
            return
        # First-run is a ChatGPT operation even when started from Codex/settings.
        # Establish the visible Chrome panel before placing the seed beneath it.
        self._chrome_remember_return_context()
        self.provider_name.set("Chrome GPT")
        if getattr(self, "_chrome_return_mode", None) != "Project task":
            self.mode_var.set("Single")
            self._sync_shell_from_mode("Single", select_tab=True)
            self._on_mode_change()
        else:
            self.mode_var.set("Project task")
            self._ux.task_kind_var.set(
                dispatcher_ux.TASK_KIND_DISPLAY[dispatcher_ux.TASK_KIND_PROJECT]
            )
        dispatcher_ux.select_tab(self._ux, dispatcher_ux.TAB_CHATS)
        self._ux._last_tab = dispatcher_ux.TAB_CHATS
        self._layout_shell_page(dispatcher_ux.TAB_CHATS)
        self._chrome_picking = False
        self.chrome_picker.pack_forget()
        self._chrome_verified_pin = None
        self._chrome_setup_cancel = threading.Event()
        cancel = self._chrome_setup_cancel
        op_id = self._begin_chrome_op(
            step=1,
            detail="Открываю отдельную вкладку. Личные чаты не выбираются; сообщения не отправляются.",
        )
        after = self.chrome_progress_label if hasattr(self, "chrome_progress_label") else self.chrome_chat_status
        self.chrome_seed_row.pack(fill=tk.X, pady=4, after=after)
        self._sync_chrome_ui()
        port = int(self.budget.prefs.chrome_port or 9222)
        self.status_var.set("Подключаем ChatGPT…")

        def worker():
            try:
                from bridge.cdp.launch import probe_cdp, start_bridge_chrome, show_bridge_chrome_windows
                from cli_dispatcher.chrome_setup import ChromeSetup
                if not probe_cdp(port).get("cdp_ok"):
                    start_bridge_chrome(port=port, background=False)
                    if not probe_cdp(port).get("cdp_ok"):
                        raise RuntimeError(
                            "Не удалось открыть Chrome. Проверьте, установлен ли браузер, и попробуйте снова."
                        )
                if cancel.is_set():
                    return
                setup = ChromeSetup(port=port)
                seed = setup.prepare()
                show_bridge_chrome_windows(port)
                self._ui_q.put(("chrome_first_step", (cancel, seed, op_id)))
                deadline = time.monotonic() + 600
                while not cancel.wait(2):
                    if time.monotonic() >= deadline:
                        raise RuntimeError(
                            "Ожидание приостановлено. Выберите «Создать новый чат Chrome…», "
                            "чтобы продолжить подготовку. Уже отправленный текст повторять не нужно."
                        )
                    cid = setup.check()
                    if cid:
                        if cancel.is_set():
                            return
                        prov = self.providers["Chrome GPT"]
                        prov.connect(pin=cid)
                        if cancel.is_set():
                            return
                        self._ui_q.put(("chrome_first_done", (cancel, cid, op_id)))
                        return
            except Exception as exc:
                if not cancel.is_set():
                    self._ui_q.put(("chrome_first_error", (cancel, str(exc), op_id)))

        threading.Thread(target=worker, daemon=True).start()

    def _cancel_chrome_setup(self) -> None:
        cancel = getattr(self, "_chrome_setup_cancel", None)
        if cancel is None and not getattr(self, "_chrome_connecting", False):
            return
        self._abort_chrome_ops(
            "Подготовка приостановлена. «Сменить чат ChatGPT…» или «Создать новый чат Chrome…» "
            "продолжит без повторной отправки текста."
        )
        self.status_var.set("Подключение приостановлено.")

    def _chrome_connect_picked(self, pin: str, *, restore: bool = False) -> None:
        if self._busy or getattr(self, "_chrome_connecting", False):
            return
        prov = self.providers.get("Chrome GPT")
        if not isinstance(prov, ChromeGptProvider):
            return
        pin = self._normalize_chrome_pin(pin)
        self._chrome_remember_return_context()
        # Local selection changes only when connection succeeds; failure keeps history intact.
        self._chrome_picking = False
        self._chrome_wait_user = False
        self._chrome_verified_pin = None
        detail = (
            "Восстанавливаем сохранённый разговор и проверяем conversation ID…"
            if restore
            else "Открываем только выбранный разговор и проверяем conversation ID…"
        )
        op_id = self._begin_chrome_op(step=3, detail=detail)
        self.status_var.set("Chrome GPT: открываем выбранный чат…")
        self._sync_chrome_ui()

        def worker() -> None:
            try:
                from bridge.cdp.launch import probe_cdp, start_bridge_chrome

                # Sidebar discovery never opens chats; open happens only after explicit pick.
                if not probe_cdp(prov.port).get("cdp_ok"):
                    start_bridge_chrome(port=prov.port, background=False)
                cid = prov.restore(pin)
                self._ui_q.put(
                    (
                        "chrome_connected",
                        {"id": cid, "reason": "restore" if restore else "pick", "op": op_id},
                    )
                )
            except Exception as exc:
                self._ui_q.put(
                    ("chrome_connect_fail", {"error": str(exc), "op": op_id, "stage": 3})
                )

        threading.Thread(target=worker, daemon=True).start()

    def _chrome_connection_ready(self, cid: str) -> None:
        try:
            self._apply_chrome_connection(cid)
        except Exception as exc:
            self._chrome_connecting = False
            self._chrome_wait_user = False
            self._chrome_picking = False
            self._chrome_verified_pin = None
            self._chrome_state = "error"
            self._chrome_flow_step = 3
            self._chrome_detail = (
                f"Этап «проверка подключения» не удался при сохранении: {type(exc).__name__}: {exc}. "
                "Дальше: снова нажмите «Подключиться»."
            )
            self._set_chrome_setup(3, self._chrome_detail)
            self.status_var.set(self._chrome_detail)
        finally:
            self._sync_chrome_ui()

    def _apply_chrome_connection(self, cid: str) -> None:
        self._chrome_connecting = False
        self._chrome_picking = False
        self._chrome_wait_user = False
        self._chrome_state = "ready"
        self._chrome_verified_pin = cid
        self._chrome_flow_step = 4
        self.store.open_chrome_conversation(cid)
        self.budget.set_pin(cid)
        self.chrome_pin_var.set(cid)
        info = self.providers["Chrome GPT"].connection_info
        meta = self.store._find_chat(self.store.get_active_chat_id("Chrome GPT")) or {}
        if info.get("title") and meta.get("title") in ("Chrome GPT", "Chrome GPT chat"):
            self.store.rename_chat(meta["id"], info["title"])
        flags = " · в браузере есть черновик" if info.get("draft") else " · ChatGPT генерирует ответ" if info.get("streaming") else ""
        self._chrome_detail = "Проверено " + time.strftime("%H:%M:%S") + flags + ". Можно отправлять."
        self.chrome_picker.pack_forget()
        self.chrome_seed_row.pack_forget()
        self.provider_name.set("Chrome GPT")
        restored = self._chrome_restore_return_context(cid=cid)
        if restored:
            ctl = getattr(self, "_project_ui", None)
            if ctl is not None and hasattr(ctl, "remember_pin_for_project"):
                ctl.remember_pin_for_project(cid)
            self._set_chrome_setup(
                4,
                "Разговор проверен. Вернулись к проекту — GPT-чат сохранён для этого проекта. "
                "Сообщения при подключении не отправлялись.",
            )
            ready_line = (
                f"Подключено ✅ · /c/{cid[:18]}… · сценарий «Проектная задача» сохранён. "
                f"{self._chrome_detail} Сообщений при подключении не было."
            )
            self.status_var.set(
                "Выбранный Chrome-чат проверен. Вернулись к «Проектной задаче». "
                "Сообщения при подключении не отправлялись."
            )
        else:
            self.mode_var.set("Single")
            self._sync_shell_from_mode("Single", select_tab=True)
            self._on_mode_change()
            self._set_chrome_setup(
                4,
                "Разговор открыт во вкладке «Чаты». Введите сообщение и нажмите «Отправить».",
            )
            ready_line = (
                f"Подключено ✅ · /c/{cid[:18]}… · {self._chrome_detail} "
                f"Сообщений при подключении не было. Дальше: «Отправить»."
            )
            self.status_var.set(
                "Выбранный Chrome-чат проверен. Сообщения при подключении не отправлялись."
            )
        self._append_view("system", ready_line, tag="system", prefix="sys")
        self.store.append_message(
            "Chrome GPT",
            ChatMessage(role="system", text=ready_line, provider="Chrome GPT"),
        )
        self._sync_chrome_ui()

    def _history_key(self) -> str:
        if self._is_project_mode():
            return "project_loop"
        if self._is_relay_mode():
            return RELAY_HISTORY_KEY
        if self._is_safe_mode():
            return SAFE_TASK_HISTORY_KEY
        if self._is_queue_mode():
            return QUEUE_HISTORY_KEY
        return self.provider_name.get()

    def _provider(self):
        return self.providers[self.provider_name.get()]

    def _ensure_queue_runner(self) -> QueueRunner:
        if self._queue_runner is None:
            self._queue_runner = QueueRunner(
                self.queue_store,
                codex=self.providers["Codex"],
                cursor=self.providers["Cursor"],
                on_event=self._emit_cli_event,
                on_status=lambda m: self._ui_q.put(("status", m)),
                on_delta=lambda c: self._ui_q.put(("delta", c)),
                should_stop=self._stop_flag.is_set,
            )
        return self._queue_runner

    def _set_approve_enabled(self, enabled: bool) -> None:
        st = tk.NORMAL if enabled else tk.DISABLED
        self.approve_btn.configure(state=st)
        self.deny_btn.configure(state=st)
        if hasattr(self, "_approval_frame"):
            if enabled:
                self._approval_frame.pack(side=tk.LEFT, padx=(12, 0))
                self.approval_hint.pack(anchor=tk.W, pady=(4, 0))
            else:
                self._approval_frame.pack_forget()
                self.approval_hint.pack_forget()
        if hasattr(self, "approval_hint"):
            self.approval_hint.configure(text=(
                "Требуется ваше решение: проверьте план и патч, затем «Подтвердить изменения» "
                "или «Отклонить». Изменения выполняются только в отдельной рабочей копии."
                if enabled else ""))

    def _sync_events_panel(self) -> None:
        if not hasattr(self, "ev_frame") or not hasattr(self, "_right_pane"):
            return
        if self.mode_var.get() == "Single":
            try:
                self._right_pane.forget(self.ev_frame)
            except tk.TclError:
                pass
        else:
            panes = [str(p) for p in self._right_pane.panes()]
            if str(self.ev_frame) not in panes:
                self._right_pane.add(self.ev_frame, weight=1)

    def _refresh_cli_tool_status(self) -> None:
        if not hasattr(self, "cli_status_var"):
            return
        name = self.provider_name.get()
        if name == "Chrome GPT":
            self.cli_status_var.set("")
            return
        from cli_dispatcher.providers.codex_cli import find_codex_exe
        from cli_dispatcher.providers.cursor_cli import find_agent_cmd
        found = find_codex_exe() if name == "Codex" else find_agent_cmd()
        self.cli_status_var.set(
            f"{name} найден · сессия начнётся при отправке" if found
            else f"{name} CLI не найден · проверьте установку в настройках"
        )

    def _on_mode_change(self) -> None:
        if self._project_ui.active() and not self._is_project_mode():
            self.mode_var.set("Project task")
        if self._is_project_mode():
            self._project_ui.enter()
            return
        self._project_ui.leave()
        if not self._busy:
            self._sync_shell_from_mode(self.mode_var.get(), select_tab=False)
        dispatcher_ux.sync_primary_button(self)
        self._sync_events_panel()
        if self._is_safe_mode():
            if self.provider_name.get() == "Chrome GPT":
                self.provider_name.set("Codex")
            self.provider_label.configure(text="Агент:")
            self.left_list_label.configure(text="Локальная история")
            self.queue_roles_label.grid_remove()
            self.safe_row.pack(fill=tk.X)
            self.hint.configure(
                text=(
                    f"Одна задача: план (read-only) → «{dispatcher_ux.BTN_APPROVE}» "
                    f"≤{MAX_STEPS_HARD_CAP} команд в worktree · без --force/yolo · {dispatcher_ux.BTN_STOP}"
                )
            )
            sid = self.store.get_session_id(SAFE_TASK_HISTORY_KEY)
            self.session_var.set(sid or "")
            self._reload_chat_view()
            self._refresh_chats_list()
            self._set_approve_enabled(
                self._safe_plan is not None and self._safe_plan.can_approve
            )
            return
        if self._is_queue_mode():
            self.provider_label.configure(text="Роли:")
            self.provider_name.set("Codex")
            self.left_list_label.configure(text="Очередь задач")
            self.queue_roles_label.grid()
            self.safe_row.pack(fill=tk.X)
            paused = " · ПАУЗА" if self.queue_store.is_paused() else ""
            self.hint.configure(
                text=(
                    f"Можно добавлять следующие задачи во время работы. После ошибки — пауза{paused}. "
                    "«Продолжить очередь» запускает следующую ожидающую задачу, без повтора неудавшейся."
                )
            )
            self.session_var.set(self.queue_store.active_id() or "—")
            self._reload_chat_view()
            self._refresh_queue_list()
            self._restore_queue_approve_gate()
            self._set_resume_enabled(self.queue_store.is_paused())
            return
        self.safe_row.pack_forget()
        self.queue_roles_label.grid_remove()
        self._set_approve_enabled(False)
        self.left_list_label.configure(text="Локальная история")
        if self._is_relay_mode():
            self.provider_label.configure(text="Старт:")
            if self.provider_name.get() == "Chrome GPT":
                self.provider_name.set("Codex")
            self.hint.configure(
                text=(
                    f"Relay test: до {MAX_RELAYS} пересылок Codex ↔ Cursor · "
                    f"{dispatcher_ux.BTN_STOP} прерывает"
                )
            )
            self._refresh_relay_session_label()
            self._reload_chat_view()
            self._refresh_chats_list()
            return
        self.provider_label.configure(text="Провайдер:")
        if self._is_chrome_gpt():
            self.hint.configure(
                text=(
                    f"{dispatcher_ux.chrome_setup_steps_text()} · "
                    "личные чаты не выбираются автоматически"
                )
            )
        else:
            self.hint.configure(
                text="Ctrl+Enter · события из реального JSONL · «Открыть чат» восстанавливает session_id"
            )
        self._on_provider_change()

    def _refresh_relay_session_label(self) -> None:
        s = self.store.get_relay_sessions()
        c = (s.get("Codex") or "—")[:13]
        u = (s.get("Cursor") or "—")[:13]
        self.session_var.set(f"Codex={c} · Cursor={u}")

    def _on_provider_change(self) -> None:
        if self._project_ui.active():
            return
        if getattr(self, "_chrome_connecting", False) or getattr(self, "_chrome_picking", False):
            # Keep selection stable while connect/list/pick is active.
            if self.provider_name.get() != "Chrome GPT":
                self.provider_name.set("Chrome GPT")
            dispatcher_ux.sync_agent_display_from_key(self)
            self.status_var.set("Смена провайдера недоступна, пока идёт подключение ChatGPT.")
            return
        if self._is_relay_mode():
            self._refresh_relay_session_label()
            self._reload_chat_view()
            return
        if self._is_safe_mode():
            self._reload_chat_view()
            return
        name = self.provider_name.get()
        if self.mode_var.get() == "Single":
            self._last_chat_provider = name
            self.store._data["last_chat_provider"] = name
            self.store.save()
        if name == "Chrome GPT":
            pin = self.store.get_session_id(name) or ""
            self.chrome_pin_var.set(pin)
            sid = pin
            self.session_var.set(sid)
            self.budget.set_preferred("Chrome GPT")
            self._refresh_budget_label()
            if pin and self._chrome_state == "ready" and self._chrome_verified_pin == pin:
                # Re-rendering the selected provider must retain a verified connection.
                self._chrome_flow_step = 4
            elif pin:
                self._chrome_flow_step = 3
                self._set_chrome_setup(
                    3,
                    "Сохранённый разговор выбран. Нажмите «Подключиться», чтобы проверить именно его.",
                )
                self._chrome_detail = "Сохранённый чат выбран; подключение не проверено"
            else:
                self._chrome_flow_step = 1
                self.chrome_setup_var.set(self._chrome_setup_steps_text())
                self._chrome_detail = "Браузер и чат не подключены"
            self.hint.configure(
                text=(
                    f"{dispatcher_ux.chrome_setup_steps_text()} · "
                    "журнал Bridge не используется"
                )
            )
        else:
            sid = self.store.get_session_id(name)
            self.session_var.set(sid or "")
            if not self._is_relay_mode() and not self._is_safe_mode() and not self._is_queue_mode():
                self.hint.configure(
                    text="Ctrl+Enter · события из реального JSONL · «Открыть чат» восстанавливает session_id"
                )
        self._refresh_model_label()
        self._reload_chat_view()
        self._refresh_chats_list()
        dispatcher_ux.sync_agent_display_from_key(self)
        self._refresh_cli_tool_status()
        self._sync_chrome_ui()

    def _load_history(self) -> None:
        saved_tab = self.store._data.get("last_shell_tab")
        saved_mode = self.store._data.get("last_mode")
        if saved_mode in ("Queue", "Single", "Safe task", "Relay test", "Project task"):
            self.mode_var.set(saved_mode)
        if saved_tab in getattr(self._ux, "tab_ids", {}):
            dispatcher_ux.select_tab(self._ux, saved_tab)
            self._ux._last_tab = saved_tab
        self._sync_shell_from_mode(self.mode_var.get(), select_tab=False)
        self._on_mode_change()
        self._refresh_model_label()

    def _reload_chat_view(self) -> None:
        if self._is_project_mode():
            self._project_ui.render()
            return
        key = self._history_key()
        messages = self.store.get_messages(key)  # Establish active identity before saving drafts.
        if hasattr(self, "input"):
            context = (key, self.store.get_active_chat_id(key))
            previous = getattr(self, "_composer_context", None)
            if not hasattr(self, "_composer_drafts"):
                self._composer_drafts = {}
            if previous != context:
                if previous is not None:
                    self._composer_drafts[previous] = self.input.get("1.0", "end-1c")
                self.input.delete("1.0", tk.END)
                self.input.insert("1.0", self._composer_drafts.get(context, ""))
                self._composer_context = context
        self.chat.configure(state=tk.NORMAL)
        self.chat.delete("1.0", tk.END)
        for m in messages:
            if m.role == "user":
                tag, prefix = "user", "You"
            elif m.role == "system":
                is_error = m.text.lower().startswith(("error:", "uncertain:", "disconnect:", "stalled:"))
                tag, prefix = ("error", "!") if is_error else ("system", "sys")
            elif m.role == "error":
                tag, prefix = "error", "!"
            else:
                tag = (
                    "relay"
                    if key in (RELAY_HISTORY_KEY, SAFE_TASK_HISTORY_KEY, QUEUE_HISTORY_KEY)
                    else "assistant"
                )
                prefix = m.provider or "assistant"
            self.chat.insert(tk.END, f"{prefix}: {m.text}\n\n", tag)
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def _append_view(self, role: str, text: str, *, tag: str | None = None, prefix: str | None = None) -> None:
        if self._is_relay_mode() or self._is_safe_mode() or self._is_queue_mode():
            name = prefix or role
        else:
            name = self.provider_name.get()
        use_prefix = prefix or {
            "user": "You",
            "assistant": name,
            "system": "sys",
            "error": "!",
        }.get(role, role)
        use_tag = tag or (role if role in ("user", "assistant", "system", "error", "relay") else "assistant")
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END, f"{use_prefix}: {text}\n\n", use_tag)
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def _new_chat(self) -> None:
        if self._is_project_mode():
            self._project_ui.new_task()
            return
        if self._busy or getattr(self, "_chrome_connecting", False):
            messagebox.showinfo("Busy", "Stop the current turn first.")
            return
        if self._is_relay_mode():
            if not messagebox.askyesno(
                "New chat",
                "Start a new Relay chat? Previous Relay chats stay in the list.",
            ):
                return
            self.store.clear_relay()
            self._refresh_relay_session_label()
            self._reload_chat_view()
            self._refresh_chats_list()
            self._clear_events()
            self.status_var.set("Relay: new chat (old kept)")
            return
        if self._is_safe_mode():
            if not messagebox.askyesno(
                "New chat",
                "Start a new Safe task chat? Previous Safe chats stay in the list.",
            ):
                return
            self.store.clear_session(SAFE_TASK_HISTORY_KEY)
            self._safe_plan = None
            self._set_approve_enabled(False)
            self.session_var.set("")
            self._reload_chat_view()
            self._refresh_chats_list()
            self._clear_events()
            self.status_var.set("Safe task: new (old kept)")
            return
        if self._is_queue_mode():
            if not messagebox.askyesno(
                "Queue",
                "Clear finished tasks and unpause? Waiting/active tasks stay. "
                "Transcript history is kept.",
            ):
                return
            n = self.queue_store.clear_finished()
            self.queue_store.set_paused(False)
            self._set_approve_enabled(False)
            self._refresh_queue_list()
            self.status_var.set(f"Queue: cleared {n} finished · unpaused")
            return
        name = self.provider_name.get()
        if name == "Chrome GPT":
            self._chrome_choose_chat()
            return
        if not messagebox.askyesno(
            "New chat",
            f"Start a new {name} chat? Previous chats stay in the list (resume via Open).",
        ):
            return
        self.store.clear_session(name)
        self.session_var.set("")
        self._reload_chat_view()
        self._refresh_chats_list()
        self._clear_events()
        self.status_var.set(f"{name}: new chat (old kept)")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_btn.configure(state=tk.NORMAL if self._is_queue_mode() or not busy else tk.DISABLED)
        self.stop_btn.configure(state=tk.NORMAL if busy else tk.DISABLED)
        if busy:
            self.stop_btn.pack(side=tk.LEFT, padx=8, after=self.send_btn)
        else:
            self.stop_btn.pack_forget()
        state = tk.DISABLED if busy else "readonly"
        self.provider_box.configure(state=state)
        if hasattr(self, "_task_kind_box"):
            self._task_kind_box.configure(state=state)
        if hasattr(self, "_ux"):
            dispatcher_ux.set_notebook_busy(self._ux, busy)
        if busy:
            self._set_approve_enabled(False)
        elif self._is_safe_mode() and self._safe_plan is not None:
            self._set_approve_enabled(self._safe_plan.can_approve)
        elif self._is_queue_mode():
            self._restore_queue_approve_gate()
        self._sync_chrome_ui()
        self._project_ui.controls(busy)

    def _send(self) -> None:
        if self._is_project_mode():
            self._project_ui.prepare()
            return
        if getattr(self, "_chrome_connecting", False):
            if getattr(self, "_chrome_wait_user", False):
                self.status_var.set(
                    "Сейчас ждём ваше действие в браузере. Скопируйте текст и отправьте его вручную один раз, "
                    "либо нажмите «Стоп» / «Приостановить подключение»."
                )
            else:
                self.status_var.set("Дождитесь завершения подключения Chrome.")
            return
        if self._busy and not self._is_queue_mode():
            return
        if self._is_chrome_gpt() and (
            self._chrome_needs_ready_check()
            or not (
                self._chrome_state == "ready"
                and self._chrome_verified_pin == self.session_var.get()
            )
        ):
            self._chrome_main_action()
            return
        prompt = self.input.get("1.0", tk.END).strip()
        if not prompt:
            return
        if hasattr(self, "current_task_var") and not self._is_queue_mode():
            self.current_task_var.set("Сейчас: " + prompt.replace("\n", " ")[:160])
        if self._is_relay_mode():
            self._send_relay(prompt)
        elif self._is_safe_mode():
            self._send_safe_plan(prompt)
        elif self._is_queue_mode():
            self._queue_add_task(prompt)
        else:
            self._send_single(prompt)

    def _parse_max_steps(self) -> int:
        try:
            n = int((self.max_steps_var.get() or str(MAX_STEPS_DEFAULT)).strip())
        except ValueError:
            n = MAX_STEPS_DEFAULT
        return max(1, min(n, MAX_STEPS_HARD_CAP))

    def _restore_queue_approve_gate(self, task_id: str | None = None) -> None:
        runner = self._ensure_queue_runner()
        aid = task_id or self.queue_store.active_id()
        if not aid:
            self._set_approve_enabled(False)
            return
        task = self.queue_store.get(aid)
        if not task or task.state != "awaiting_approve":
            self._set_approve_enabled(False)
            return
        plan = runner.get_pending_plan()
        wt = (task.worktree or "").replace("\\", "/").rstrip("/").lower()
        plan_wt = ""
        if plan is not None:
            plan_wt = str(plan.worktree.path).replace("\\", "/").rstrip("/").lower()
        if plan is None or (wt and plan_wt != wt):
            plan = runner.rebuild_plan_from_task(task)
        if plan and plan.can_approve:
            self._set_approve_enabled(True)
            self.status_var.set(f"Queue awaiting Approve · {task.title}")
        else:
            self._set_approve_enabled(False)

    def _queue_add_task(self, prompt: str) -> None:
        raw_project = self.project_var.get().strip()
        if not raw_project:
            messagebox.showerror("Проект не выбран", "Выберите git-проект кнопкой «Обзор…».")
            return
        project = Path(raw_project)
        if not project.is_dir():
            messagebox.showerror("Queue", f"Project path not found:\n{project}")
            return
        self.input.delete("1.0", tk.END)
        test_cmd = self.test_cmd_var.get().strip() or "git status --short"
        try:
            task = self.queue_store.add_task(
                prompt, str(project), test_cmd=test_cmd
            )
        except ValueError as exc:
            messagebox.showerror("Queue", str(exc))
            return
        msg = f"queued · {task.title} · id={task.id[:8]}…"
        self.store.append_message(
            QUEUE_HISTORY_KEY,
            ChatMessage(role="user", text=prompt, provider="Queue"),
        )
        self.store.append_message(
            QUEUE_HISTORY_KEY,
            ChatMessage(role="system", text=msg, provider="Queue"),
        )
        self._append_view("user", prompt, prefix="You")
        self._append_view("system", msg, tag="system", prefix="queue")
        self._refresh_queue_list()
        self._append_event(CliEvent("stage", "task queued", task.title, provider="Queue"))
        # New work unpauses only for this kick if nothing active — still respect pause
        # after failure unless user hit Resume. Adding while paused just waits.
        if not self._busy and not self.queue_store.has_active() and not self.queue_store.is_paused():
            self._queue_kick_next()
        else:
            self.status_var.set(
                f"Queued (waiting) · active={self.queue_store.active_id() or 'none'} · "
                f"paused={self.queue_store.is_paused()}"
            )

    def _queue_kick_next(self) -> None:
        if self._project_ui.active():
            return
        if self._busy:
            return
        if self.queue_store.is_paused() or self.queue_store.has_active():
            self._refresh_queue_list()
            return
        if not self.queue_store.next_waiting():
            self.status_var.set("Queue idle · nothing waiting")
            self._refresh_queue_list()
            return
        if hasattr(self, "current_task_var"):
            self.current_task_var.set("Сейчас: " + self.queue_store.next_waiting().title)
        self._stop_flag.clear()
        self._set_busy(True)
        self.status_var.set("Очередь: Codex составляет план…")
        runner = self._ensure_queue_runner()

        def worker() -> None:
            result = runner.start_next_waiting()
            self._ui_q.put(("queue_step_done", result))

        threading.Thread(target=worker, daemon=True).start()

    def _approve_clicked(self) -> None:
        if self._is_queue_mode():
            self._approve_queue_task()
        else:
            self._approve_safe_task()

    def _deny_clicked(self) -> None:
        if self._is_queue_mode():
            self._deny_queue_task()
        else:
            self._deny_safe_task()

    def _approve_queue_task(self) -> None:
        if self._busy:
            return
        runner = self._ensure_queue_runner()
        aid = self.queue_store.active_id()
        if not aid:
            messagebox.showinfo("Queue", "No active task awaiting Approve.")
            return
        task = self.queue_store.get(aid)
        if not task or task.state != "awaiting_approve":
            messagebox.showinfo("Queue", "Active task is not awaiting Approve.")
            return
        plan = runner.get_pending_plan() or runner.rebuild_plan_from_task(task)
        if plan is None:
            messagebox.showerror("Queue", "Cannot rebuild plan for Approve (missing worktree/plan).")
            return
        if plan.patch_error:
            messagebox.showerror("Queue", f"Patch blocked:\n{plan.patch_error}")
            return
        if not plan.can_approve:
            messagebox.showinfo("Queue", "Nothing to apply.")
            return
        lines: list[str] = [f"Task: {task.title}", ""]
        if plan.has_valid_patch:
            lines.append("PATCH (worktree only):")
            lines.extend(f"  • {f}" for f in plan.patch_files)
            lines.append(plan.patch_text or "")
            lines.append("")
        if plan.commands:
            lines.append("COMMANDS:")
            lines.extend(f"  • {c}" for c in plan.commands[:MAX_STEPS_HARD_CAP])
        lines.append(f"\nWorktree: {plan.worktree.path}")
        lines.append(f"Тесты: {task.test_cmd} · максимум команд: 5")
        if not self._confirm_changes("\n".join(lines)):
            return
        self._stop_flag.clear()
        self._set_busy(True)
        self.status_var.set("Queue: applying → Cursor → Codex review…")
        self._append_view(
            "system",
            f"Approved · {task.title}",
            tag="system",
            prefix="queue",
        )
        self.store.append_message(
            QUEUE_HISTORY_KEY,
            ChatMessage(role="system", text=f"Approved · {task.title}", provider="Queue"),
        )

        def worker() -> None:
            result = runner.approve_and_continue(task, plan)
            self._ui_q.put(("queue_step_done", result))

        threading.Thread(target=worker, daemon=True).start()

    def _deny_queue_task(self) -> None:
        if self._busy:
            return
        runner = self._ensure_queue_runner()
        aid = self.queue_store.active_id()
        task = self.queue_store.get(aid) if aid else None
        if not task or task.state != "awaiting_approve":
            self._set_approve_enabled(False)
            return
        result = runner.deny(task)
        self.queue_store.set_paused(True)
        self._finish_queue_step(result)

    def _finish_queue_step(self, result: QueueStepResult | None) -> None:
        if self._stream_mark is not None:
            self.chat.configure(state=tk.NORMAL)
            self.chat.insert(tk.END, "\n\n", "assistant")
            self.chat.configure(state=tk.DISABLED)
            self._stream_mark = None
        if result is None:
            self._set_busy(False)
            self._refresh_queue_list()
            return
        task = result.task
        self.session_var.set(task.codex_session_id or task.id[:12])
        if result.need_approve:
            summary = (
                f"Plan ready · awaiting Approve · {task.title}\n"
                f"worktree={task.worktree}\n"
                f"patch_files={len(task.patch_files)} · cmds={len(task.commands)}"
            )
            if task.patch_error:
                summary += f"\nPATCH ERROR: {task.patch_error}"
            self._append_view("system", summary, tag="system", prefix="queue")
            if task.plan_text:
                self._append_view(
                    "assistant",
                    task.plan_text[:8000],
                    tag="relay",
                    prefix="Codex",
                )
                self.store.append_message(
                    QUEUE_HISTORY_KEY,
                    ChatMessage(role="assistant", text=task.plan_text, provider="Codex"),
                )
            self.store.append_message(
                QUEUE_HISTORY_KEY,
                ChatMessage(role="system", text=summary, provider="Queue"),
            )
            self.status_var.set(f"Awaiting Approve · {task.title}")
            self._set_busy(False)
            self._set_approve_enabled(bool(result.ok))
            self._refresh_queue_list()
            return

        if task.report:
            self._append_view("system", task.report, tag="system", prefix="report")
            self.store.append_message(
                QUEUE_HISTORY_KEY,
                ChatMessage(role="system", text=task.report, provider="report"),
            )
            try:
                (logs_dir() / "latest_queue_report.txt").write_text(
                    task.report, encoding="utf-8"
                )
            except OSError:
                pass
        if result.error:
            self._append_view("error", result.error, tag="error", prefix="!")
            self.store.append_message(
                QUEUE_HISTORY_KEY,
                ChatMessage(role="system", text=f"error: {result.error}", provider="Queue"),
            )
            self.status_var.set(f"Queue stopped · {result.error}")
            self._set_resume_enabled(True)
        elif result.ok and task.state == "done":
            self.status_var.set(f"Queue task done · {task.title}")
        else:
            self.status_var.set(f"Queue · {task.state} · {task.title}")

        self._set_approve_enabled(False)
        self._set_busy(False)
        self._refresh_queue_list()
        try:
            self._save_transcript()
        except OSError:
            pass
        if result.advance_next and not self.queue_store.is_paused():
            self.root.after(200, self._queue_kick_next)

    def _send_safe_plan(self, prompt: str) -> None:
        raw_project = self.project_var.get().strip()
        if not raw_project:
            messagebox.showerror("Проект не выбран", "Выберите git-проект кнопкой «Обзор…».")
            return
        project = Path(raw_project)
        if not project.exists():
            messagebox.showerror("Safe task", f"Project path not found:\n{project}")
            return
        agent = self.provider_name.get()
        self.input.delete("1.0", tk.END)
        self._safe_plan = None
        self._set_approve_enabled(False)
        self.store.append_message(
            SAFE_TASK_HISTORY_KEY,
            ChatMessage(role="user", text=prompt, provider=agent),
        )
        self._append_view("user", prompt)
        self._append_view(
            "system",
            f"Safe plan · agent={agent} · project={project}",
            tag="system",
            prefix="sys",
        )
        self.store.append_message(
            SAFE_TASK_HISTORY_KEY,
            ChatMessage(
                role="system",
                text=f"Safe plan · agent={agent} · project={project}",
                provider="",
            ),
        )
        self._stop_flag.clear()
        self._relay_running = False
        self._set_busy(True)
        self.status_var.set("Safe task: creating worktree…")

        def worker() -> None:
            try:
                wt = create_task_worktree(project, name=project.name)
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(("safe_plan_done", ("error", str(exc))))
                return
            self._ui_q.put(
                (
                    "status",
                    f"Safe task: planning in {wt.path.name}…",
                )
            )
            self._ui_q.put(
                (
                    "safe_sys",
                    f"worktree={wt.path}\nbranch={wt.branch}",
                )
            )
            provider = self.providers[agent]

            def on_delta(chunk: str) -> None:
                self._ui_q.put(("delta", chunk))

            def on_status(msg: str) -> None:
                self._ui_q.put(("status", msg))

            self._ui_q.put(("safe_stream_begin", agent))
            plan = run_plan(
                provider,
                worktree=wt,
                task=prompt,
                session_id=None,
                on_delta=on_delta,
                on_status=on_status,
                on_event=self._emit_cli_event,
                should_stop=self._stop_flag.is_set,
            )
            self._ui_q.put(("safe_plan_done", ("ok", plan)))

        threading.Thread(target=worker, daemon=True).start()

    def _approve_safe_task(self) -> None:
        if self._busy or self._safe_plan is None:
            return
        plan = self._safe_plan
        if plan.patch_error:
            messagebox.showerror(
                "Safe task",
                f"Patch blocked — cannot Approve:\n{plan.patch_error}",
            )
            return
        if not plan.can_approve:
            messagebox.showinfo(
                "Safe task",
                "Nothing to apply (need valid ```diff``` and/or ```commands```).",
            )
            return

        lines: list[str] = []
        if plan.has_valid_patch:
            lines.append("PATCH (worktree only):")
            for f in plan.patch_files:
                lines.append(f"  • {f}")
            preview = plan.patch_text or ""
            lines.append("")
            lines.append(preview)
            lines.append("")
        if plan.commands:
            lines.append("COMMANDS:")
            lines.extend(f"  • {c}" for c in plan.commands[:MAX_STEPS_HARD_CAP])
        lines.append("")
        lines.append(f"Worktree: {plan.worktree.path}")
        lines.append(f"Main repo untouched: {plan.worktree.repo}")
        lines.append(f"Тесты: {self.test_cmd_var.get()} · максимум команд: {self._parse_max_steps()}")
        if not self._confirm_changes("\n".join(lines)):
            return

        max_steps = self._parse_max_steps()
        test_cmd = self.test_cmd_var.get().strip()
        self._stop_flag.clear()
        self._set_busy(True)
        self.status_var.set("Safe task: applying…")
        self._append_view(
            "system",
            f"Approved · patch_files={len(plan.patch_files)} · max_steps={max_steps}",
            tag="system",
            prefix="sys",
        )

        def worker() -> None:
            apply = apply_approved_plan(
                plan,
                max_steps=max_steps,
                test_cmd=test_cmd,
                should_stop=self._stop_flag.is_set,
                on_status=lambda m: self._ui_q.put(("status", m)),
            )
            report = build_task_report(
                plan=plan,
                approved=True,
                apply=apply,
                test_cmd=test_cmd,
                should_stop=self._stop_flag.is_set,
            )
            self._ui_q.put(("safe_apply_done", report))

        threading.Thread(target=worker, daemon=True).start()

    def _deny_safe_task(self) -> None:
        if self._busy:
            return
        plan = self._safe_plan
        self._safe_plan = None
        self._set_approve_enabled(False)
        if plan is None:
            return
        report = build_task_report(
            plan=plan,
            approved=False,
            apply=None,
            test_cmd=self.test_cmd_var.get().strip(),
        )
        self.store.append_message(
            SAFE_TASK_HISTORY_KEY,
            ChatMessage(role="system", text="Denied — no commands run", provider=""),
        )
        self._append_view("system", "Denied — no commands run", tag="system", prefix="sys")
        self._append_view("system", report.text, tag="system", prefix="report")
        self.store.append_message(
            SAFE_TASK_HISTORY_KEY,
            ChatMessage(role="system", text=report.text, provider="report"),
        )
        try:
            path = write_snapshot(
                mode="Safe task",
                status="denied",
                sessions=self.session_var.get(),
                messages=self.store.get_messages(SAFE_TASK_HISTORY_KEY),
            )
            (logs_dir() / "latest_safe_task_report.txt").write_text(
                report.text, encoding="utf-8"
            )
            self.status_var.set(f"Denied · report {path.name}")
        except OSError:
            self.status_var.set("Denied")

    def _send_single(self, prompt: str) -> None:
        name = self.provider_name.get()
        sid = self.session_var.get().strip() or None
        if name == "Chrome GPT":
            pin = self.store.get_session_id(name) or ""
            if (getattr(self, "_chrome_connecting", False) or not pin or self._chrome_state != "ready"
                    or self._chrome_verified_pin != pin or self._chrome_needs_ready_check()):
                self.status_var.set("Сначала нажмите «Подключиться» и выберите чат ChatGPT.")
                return
            if sid != pin or self.chrome_pin_var.get().strip() != pin:
                self.status_var.set("Отправка заблокирована: чат и подключение не совпадают. Откройте чат заново.")
                return
            sid = pin
            prov = self.providers["Chrome GPT"]
            if isinstance(prov, ChromeGptProvider):
                prov.port = self.budget.prefs.chrome_port  # Binding/close happens in the worker, not Tk.

        if name == "Chrome GPT":
            if not self._single_finished.is_set():
                self.status_var.set("Предыдущая операция ещё завершается. Повторная отправка запрещена.")
                return
            try:
                self.store.chrome_begin(sid, prompt)
            except Exception as exc:
                self.status_var.set(str(exc))
                return
        self._single_context = {"provider": name, "mode": "Single", "session": sid,
                                "chat_id": self.store.get_active_chat_id(name), "state": "sending"}
        self.store._data["last_single_operation"] = dict(self._single_context)
        self.store.save()
        self.input.delete("1.0", tk.END)
        self._last_user_prompt = prompt
        self._set_resume_enabled(False)
        self.store.append_message(name, ChatMessage(role="user", text=prompt, provider=name))
        self._append_view("user", prompt)
        self._stop_flag.clear()
        self._relay_running = False
        self._set_busy(True)
        self._refresh_model_label()
        self.status_var.set(f"{name}: sending…")

        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END, f"{name}: ", "assistant")
        self._stream_mark = self.chat.index(tk.INSERT)
        self.chat.configure(state=tk.DISABLED)

        provider = self._provider()

        token = threading.Event()
        finished = threading.Event()
        self._single_token = token
        self._single_finished = finished
        started = time.monotonic()
        self._single_started = started
        self._single_expected_sid = sid
        self._single_phase = "1/3 Проверяем чат и отправляем один раз"

        def emit(kind, value):
            self._ui_q.put(("single_message", (token, kind, value)))

        def worker() -> None:
            try:
                result = provider.send(
                    prompt, session_id=sid,
                    on_delta=lambda value: emit("delta", value),
                    on_status=lambda value: emit("status", value),
                    on_event=lambda value: emit("event", value),
                    should_stop=lambda: token.is_set() or self._stop_flag.is_set(),
                )
            except Exception as exc:
                result = TurnResult(text="", session_id=sid,
                    error=f"{type(exc).__name__}: {exc}",
                    outcome="uncertain" if name == "Chrome GPT" else "error")
            finally:
                finished.set()
            emit("done_single", result)

        threading.Thread(target=worker, daemon=True).start()
        if name == "Chrome GPT":
            self.root.after(250, lambda: self._watch_chrome_turn(token, sid, started))

    def _watch_chrome_turn(self, token, sid, started) -> None:
        if token is not self._single_token or token.is_set():
            return
        elapsed = time.monotonic() - started
        if elapsed >= self._chrome_total_timeout or self._stop_flag.is_set():
            token.set()
            self._finish_single(TurnResult(text="", session_id=sid, outcome="uncertain",
                error="SEND_UNCERTAIN: ожидание завершено. Сообщение могло уйти; проверьте браузер. Автоповтора нет."))
            return
        self.status_var.set(f"{self._single_phase} · {int(elapsed)} с / {int(self._chrome_total_timeout)} с")
        self.root.after(250, lambda: self._watch_chrome_turn(token, sid, started))

    def _send_relay(self, prompt: str) -> None:
        starter = self.provider_name.get()
        self.input.delete("1.0", tk.END)
        self.store.append_message(
            RELAY_HISTORY_KEY,
            ChatMessage(role="user", text=prompt, provider=starter),
        )
        self._append_view("user", prompt)
        self._append_view(
            "system",
            f"Relay start={starter}, max forwards={MAX_RELAYS}",
            tag="system",
            prefix="sys",
        )
        self.store.append_message(
            RELAY_HISTORY_KEY,
            ChatMessage(
                role="system",
                text=f"Relay start={starter}, max forwards={MAX_RELAYS}",
                provider="",
            ),
        )

        self._stop_flag.clear()
        self._relay_running = True
        self._active_provider.clear()
        self._set_busy(True)
        self.status_var.set(f"Relay: {starter}…")
        sessions = self.store.get_relay_sessions()

        def worker() -> None:
            def on_turn_start(index: int, provider: str, _prompt: str, is_relay: bool) -> None:
                self._ui_q.put(("relay_turn_start", (index, provider, is_relay)))

            def on_delta(chunk: str) -> None:
                self._ui_q.put(("delta", chunk))

            def on_status(msg: str) -> None:
                self._ui_q.put(("status", msg))

            self._emit_cli_event(CliEvent("stage", "relay run started", provider=starter))
            result = run_relay(
                self.providers,
                starter=starter,
                user_prompt=prompt,
                sessions=sessions,
                max_relays=MAX_RELAYS,
                on_turn_start=on_turn_start,
                on_delta=on_delta,
                on_status=on_status,
                on_event=self._emit_cli_event,
                should_stop=self._stop_flag.is_set,
                active_provider_out=self._active_provider,
            )
            self._emit_cli_event(
                CliEvent(
                    "result",
                    "relay finished",
                    f"turns={len(result.turns)} relays={result.relays_done}",
                    provider=starter,
                )
            )
            self._ui_q.put(("done_relay", result))

        threading.Thread(target=worker, daemon=True).start()

    def _stop(self) -> None:
        if self._project_ui.active():
            self._project_ui.stop()
            return
        if (
            getattr(self, "_chrome_connecting", False)
            or getattr(self, "_chrome_setup_cancel", None)
            or getattr(self, "_chrome_picking", False)
            or getattr(self, "_chrome_wait_user", False)
        ):
            self._abort_chrome_ops()
            self.status_var.set("Подключение ChatGPT остановлено.")
        self._stop_flag.set()
        if self._is_queue_mode() or self._relay_running:
            names = list(self.providers.keys())
        else:
            names = list(self._active_provider) if self._relay_running else [self.provider_name.get()]
            if self._relay_running and not names:
                names = list(self.providers.keys())
        for name in names:
            try:
                self.providers[name].stop()
            except Exception:  # noqa: BLE001
                pass
        self.status_var.set("Stopping…")

    def _drain_ui(self) -> None:
        try:
            while True:
                kind, payload = self._ui_q.get_nowait()
                if kind.startswith("project_"):
                    self._project_ui.handle(kind, payload)
                    continue
                if kind == "single_message":
                    token, kind, payload = payload
                    if token is not self._single_token or token.is_set():
                        continue
                    if kind == "status":
                        self._single_phase = str(payload)
                    if kind == "event":
                        self._append_event(payload)
                        continue
                    if kind == "done_single":
                        token.set()
                if kind == "delta":
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.insert(tk.END, payload, "assistant")
                    self.chat.configure(state=tk.DISABLED)
                    self.chat.see(tk.END)
                elif kind == "status":
                    self.status_var.set(str(payload))
                    if (
                        not self._is_relay_mode()
                        and not self._is_safe_mode()
                        and not self._is_queue_mode()
                        and str(payload).startswith("session=")
                    ):
                        sid = str(payload).split("=", 1)[1].strip()
                        if sid:
                            self.session_var.set(sid)
                elif kind == "cli_event":
                    self._append_event(payload)
                    if (
                        isinstance(payload, CliEvent)
                        and payload.kind == "status"
                        and payload.summary == "model"
                        and payload.detail
                    ):
                        self._refresh_model_label(payload.detail)
                elif kind == "safe_sys":
                    self._append_view("system", str(payload), tag="system", prefix="sys")
                    self.store.append_message(
                        SAFE_TASK_HISTORY_KEY,
                        ChatMessage(role="system", text=str(payload), provider=""),
                    )
                elif kind == "safe_stream_begin":
                    agent = str(payload)
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.insert(tk.END, f"{agent}: ", "relay")
                    self._stream_mark = self.chat.index(tk.INSERT)
                    self.chat.configure(state=tk.DISABLED)
                elif kind == "safe_plan_done":
                    self._finish_safe_plan(payload)
                elif kind == "safe_apply_done":
                    self._finish_safe_apply(payload)
                elif kind == "queue_step_done":
                    self._finish_queue_step(payload)
                elif kind == "chrome_setup":
                    if isinstance(payload, tuple) and len(payload) == 2:
                        self._set_chrome_setup(int(payload[0]), str(payload[1]))
                    elif isinstance(payload, dict):
                        self._set_chrome_setup(
                            int(payload.get("step") or 0),
                            str(payload.get("detail") or ""),
                        )
                elif kind == "model_choices":
                    self._models_loading = False
                    self.cursor_model_box.configure(values=payload)
                    self.codex_model_box.configure(values=list_codex_model_choices())
                    self.status_var.set("Список моделей обновлён. Пустой выбор — настройки CLI.")
                elif kind == "model_choices_error":
                    self._models_loading = False
                    self.status_var.set("Не удалось обновить модели: " + str(payload))
                elif kind in ("chrome_first_step", "chrome_first_done", "chrome_first_error"):
                    if isinstance(payload, tuple) and len(payload) >= 2:
                        token = payload[0]
                        value = payload[1]
                        op_id = payload[2] if len(payload) >= 3 else getattr(self, "_chrome_op_id", 0)
                    else:
                        continue
                    if token.is_set() or token is not getattr(self, "_chrome_setup_cancel", None):
                        continue
                    if not self._chrome_op_is_current(op_id):
                        continue
                    if kind == "chrome_first_step":
                        self.chrome_seed_var.set(value)
                        self._chrome_wait_user = True
                        self._chrome_flow_step = 2
                        self._chrome_detail = (
                            "Войдите в браузере при необходимости. Отправьте текст ниже ОДИН РАЗ "
                            "в новом пустом чате. Дальше проверю код и подключусь сам. Уже отправили — не повторяйте."
                        )
                        self._set_chrome_setup(2, self._chrome_detail)
                        after = (
                            self.chrome_progress_label
                            if hasattr(self, "chrome_progress_label")
                            else self.chrome_chat_status
                        )
                        if not self.chrome_seed_row.winfo_manager():
                            self.chrome_seed_row.pack(fill=tk.X, pady=4, after=after)
                        self.status_var.set("Жду ваше первое сообщение в отдельном чате.")
                        self._sync_chrome_ui()
                    elif kind == "chrome_first_error":
                        self._chrome_setup_cancel = None
                        self._chrome_connecting = False
                        self._chrome_wait_user = False
                        self._chrome_state = "error"
                        self._chrome_flow_step = 2
                        self._chrome_detail = (
                            f"Этап «выбор / подготовка нового чата» не завершён: {value}. "
                            "Дальше: «Создать новый чат Chrome…» или «Подключиться» к существующей вкладке."
                        )
                        self._set_chrome_setup(2, self._chrome_detail)
                        self.status_var.set("Подключение пока не завершено. Подсказка — на вкладке «Чаты».")
                        self._sync_chrome_ui()
                    else:
                        self._chrome_setup_cancel = None
                        self._chrome_connecting = False
                        self._chrome_wait_user = False
                        self._chrome_connection_ready(value)
                elif kind == "chrome_connected":
                    data = payload if isinstance(payload, dict) else {"id": payload}
                    if not self._chrome_op_is_current(data.get("op", getattr(self, "_chrome_op_id", 0))):
                        continue
                    self._chrome_connection_ready(str(data["id"]))
                elif kind == "chrome_status":
                    data = payload if isinstance(payload, dict) else {}
                    if not self._chrome_op_is_current(data.get("op", getattr(self, "_chrome_op_id", 0))):
                        continue
                    detail = str(data.get("detail") or "").strip()
                    if detail:
                        self._chrome_detail = detail
                        step = int(data.get("step") or getattr(self, "_chrome_flow_step", 1) or 1)
                        self._set_chrome_setup(step, detail)
                        self.status_var.set(detail)
                        self._sync_chrome_ui()
                elif kind == "chrome_chat_list":
                    data = payload if isinstance(payload, dict) else {"chats": payload}
                    if not self._chrome_op_is_current(data.get("op", getattr(self, "_chrome_op_id", 0))):
                        continue
                    self._chrome_connecting = False
                    self._chrome_wait_user = True
                    self._chrome_picking = True
                    self._chrome_state = "unchecked"
                    self._chrome_flow_step = 2
                    chats = data.get("chats") if isinstance(data, dict) else []
                    if not isinstance(chats, list):
                        chats = []
                    self._populate_chrome_chat_list(chats)
                    n = len(self._ux.chrome_chat_ids)
                    source = str(data.get("source") or "sidebar")
                    if hasattr(self, "chrome_picker_title_var"):
                        self.chrome_picker_title_var.set(
                            "Разговоры ChatGPT (боковая панель):"
                            if source == "sidebar"
                            else "Разговоры ChatGPT:"
                        )
                    if n:
                        self._chrome_detail = (
                            f"Chrome подключён · найдено в боковой панели: {n}. "
                            "Требуется действие: выберите строку и нажмите "
                            f"«{dispatcher_ux.CHROME_BTN_CONNECT_SELECTED}». "
                            "Личный чат сам не выбирается; содержимое чатов при списке не читалось."
                        )
                    else:
                        empty_reason = str(data.get("empty_reason") or "").strip()
                        self._chrome_detail = empty_reason or (
                            "Chrome подключён · боковая панель прочитана, но разговоров (/c/…) нет. "
                            "Это не ошибка чтения списка. Создайте чат в «Настройках» или обновите после входа."
                        )
                    self._set_chrome_setup(2, self._chrome_detail)
                    after = (
                        self.chrome_progress_label
                        if hasattr(self, "chrome_progress_label")
                        else self.chrome_chat_status
                    )
                    if not self.chrome_picker.winfo_manager():
                        self.chrome_picker.pack(fill=tk.X, pady=4, after=after)
                    self.status_var.set(
                        "Список из боковой панели готов. Разговор ещё не подключён."
                        if n
                        else "Список прочитан, разговоров не видно."
                    )
                    self._sync_chrome_ui()
                elif kind == "chrome_need_pick":
                    # Same inline picker as the main path — no separate English modal.
                    chats = payload if isinstance(payload, list) else []
                    self._chrome_connecting = False
                    self._chrome_wait_user = True
                    self._chrome_picking = True
                    self._chrome_state = "unchecked"
                    self._chrome_flow_step = 2
                    self._populate_chrome_chat_list(chats if isinstance(chats, list) else [])
                    self._chrome_detail = (
                        f"Chrome подключён · найдено: {len(self._ux.chrome_chat_ids)}. "
                        f"Требуется действие: выберите строку и нажмите "
                        f"«{dispatcher_ux.CHROME_BTN_CONNECT_SELECTED}»."
                        if self._ux.chrome_chat_ids
                        else (
                            "Chrome подключён · боковая панель прочитана, но разговоров нет. "
                            "Обновите список или создайте новый чат в «Настройках»."
                        )
                    )
                    self._set_chrome_setup(2, self._chrome_detail)
                    after = (
                        self.chrome_progress_label
                        if hasattr(self, "chrome_progress_label")
                        else self.chrome_chat_status
                    )
                    if not self.chrome_picker.winfo_manager():
                        self.chrome_picker.pack(fill=tk.X, pady=4, after=after)
                    self.status_var.set("Выберите разговор в списке.")
                    self._sync_chrome_ui()
                elif kind == "chrome_connect_fail":
                    data = payload if isinstance(payload, dict) else {"error": str(payload), "stage": 3}
                    if not self._chrome_op_is_current(data.get("op", getattr(self, "_chrome_op_id", 0))):
                        continue
                    err = str(data.get("error") or payload)
                    stage = int(data.get("stage") or getattr(self, "_chrome_flow_step", 3) or 3)
                    stage_name = {
                        1: "подготовка браузера / чтение боковой панели",
                        2: "выбор разговора",
                        3: "открытие выбранного чата / проверка",
                    }.get(stage, "подключение")
                    self._chrome_connecting = False
                    # Clear pick-wait so primary is «Подключиться» again (not a disabled
                    # «Подключить выбранный чат» with an empty list after discovery failure).
                    self._chrome_picking = False
                    self._chrome_wait_user = False
                    self._chrome_verified_pin = None
                    self._chrome_state = "error"
                    self._chrome_flow_step = stage
                    self._chrome_detail = (
                        f"Не подключён · этап «{stage_name}»: {err}. "
                        "История сохранена. Дальше: исправьте причину и снова нажмите «Подключиться»."
                    )
                    self._set_chrome_setup(stage, self._chrome_detail)
                    if hasattr(self, "chrome_picker") and not getattr(self._ux, "chrome_chat_ids", None):
                        self.chrome_picker.pack_forget()
                    self._sync_chrome_ui()
                    self._append_view("error", self._chrome_detail, tag="error", prefix="!")
                    short = err.split("\n", 1)[0][:120]
                    self.status_var.set(f"Chrome GPT не подключён ({stage_name}): {short}")
                elif kind == "relay_turn_start":
                    index, provider, is_relay = payload
                    # close previous stream line
                    if self._stream_mark is not None:
                        self.chat.configure(state=tk.NORMAL)
                        self.chat.insert(tk.END, "\n\n", "assistant")
                        self.chat.configure(state=tk.DISABLED)
                    label = f"{'Relay' if is_relay else 'Start'} #{index} · {provider}"
                    self._append_view("system", label, tag="system", prefix="sys")
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.insert(tk.END, f"{provider}: ", "relay")
                    self._stream_mark = self.chat.index(tk.INSERT)
                    self.chat.configure(state=tk.DISABLED)
                    self.status_var.set(label)
                elif kind == "done_single":
                    self._finish_single(payload)
                elif kind == "done_relay":
                    self._finish_relay(payload)
        except queue.Empty:
            pass
        self.root.after(80, self._drain_ui)

    def _finish_safe_plan(self, payload) -> None:
        if self._stream_mark is not None:
            self.chat.configure(state=tk.NORMAL)
            self.chat.insert(tk.END, "\n\n", "assistant")
            self.chat.configure(state=tk.DISABLED)
            self._stream_mark = None

        kind, data = payload
        if kind == "error":
            self._append_view("error", str(data), tag="error", prefix="!")
            self.store.append_message(
                SAFE_TASK_HISTORY_KEY,
                ChatMessage(role="system", text=f"error: {data}", provider=""),
            )
            self.status_var.set(f"Error: {data}")
            self._safe_plan = None
            self._set_busy(False)
            return

        plan: PlanResult = data
        agent = plan.provider
        text = (plan.plan_text or "").strip()
        if text:
            # stream may already show text; still persist
            self.store.append_message(
                SAFE_TASK_HISTORY_KEY,
                ChatMessage(role="assistant", text=text, provider=agent),
            )
        if plan.turn.session_id:
            self.session_var.set(plan.turn.session_id)
            self.store.set_session_id(SAFE_TASK_HISTORY_KEY, plan.turn.session_id)

        cmds = plan.commands
        patch_lines: list[str] = []
        if plan.patch_error:
            patch_lines.append(f"PATCH BLOCKED: {plan.patch_error}")
        elif plan.has_valid_patch:
            patch_lines.append(f"PATCH ok · files={len(plan.patch_files)}")
            patch_lines.extend(f"  • {f}" for f in plan.patch_files)
            preview = (plan.patch_text or "")[:800]
            patch_lines.append(preview)
            if plan.patch_text and len(plan.patch_text) > 800:
                patch_lines.append("…(truncated in chat; full in Approve)")
        else:
            patch_lines.append("(no ```diff``` block)")
        summary = (
            f"Plan ready · worktree={plan.worktree.path.name}\n"
            + "\n".join(patch_lines)
            + "\n"
            + (
                "\n".join(f"  cmd • {c}" for c in cmds)
                if cmds
                else "  (no ```commands``` block)"
            )
            + "\n→ Approve applies patch+tests in worktree only, or Deny."
        )
        self._append_view("system", summary, tag="system", prefix="sys")
        self.store.append_message(
            SAFE_TASK_HISTORY_KEY,
            ChatMessage(role="system", text=summary, provider=""),
        )
        if plan.error and not text:
            self._append_view("error", plan.error, tag="error", prefix="!")
            self.status_var.set(f"Error: {plan.error}")
            self._safe_plan = None
        elif plan.patch_error and not plan.commands:
            self._append_view("error", plan.patch_error, tag="error", prefix="!")
            self.status_var.set(f"Patch blocked: {plan.patch_error}")
            self._safe_plan = plan  # keep for Deny/report, Approve disabled via can_approve
            self._set_approve_enabled(False)
        else:
            self._safe_plan = plan
            self.status_var.set("Awaiting Approve / Deny")
            if not plan.can_approve:
                self._set_approve_enabled(False)
        try:
            self._save_transcript()
        except OSError:
            pass
        self._refresh_chats_list()
        self._set_busy(False)

    def _finish_safe_apply(self, report) -> None:
        self._safe_plan = None
        self._set_approve_enabled(False)
        self._append_view("system", report.text, tag="system", prefix="report")
        self.store.append_message(
            SAFE_TASK_HISTORY_KEY,
            ChatMessage(role="system", text=report.text, provider="report"),
        )
        try:
            path = write_snapshot(
                mode="Safe task",
                status=self.status_var.get(),
                sessions=self.session_var.get(),
                messages=self.store.get_messages(SAFE_TASK_HISTORY_KEY),
            )
            (logs_dir() / "latest_safe_task_report.txt").write_text(
                report.text, encoding="utf-8"
            )
            self.status_var.set(
                f"Safe task done · steps={report.apply.steps_used if report.apply else 0} · {path.name}"
            )
        except OSError:
            self.status_var.set("Safe task done")
        self._refresh_chats_list()
        self._set_busy(False)

    def _finish_single(self, result) -> None:
        try:
            if self.provider_name.get() == "Chrome GPT":
                expected = getattr(self, "_single_expected_sid", None) or self.session_var.get()
                if result.session_id and result.session_id != expected:
                    result.outcome = "uncertain"
                    result.text = ""
                    result.error = "Ответ относится к другому чату. Отправка не подтверждена."
                result.session_id = expected
            self._finish_single_impl(result)
        except Exception as exc:
            cid = self.session_var.get()
            op = self.store._data.get("chrome_operations", {}).get(cid)
            if op:
                op["state"] = "uncertain"
            self.status_var.set(f"SEND_UNCERTAIN: не удалось сохранить результат ({type(exc).__name__}). Проверьте браузер; повтор запрещён.")
        finally:
            self._set_busy(False)

    def _finish_single_impl(self, result) -> None:
        name = self._single_context.get("provider") or self.provider_name.get()
        self._single_context.update(state=result.outcome, detail=result.error or "Ответ получен")
        self.store._data["last_single_operation"] = dict(self._single_context)
        if name == "Chrome GPT":
            confirmed = result.outcome == "ok" and bool((result.text or "").strip()) and not result.error
            self.store.chrome_finish(result.session_id or self.session_var.get(), confirmed=confirmed,
                                     detail=result.error or result.outcome)
            if not confirmed:
                result.outcome = "uncertain"
                result.stopped = False
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END, "\n\n", "assistant")
        self.chat.configure(state=tk.DISABLED)

        if result.session_id:
            self.session_var.set(result.session_id)
            self.store.set_session_id(name, result.session_id)
            if name == "Chrome GPT":
                self.chrome_pin_var.set(result.session_id)
                self.budget.set_pin(result.session_id)
        if getattr(result, "model", None):
            self._refresh_model_label(result.model)

        # Local request accounting only — never invent remaining quotas.
        self.budget.record_request(name)
        self._refresh_budget_label()

        text = (result.text or "").strip()
        if text:
            self.store.append_message(
                name, ChatMessage(role="assistant", text=text, provider=name)
            )
            if self._stream_mark:
                current = self.chat.get(self._stream_mark, "end-2c").strip()
                if not current and text:
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.insert(self._stream_mark, text, "assistant")
                    self.chat.configure(state=tk.DISABLED)

        outcome = getattr(result, "outcome", "ok") or "ok"
        if result.stopped:
            self.status_var.set("Stopped")
            self.store.append_message(
                name, ChatMessage(role="system", text="(stopped)", provider=name)
            )
        elif outcome in ("stalled", "disconnect", "uncertain"):
            msg = result.error or f"Turn ended with outcome={outcome}"
            self.status_var.set("SEND_UNCERTAIN — проверьте сообщение в браузере. Автоповтора нет."
                                if name == "Chrome GPT" else f"{outcome}: сессия сохранена")
            self._append_view("error", msg, tag="error")
            self.store.append_message(
                name,
                ChatMessage(
                    role="system",
                    text=f"{outcome}: {msg}",
                    provider=name,
                ),
            )
            if result.session_id or self.session_var.get().strip():
                self._set_resume_enabled(True)
        elif result.error and not text:
            self.status_var.set(f"Error: {result.error}")
            self._append_view("error", result.error, tag="error")
            self.store.append_message(
                name,
                ChatMessage(role="system", text=f"error: {result.error}", provider=name),
            )
        else:
            self.status_var.set("Ответ ChatGPT получен и сохранён ✅" if name == "Chrome GPT" else "Ready")

        self._stream_mark = None
        try:
            self._save_transcript()
        except OSError:
            pass
        self._refresh_chats_list()
        self._set_busy(False)

    def _finish_relay(self, result) -> None:
        if self._stream_mark is not None:
            self.chat.configure(state=tk.NORMAL)
            self.chat.insert(tk.END, "\n\n", "assistant")
            self.chat.configure(state=tk.DISABLED)
            self._stream_mark = None

        self.store.set_relay_sessions(result.sessions)
        self._refresh_relay_session_label()

        for turn in result.turns:
            text = (turn.result.text or "").strip()
            if text:
                # Avoid double-append if we already streamed; still persist once.
                self.store.append_message(
                    RELAY_HISTORY_KEY,
                    ChatMessage(role="assistant", text=text, provider=turn.provider),
                )

        if result.stopped:
            msg = result.error or "Stopped by user"
            self.status_var.set(msg)
            self._append_view("system", msg, tag="system", prefix="sys")
            self.store.append_message(
                RELAY_HISTORY_KEY,
                ChatMessage(role="system", text=msg, provider=""),
            )
        elif result.error:
            self.status_var.set(f"Error: {result.error}")
            self._append_view("error", result.error, tag="error", prefix="!")
            self.store.append_message(
                RELAY_HISTORY_KEY,
                ChatMessage(role="system", text=f"error: {result.error}", provider=""),
            )
        else:
            self.status_var.set(
                f"Relay done · turns={len(result.turns)} · forwards={result.relays_done}/{MAX_RELAYS}"
            )
            self._append_view(
                "system",
                f"Done. Forwards used: {result.relays_done}/{MAX_RELAYS}",
                tag="system",
                prefix="sys",
            )
            self.store.append_message(
                RELAY_HISTORY_KEY,
                ChatMessage(
                    role="system",
                    text=f"Done. Forwards used: {result.relays_done}/{MAX_RELAYS}",
                    provider="",
                ),
            )

        self._relay_running = False
        self._active_provider.clear()
        try:
            self._save_transcript()
        except OSError:
            pass
        self._refresh_chats_list()
        self._set_busy(False)

    def _on_close(self) -> None:
        self._cancel_chrome_setup()
        if self._busy:
            self._stop()
        self.store._data["last_shell_tab"] = self._ux._last_tab
        self.store._data["last_mode"] = self.mode_var.get()
        try:
            self.store.save()
        except OSError:
            pass
        # After stop + store save: only Chrome this session launched.
        try:
            from bridge.cdp.launch import stop_owned_bridge_chrome

            stop_owned_bridge_chrome(
                port=int(getattr(self.budget.prefs, "chrome_port", 9222) or 9222),
                log=lambda m: self.status_var.set(m) if hasattr(self, "status_var") else None,
            )
        except Exception:
            pass
        self.root.destroy()


def _main_window() -> None:
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.25)
    except tk.TclError:
        pass
    # Taskbar cosmetics must never cause a second App to be constructed.
    taskbar_apply = None
    try:
        from cli_dispatcher.win_taskbar import apply_to_tk_root, icon_path

        taskbar_apply = apply_to_tk_root
        ico = icon_path()
        if ico is not None:
            try:
                root.iconbitmap(default=str(ico))
            except tk.TclError:
                try:
                    root.iconbitmap(str(ico))
                except tk.TclError:
                    pass
    except Exception:  # noqa: BLE001
        pass
    CliChatApp(root)
    root.update_idletasks()
    if taskbar_apply is not None:
        try:
            taskbar_apply(root)
        except Exception:  # noqa: BLE001
            pass  # Optional icon/AUMID failure leaves the single app usable.
    root.mainloop()


def main() -> None:
    from cli_dispatcher.desktop_lock import InstanceLock
    from cli_dispatcher.session_store import default_data_dir
    with InstanceLock(default_data_dir()):
        _main_window()


if __name__ == "__main__":
    main()
