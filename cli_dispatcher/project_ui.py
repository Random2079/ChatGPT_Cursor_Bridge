"""Tasks-page controller: «Мои проекты» home over the approved project_loop."""
from __future__ import annotations

import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from cli_dispatcher import ux
from cli_dispatcher.project_catalog import ProjectCatalog
from cli_dispatcher.project_context import prepare_project
from cli_dispatcher.project_loop import ProjectLoopRunner, validate_approved_test_cmd
from cli_dispatcher.project_stages import STATUS_LABEL, build_stage_rows

PHASES = {
    "coordinator": "GPT обдумывает задачу",
    "executor": "Cursor изменяет файлы",
    "host_tests": "Dispatcher проверяет результат",
    "complete": "Готово",
    "needs_user": "Нужно ваше решение",
    "stopped": "Остановлено",
}


class ProjectTaskController:
    def __init__(self, app):
        self.a = app
        self.last = None
        self.scope = None
        self.catalog = ProjectCatalog(app.store.path.parent / "project_catalog.json")
        self._home_built = False
        self._stage_expanded: set[str] = set()
        self._project_paths: list[str] = []

    def active(self):
        return self.a._project_preparing or self.a._project_loop_active

    def ensure_home(self) -> None:
        """Build «Мои проекты» chrome once inside the Tasks tab."""
        if self._home_built:
            return
        a = self.a
        if not hasattr(a, "safe_row"):
            return
        parent = a.safe_row
        # Hide legacy path entry / chat combobox from the main path.
        for child in list(parent.grid_slaves()):
            info = child.grid_info()
            if int(info.get("row", -1)) == 0:
                child.grid_remove()

        home = ttk.Frame(parent)
        home.grid(row=0, column=0, columnspan=4, sticky=tk.EW)
        home.columnconfigure(1, weight=1)
        a.projects_home = home

        ttk.Label(home, text="Корневая папка:").grid(row=0, column=0, sticky=tk.W, pady=2)
        a.projects_root_var = tk.StringVar(master=a.root, value=self.catalog.root or "")
        a.projects_root_entry = ttk.Entry(home, textvariable=a.projects_root_var, width=48)
        a.projects_root_entry.grid(row=0, column=1, sticky=tk.EW, padx=(ux.PAD_S, 4), pady=2)
        ttk.Button(home, text="Выбрать…", style="Secondary.TButton", command=self.pick_root).grid(
            row=0, column=2, padx=2, pady=2
        )
        ttk.Button(home, text="Обновить список", style="Secondary.TButton", command=self.refresh_projects).grid(
            row=0, column=3, padx=2, pady=2
        )

        ttk.Label(home, text="Проект:").grid(row=1, column=0, sticky=tk.W, pady=2)
        a.projects_list_var = tk.StringVar(master=a.root, value="")
        a.projects_box = ttk.Combobox(
            home, textvariable=a.projects_list_var, values=(), state="readonly", width=56
        )
        a.projects_box.grid(row=1, column=1, sticky=tk.EW, padx=(ux.PAD_S, 4), pady=2)
        a.projects_box.bind("<<ComboboxSelected>>", lambda _e: self.on_project_selected())
        ttk.Button(home, text="Другой…", style="Secondary.TButton", command=self.add_extra_project).grid(
            row=1, column=2, padx=2, pady=2
        )

        status_row = ttk.Frame(home)
        status_row.grid(row=2, column=0, columnspan=4, sticky=tk.EW, pady=(4, 0))
        a.gpt_link_var = tk.StringVar(master=a.root, value="GPT-чат: не привязан")
        a.cursor_status_var = tk.StringVar(master=a.root, value="Cursor Auto: готов к запуску после подтверждения")
        ttk.Label(status_row, textvariable=a.gpt_link_var, wraplength=640).pack(side=tk.LEFT, anchor=tk.W)
        ttk.Button(
            status_row,
            text="Подключить GPT…",
            style="Secondary.TButton",
            command=self.connect_project_gpt,
        ).pack(side=tk.RIGHT, padx=4)
        ttk.Label(
            home,
            textvariable=a.cursor_status_var,
            style="Muted.TLabel",
            wraplength=880,
        ).grid(row=3, column=0, columnspan=4, sticky=tk.W, pady=(2, 0))

        # Keep scope entry for prepare(), but tucked away.
        if self.scope is None:
            self.scope = tk.StringVar(master=a.root, value=".")
            details_host = None
            for child in parent.winfo_children():
                if isinstance(child, ttk.Frame) and child is not home:
                    # Prefer the collapsible host already created in ux.
                    pass
            # Attach scope under test_entry parent if present.
            if hasattr(a, "test_entry"):
                scope_parent = a.test_entry.master
                ttk.Label(scope_parent, text="Разрешённые пути:").grid(row=2, column=0, sticky=tk.W)
                a.project_scope_entry = ttk.Entry(scope_parent, textvariable=self.scope, width=40)
                a.project_scope_entry.grid(row=2, column=1, columnspan=3, sticky=tk.EW)
                hint = ttk.Label(
                    scope_parent,
                    text="Точка — весь проект; чужие незакоммиченные файлы защищены.",
                    wraplength=700,
                    style="Muted.TLabel",
                )
                hint.grid(row=3, column=0, columnspan=4, sticky=tk.W)
                self.scope_widgets = [
                    w
                    for w in scope_parent.winfo_children()
                    if int(w.grid_info().get("row", -1)) in (2, 3)
                ]

        # History toolbar on the left list.
        if hasattr(a, "chats_list") and not hasattr(a, "project_history_bar"):
            left = a.chats_list.master
            bar = ttk.Frame(left)
            bar.pack(fill=tk.X, pady=(4, 0), before=a.chats_list)
            a.project_history_bar = bar
            ttk.Button(bar, text="↑", width=3, command=lambda: self.move_history(-1)).pack(side=tk.LEFT)
            ttk.Button(bar, text="↓", width=3, command=lambda: self.move_history(1)).pack(side=tk.LEFT, padx=2)
            ttk.Button(bar, text="Переименовать", command=self.rename_history).pack(side=tk.LEFT, padx=4)
            ttk.Button(bar, text="Удалить…", command=self.delete_history).pack(side=tk.LEFT)

        # Stage area lives in chat_frame (not ScrolledText internals).
        if hasattr(a, "chat_frame") and not hasattr(a, "project_stage_frame"):
            stage = ttk.Frame(a.chat_frame)
            # Pack above the transcript widget.
            stage.pack(fill=tk.X, pady=(0, 4), before=a.chat)
            a.project_stage_frame = stage
            a.project_stage_title = ttk.Label(stage, text="Ход работы", style="Muted.TLabel")
            a.project_stage_title.pack(anchor=tk.W)
            a.project_stage_body = ttk.Frame(stage)
            a.project_stage_body.pack(fill=tk.X, pady=(2, 0))

        # Logs button near composer actions.
        if hasattr(a, "_composer_actions") and not hasattr(a, "logs_btn"):
            a.logs_btn = ttk.Button(
                a._composer_actions,
                text="Логи",
                style="Secondary.TButton",
                command=self.open_logs_window,
            )
            a.logs_btn.pack(side=tk.RIGHT, padx=4)

        # Hide technical project chat combobox from main scenario.
        if hasattr(a, "project_chat_row"):
            a.project_chat_row.grid_remove()
        self._home_built = True

    def enter(self):
        a = self.a
        self.ensure_home()
        if not hasattr(self, "default_new_label"):
            self.default_new_label = a.new_chat_btn.cget("text")
        for widget in getattr(self, "scope_widgets", []):
            widget.grid()
        context = ("project_loop", None)
        previous = getattr(a, "_composer_context", None)
        if not hasattr(a, "_composer_drafts"):
            a._composer_drafts = {}
        if previous != context:
            if previous is not None:
                a._composer_drafts[previous] = a.input.get("1.0", "end-1c")
            a.input.delete("1.0", tk.END)
            a.input.insert("1.0", a._composer_drafts.get(context, ""))
            a._composer_context = context
        a._sync_shell_from_mode("Project task", select_tab=True)
        # Prefer work timeline over raw agent events on the main screen.
        if hasattr(a, "ev_frame") and hasattr(a, "_right_pane"):
            try:
                a._right_pane.forget(a.ev_frame)
            except tk.TclError:
                pass
        a.safe_row.pack(fill=tk.X)
        a.safe_agent_row.pack_forget()
        if hasattr(a, "queue_roles_label"):
            a.queue_roles_label.grid_remove()
        if hasattr(a, "scenario_hint_var"):
            a.scenario_hint_var.set(
                "Выберите проект из списка, при необходимости подключите GPT один раз — дальше связь запомнится."
            )
        a.left_list_label.configure(text="История задач")
        if hasattr(a, "chat") and a.chat.master.winfo_children():
            # First label in chat frame.
            for child in a.chat.master.winfo_children():
                if isinstance(child, ttk.Label) and child not in (
                    getattr(a, "project_stage_title", None),
                ):
                    try:
                        if "История" in str(child.cget("text")):
                            child.configure(text="Ход и отчёт")
                    except tk.TclError:
                        pass
        a.hint.configure(text="")
        # Collapse «Как работает этот режим» — do not show on main project screen.
        if hasattr(a, "hint") and a.hint.winfo_manager():
            try:
                a.hint.pack_forget()
            except tk.TclError:
                pass
        a.new_chat_btn.configure(text="Новая задача")
        a.resume_btn.pack_forget()
        a._set_approve_enabled(False)
        if hasattr(a, "project_history_bar"):
            a.project_history_bar.pack(fill=tk.X, pady=(4, 0), before=a.chats_list)
        if hasattr(a, "project_stage_frame") and hasattr(a, "chat_frame"):
            if not a.project_stage_frame.winfo_manager():
                a.project_stage_frame.pack(fill=tk.X, pady=(0, 4), before=a.chat)
        if hasattr(a, "logs_btn") and not a.logs_btn.winfo_manager():
            a.logs_btn.pack(side=tk.RIGHT, padx=4)
        self.refresh_projects()
        self.refresh_choices()
        a._refresh_project_list()
        self.render()
        self.controls(a._busy)
        self.sync_gpt_status()

    def leave(self):
        a = self.a
        if hasattr(self, "default_new_label"):
            a.new_chat_btn.configure(text=self.default_new_label)
        a.queue_roles_label.configure(text=ux.QUEUE_ROLES_HINT)
        for widget in getattr(self, "scope_widgets", []):
            widget.grid_remove()
        if hasattr(a, "project_history_bar"):
            a.project_history_bar.pack_forget()
        if hasattr(a, "project_stage_frame"):
            a.project_stage_frame.pack_forget()
        if hasattr(a, "logs_btn"):
            a.logs_btn.pack_forget()
        a._sync_events_panel()

    def pick_root(self):
        path = filedialog.askdirectory(title="Корневая папка проектов", mustexist=True)
        if not path:
            return
        self.catalog.set_root(path)
        self.a.projects_root_var.set(path)
        self.refresh_projects()

    def add_extra_project(self):
        path = filedialog.askdirectory(title="Добавить проект из другого расположения", mustexist=True)
        if not path:
            return
        resolved = self.catalog.add_extra(path)
        self.refresh_projects(select=resolved)

    def refresh_projects(self, select: str | None = None):
        a = self.a
        root = (a.projects_root_var.get() or "").strip()
        if root and root != self.catalog.root:
            self.catalog.set_root(root)
        items = self.catalog.list_projects()
        self._project_paths = [i["path"] for i in items]
        labels = [f"{i['name']}  —  {i['path']}" for i in items]
        a.projects_box.configure(values=labels or ("(нет проектов — выберите корневую папку)",))
        want = select or self.catalog.selected or a.project_var.get()
        index = 0
        if want:
            for i, p in enumerate(self._project_paths):
                if Path(p).resolve() == Path(want).resolve():
                    index = i
                    break
        if labels:
            a.projects_box.current(min(index, len(labels) - 1))
            self.on_project_selected()
        else:
            a.projects_list_var.set("(нет проектов — выберите корневую папку)")

    def on_project_selected(self):
        a = self.a
        idx = a.projects_box.current()
        if idx < 0 or idx >= len(self._project_paths):
            return
        path = self._project_paths[idx]
        self.catalog.set_selected(path)
        a.project_var.set(path)
        bind = self.catalog.binding_for(path)
        if bind.test_cmd:
            a.test_cmd_var.set(bind.test_cmd)
        if bind.last_goal and not a.input.get("1.0", "end-1c").strip():
            a.input.insert("1.0", bind.last_goal)
        self.sync_gpt_status()
        self.render()

    def sync_gpt_status(self):
        a = self.a
        path = a.project_var.get().strip()
        bind = self.catalog.binding_for(path) if path else None
        pin = (bind.chrome_session_id if bind else None) or self.selected_pin()
        verified = bool(
            pin
            and a._chrome_state == "ready"
            and a._chrome_verified_pin == pin
        )
        if not pin:
            a.gpt_link_var.set("GPT-чат: не привязан · нажмите «Подключить GPT…» (один раз)")
        elif verified:
            title = ""
            meta = a.store._find_chat(a.store.get_active_chat_id("Chrome GPT")) or {}
            title = meta.get("title") or ""
            a.gpt_link_var.set(
                f"GPT-чат: подключён · {title or 'чат'} · /c/{pin[:18]}…"
            )
        else:
            a.gpt_link_var.set(
                f"GPT-чат: запомнен /c/{pin[:18]}… · нужна проверка подключения"
            )
        if self.active():
            a.cursor_status_var.set(
                f"Cursor Auto: {getattr(a, '_project_phase_label', 'работает')}…"
            )
        else:
            a.cursor_status_var.set(
                "Cursor Auto: готов к запуску после подтверждения контекста"
            )

    def connect_project_gpt(self):
        """Open Chrome picker while keeping Project-task return context."""
        a = self.a
        path = a.project_var.get().strip()
        if path:
            self.catalog.update_binding(
                path,
                test_cmd=a.test_cmd_var.get().strip(),
                last_goal=a.input.get("1.0", "end-1c"),
            )
        a.mode_var.set("Project task")
        a._chrome_remember_return_context()
        a._chrome_choose_chat()

    def remember_pin_for_project(self, cid: str) -> None:
        path = self.a.project_var.get().strip()
        if path and cid:
            self.catalog.update_binding(path, chrome_session_id=cid)
            self.sync_gpt_status()

    def refresh_choices(self):
        """Keep hidden chat combobox in sync for prepare(); prefer catalog pin."""
        a = self.a
        previous = self.selected_pin()
        labels = [ux.PROJECT_CHAT_PLACEHOLDER]
        ids = [None]
        for chat in a.store.list_chats(key="Chrome GPT"):
            if chat.session_id and chat.session_id not in ids:
                labels.append(f"{chat.title} · /c/{chat.session_id}")
                ids.append(chat.session_id)
        a.project_chat_ids = ids
        if hasattr(a, "project_chat_box"):
            a.project_chat_box.configure(values=labels)
            bind = self.catalog.binding_for(a.project_var.get().strip()) if a.project_var.get() else None
            preferred = (
                (bind.chrome_session_id if bind else None)
                or previous
                or a._chrome_verified_pin
            )
            index = ids.index(preferred) if preferred in ids else 0
            try:
                a.project_chat_box.current(index)
            except Exception:  # noqa: BLE001
                pass
        self.sync_gpt_status()

    def selected_pin(self):
        a = self.a
        path = a.project_var.get().strip()
        if path:
            bind = self.catalog.binding_for(path)
            if bind.chrome_session_id:
                return bind.chrome_session_id
        index = a.project_chat_box.current() if hasattr(a, "project_chat_box") else -1
        ids = getattr(a, "project_chat_ids", [])
        return ids[index] if 0 <= index < len(ids) else None

    def controls(self, busy):
        a = self.a
        if not a._is_project_mode() and not self.active():
            return
        for name in ("tasks_scenario_box", "projects_box", "projects_root_entry"):
            widget = getattr(a, name, None)
            if widget:
                state = tk.DISABLED if busy else ("readonly" if name.endswith("box") else tk.NORMAL)
                if name == "projects_box":
                    state = tk.DISABLED if busy else "readonly"
                try:
                    widget.configure(state=state)
                except tk.TclError:
                    pass
        for name in ("project_entry", "test_entry", "project_scope_entry"):
            widget = getattr(a, name, None)
            if widget:
                widget.configure(state=tk.DISABLED if busy else tk.NORMAL)
        a.send_btn.configure(text="Подготовить запуск", state=tk.DISABLED if busy else tk.NORMAL)
        a.input.configure(state=tk.DISABLED if busy else tk.NORMAL)

    def message(self, text):
        self.a.project_status_var.set(text)
        self.a.status_var.set(text)

    def prepare(self):
        a = self.a
        if a._busy or self.active() or a._chrome_connecting:
            return
        pin = self.selected_pin()
        if not pin:
            self.message("Сначала подключите отдельный GPT-чат кнопкой «Подключить GPT…».")
            return
        if a._chrome_state != "ready" or a._chrome_verified_pin != pin:
            self.message("GPT-чат ещё не проверен. Нажмите «Подключить GPT…» и завершите проверку.")
            return
        op = a.store._data.get("chrome_operations", {}).get(pin, {})
        if op.get("state") in ("pending", "uncertain"):
            self.message(
                "Прежняя отправка не подтверждена. Проверьте браузер и отметьте результат в Настройках. Повтора не будет."
            )
            return
        goal = a.input.get("1.0", "end-1c").strip()
        project, command = a.project_var.get().strip(), a.test_cmd_var.get().strip()
        error = validate_approved_test_cmd(command)
        if not project or not goal or error:
            self.message(
                "Укажите проект, задачу и команду проверки в «Параметрах проверки». " + (error or "")
            )
            return
        self.catalog.update_binding(project, chrome_session_id=pin, test_cmd=command, last_goal=goal)
        raw_scope = self.scope.get().strip() if self.scope else "."
        allowed = None if raw_scope in ("", ".") else [x.strip() for x in raw_scope.split(",") if x.strip()]
        a._project_gen += 1
        generation = a._project_gen
        a._project_preparing = True
        a._set_busy(True)
        self.message("Готовлю контекст. Сообщения ещё не отправляются.")
        self._append_stage_note("Подготовка контекста (без отправки)")

        def worker():
            try:
                value = prepare_project(project, goal, pin, command, allowed_paths=allowed)
                a._ui_q.put(("project_preview", (generation, value, None)))
            except Exception as exc:
                a._ui_q.put(("project_preview", (generation, None, str(exc))))

        threading.Thread(target=worker, daemon=True).start()

    def preview_text(self, preview):
        omissions = "\n".join(f"- {o.path}: {o.reason}" for o in preview.omissions) or "Нет"
        return (
            f"Проект: {preview.project}\nЧат: /c/{preview.chrome_session_id}\nЗадача: {preview.goal}\n"
            f"Проверка: {preview.test_cmd}\nРазрешённые пути: {preview.allowed_paths}\n"
            f"Только чтение (чужой WIP): {preview.dirty_paths}\n"
            "После подтверждения: автоматические сообщения в ЭТОТ чат и изменения выбранного проекта.\n"
            "Не более 60 минут и 6 запусков Cursor. Без публикаций, push и merge.\n\n"
            f"Пропуски/сокращения:\n{omissions}\n\nТочный передаваемый контекст:\n{preview.payload}"
        )

    def handle(self, kind, payload):
        a = self.a
        generation = payload[0]
        if generation != a._project_gen:
            return
        if kind == "project_preview":
            if not a._project_preparing:
                return
            _, preview, error = payload
            a._project_preparing = False
            if error or preview.error or preview.secrets_detected:
                a._set_busy(False)
                self.message("Запуск остановлен: " + (error or preview.error or "контекст содержит секреты"))
                return
            approved = a._show_text_window(
                "Проектная задача — контекст и разрешения",
                self.preview_text(preview),
                confirm=True,
                approval_label="Подтвердить и запустить",
            )
            if not approved or generation != a._project_gen:
                a._set_busy(False)
                self.message("Запуск отменён. Ничего не отправлено.")
                return
            a._stop_flag.clear()
            a._project_loop_active = True
            a._project_started_mono = time.monotonic()

            def phase(name, details):
                a._ui_q.put(("project_update", (generation, name, details)))

            self.a._project_runner = ProjectLoopRunner(
                a.project_store,
                a.providers["Chrome GPT"],
                a.providers["Cursor"],
                session_store=a.store,
                should_stop=a._stop_flag.is_set,
                on_phase=phase,
            )
            runner = a._project_runner
            self.message("Запуск подтверждён. GPT получает задачу.")
            self.tick(generation)

            def run():
                try:
                    result = runner.run(preview, approved=True)
                    a._ui_q.put(("project_done", (generation, result, None)))
                except Exception as exc:
                    a._ui_q.put(("project_done", (generation, None, str(exc))))

            threading.Thread(target=run, daemon=True).start()
        elif kind == "project_update":
            if not a._project_loop_active:
                return
            _, name, details = payload
            a._project_phase_label = PHASES.get(name, name)
            self.tick_text()
            a._refresh_project_list()
            rec = a.project_store.get(a.project_store.active_id() or "")
            self.render(rec)
        elif kind == "project_done":
            if not a._project_loop_active:
                return
            _, result, error = payload
            a._project_loop_active = False
            a._project_runner = None
            a._project_preparing = False
            a._set_busy(False)
            self.last = result
            a._refresh_project_list()
            if error:
                self.message("Нужно решение: " + error + ". Автоповтора нет.")
            else:
                label = PHASES.get(result.state, result.state)
                self.message(
                    f"{label} · запусков Cursor: {result.executor_count}/6 · {result.reason or result.error or ''}"
                )
                self.render(result)
            self.sync_gpt_status()

    def tick(self, generation):
        if generation != self.a._project_gen or not self.a._project_loop_active:
            return
        self.tick_text()
        self.a.root.after(500, lambda: self.tick(generation))

    def tick_text(self):
        a = self.a
        seconds = int(time.monotonic() - (a._project_started_mono or time.monotonic()))
        current = a.project_store.get(a.project_store.active_id() or "")
        count = current.executor_count if current else 0
        self.message(
            f'{getattr(a, "_project_phase_label", "Подготовка")} · Cursor {count}/6 · {seconds // 60:02}:{seconds % 60:02} / 60:00'
        )
        self.sync_gpt_status()

    def stop(self):
        a = self.a
        if a._project_preparing:
            a._project_gen += 1
            a._project_preparing = False
            a._set_busy(False)
            self.message("Подготовка отменена. Ничего не отправлено.")
        elif a._project_loop_active:
            a._stop_flag.set()
            if a._project_runner:
                a._project_runner.stop()
            self.message("Останавливаю текущую задачу. Повторных отправок не будет.")

    def open_selected(self):
        a = self.a
        selection = a.chats_list.curselection()
        if selection and int(selection[0]) < len(a._project_task_ids):
            record = a.project_store.get(a._project_task_ids[int(selection[0])])
            self.render(record)

    def _selected_task_id(self) -> str | None:
        a = self.a
        selection = a.chats_list.curselection()
        if not selection:
            return None
        i = int(selection[0])
        if 0 <= i < len(a._project_task_ids):
            return a._project_task_ids[i]
        return None

    def rename_history(self):
        tid = self._selected_task_id()
        if not tid:
            return
        rec = self.a.project_store.get(tid)
        if not rec:
            return
        current = rec.title or (rec.goal[:40] if rec.goal else tid[:8])
        name = simpledialog.askstring("Переименовать задачу", "Новое имя в истории:", initialvalue=current)
        if name is None:
            return
        self.a.project_store.rename_task(tid, name)
        self.a._refresh_project_list()

    def delete_history(self):
        tid = self._selected_task_id()
        if not tid:
            return
        if tid == self.a.project_store.active_id():
            messagebox.showinfo("Удаление", "Активную задачу удалить нельзя.")
            return
        rec = self.a.project_store.get(tid)
        if not rec:
            return
        if not messagebox.askyesno(
            "Удалить запись?",
            "Удалить запись из истории Dispatcher?\nФайлы проекта не затрагиваются.",
        ):
            return
        ok = self.a.project_store.delete_task(tid, confirm=True)
        if not ok:
            messagebox.showinfo("Удаление", "Нельзя удалить активную или незавершённую задачу.")
            return
        self.a._refresh_project_list()
        self.render()

    def move_history(self, direction: int):
        tid = self._selected_task_id()
        if not tid:
            return
        if tid == self.a.project_store.active_id():
            messagebox.showinfo("Порядок", "Активную задачу нельзя переставлять.")
            return
        if not self.a.project_store.move_task(tid, direction=direction):
            return
        self.a._refresh_project_list()
        # Reselect moved id.
        try:
            idx = self.a._project_task_ids.index(tid)
            self.a.chats_list.selection_clear(0, tk.END)
            self.a.chats_list.selection_set(idx)
        except ValueError:
            pass

    def _append_stage_note(self, text: str) -> None:
        a = self.a
        a.chat.configure(state=tk.NORMAL)
        a.chat.insert(tk.END, text + "\n", "system")
        a.chat.configure(state=tk.DISABLED)

    def _rebuild_stages(self, record=None) -> None:
        a = self.a
        body = getattr(a, "project_stage_body", None)
        if body is None:
            return
        for child in body.winfo_children():
            child.destroy()
        if record is None:
            rows = build_stage_rows(phase="idle", state="idle")
        else:
            rows = build_stage_rows(
                phase=getattr(record, "phase", None),
                state=getattr(record, "state", None),
                history=getattr(record, "history", None) or [],
                reason=getattr(record, "reason", None),
                error=getattr(record, "error", None),
                executor_count=int(getattr(record, "executor_count", 0) or 0),
                last_checks_passed=getattr(record, "last_checks_passed", None),
            )
        for row in rows:
            fr = ttk.Frame(body)
            fr.pack(fill=tk.X, pady=1)
            mark = {"pending": "·", "active": "►", "done": "✓", "blocked": "!"}.get(row["status"], "·")
            label = f"{mark} {row['title']} — {STATUS_LABEL.get(row['status'], row['status'])}"
            btn = ttk.Button(
                fr,
                text=label,
                style="Secondary.TButton",
                command=lambda sid=row["id"], det=row["details"]: self._toggle_stage(sid, det),
            )
            btn.pack(side=tk.LEFT, fill=tk.X, expand=True)
            if row["id"] in self._stage_expanded and row["details"]:
                ttk.Label(body, text=row["details"], wraplength=720, style="Muted.TLabel").pack(
                    anchor=tk.W, padx=12
                )

    def _toggle_stage(self, stage_id: str, details: str) -> None:
        if stage_id in self._stage_expanded:
            self._stage_expanded.discard(stage_id)
        else:
            self._stage_expanded.add(stage_id)
        rec = self.last
        if rec is None and self.a.project_store.active_id():
            rec = self.a.project_store.get(self.a.project_store.active_id())
        self._rebuild_stages(rec)
        if details and stage_id in self._stage_expanded:
            self.a.status_var.set(details.split("\n", 1)[0][:160])

    def render(self, record=None):
        a = self.a
        record = record or self.last
        self._rebuild_stages(record)
        if record is None:
            text = (
                "1) Выберите корневую папку и проект.\n"
                "2) При первом запуске подключите отдельный GPT-чат.\n"
                "3) Опишите цель и нажмите «Подготовить запуск».\n"
                "Подтверждение обязательно; до него сообщений нет."
            )
        else:
            title = record.title or record.goal
            text = (
                f"{PHASES.get(record.state, record.state)}\n{title}\n{record.project}\n"
                f"Cursor: {record.executor_count}/6\nПроверки: {record.last_checks_passed}\n"
                f"{record.reason or record.error or ''}\n"
            )
            artifact = a.project_store.read_artifact(record.id) or {}
            for report in artifact.get("reports", []):
                text += f"\n--- {report['kind']} ---\n{report['text']}\n"
        a.chat.configure(state=tk.NORMAL)
        a.chat.delete("1.0", tk.END)
        a.chat.insert("1.0", text)
        a.chat.configure(state=tk.DISABLED)

    def new_task(self):
        if not self.active():
            self.last = None
            self.a.input.delete("1.0", tk.END)
            self.render()

    def open_logs_window(self):
        a = self.a
        win = tk.Toplevel(a.root)
        win.title("Технические логи")
        win.geometry("720x420")
        txt = tk.Text(win, wrap=tk.WORD, font=ux.THEME_FONT_MONO)
        txt.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        content = ""
        if hasattr(a, "events"):
            content = a.events.get("1.0", "end-1c")
        if not content.strip():
            content = "(Пока нет технических событий в этой сессии.)"
        txt.insert("1.0", content)
        txt.configure(state=tk.DISABLED)
        bar = ttk.Frame(win)
        bar.pack(fill=tk.X, padx=8, pady=(0, 8))

        def copy_all():
            a.root.clipboard_clear()
            a.root.clipboard_append(txt.get("1.0", "end-1c"))

        ttk.Button(bar, text="Копировать", command=copy_all).pack(side=tk.LEFT)
        ttk.Button(bar, text="Закрыть", command=win.destroy).pack(side=tk.RIGHT)
