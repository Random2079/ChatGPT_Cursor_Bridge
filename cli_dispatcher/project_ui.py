"""Tasks-page controller for the approved, bounded GPT/Cursor project workflow."""
from __future__ import annotations
import threading
import time
import tkinter as tk
from tkinter import ttk
from cli_dispatcher import ux
from cli_dispatcher.project_context import prepare_project
from cli_dispatcher.project_loop import ProjectLoopRunner, validate_approved_test_cmd

PHASES = {'coordinator':'GPT обдумывает задачу', 'executor':'Cursor изменяет файлы',
          'host_tests':'Dispatcher проверяет результат', 'complete':'Готово',
          'needs_user':'Нужно ваше решение', 'stopped':'Остановлено'}

class ProjectTaskController:
    def __init__(self, app):
        self.a = app
        self.last = None
        self.scope = None

    def active(self):
        return self.a._project_preparing or self.a._project_loop_active

    def enter(self):
        a = self.a
        if not hasattr(self, "default_new_label"):
            self.default_new_label = a.new_chat_btn.cget("text")
        if self.scope is None:
            self.scope = tk.StringVar(master=a.root, value='.')
            parent = a.test_entry.master
            ttk.Label(parent, text='Разрешённые пути:').grid(row=2, column=0, sticky=tk.W)
            a.project_scope_entry = ttk.Entry(parent, textvariable=self.scope, width=40)
            a.project_scope_entry.grid(row=2, column=1, columnspan=3, sticky=tk.EW)
            ttk.Label(parent, text='Точка — весь проект; чужие незакоммиченные файлы защищены.',
                      wraplength=700, style='Muted.TLabel').grid(row=3, column=0, columnspan=4, sticky=tk.W)
        if not hasattr(self, 'scope_widgets'):
            self.scope_widgets = [w for w in a.test_entry.master.winfo_children() if int(w.grid_info().get('row', -1)) in (2, 3)]
        for widget in self.scope_widgets:
            widget.grid()
        context = ('project_loop', None)
        previous = getattr(a, '_composer_context', None)
        if not hasattr(a, '_composer_drafts'):
            a._composer_drafts = {}
        if previous != context:
            if previous is not None:
                a._composer_drafts[previous] = a.input.get('1.0', 'end-1c')
            a.input.delete('1.0', tk.END)
            a.input.insert('1.0', a._composer_drafts.get(context, ''))
            a._composer_context = context
        a._sync_shell_from_mode('Project task', select_tab=False)
        a._sync_events_panel()
        a.safe_row.pack(fill=tk.X)
        a.safe_agent_row.pack_forget()
        a.queue_roles_label.configure(text='Руководитель — GPT в отдельном Chrome-чате. Исполнитель — Cursor Auto.')
        a.queue_roles_label.grid()
        a.left_list_label.configure(text='Проектные задачи')
        a.hint.configure(text='Подготовьте контекст, подтвердите один раз — до часа или 6 запусков Cursor.')
        a.new_chat_btn.configure(text='Новая задача')
        a.resume_btn.pack_forget()
        a._set_approve_enabled(False)
        self.refresh_choices()
        a._refresh_project_list()
        self.render()
        self.controls(a._busy)

    def leave(self):
        a = self.a
        if hasattr(self, 'default_new_label'):
            a.new_chat_btn.configure(text=self.default_new_label)
        a.queue_roles_label.configure(text=ux.QUEUE_ROLES_HINT)
        for widget in getattr(self, 'scope_widgets', []):
            widget.grid_remove()

    def refresh_choices(self):
        a = self.a
        previous = self.selected_pin()
        labels = [ux.PROJECT_CHAT_PLACEHOLDER]
        ids = [None]
        for chat in a.store.list_chats(key='Chrome GPT'):
            if chat.session_id and chat.session_id not in ids:
                labels.append(f'{chat.title} · /c/{chat.session_id}')
                ids.append(chat.session_id)
        a.project_chat_ids = ids
        a.project_chat_box.configure(values=labels)
        preferred = previous or a._chrome_verified_pin
        index = ids.index(preferred) if preferred in ids else 0
        a.project_chat_box.current(index)

    def selected_pin(self):
        a = self.a
        index = a.project_chat_box.current() if hasattr(a, 'project_chat_box') else -1
        ids = getattr(a, 'project_chat_ids', [])
        return ids[index] if 0 <= index < len(ids) else None

    def controls(self, busy):
        a = self.a
        if not a._is_project_mode() and not self.active():
            return
        for name in ('tasks_scenario_box','project_chat_box'):
            widget = getattr(a,name,None)
            if widget:
                widget.configure(state=tk.DISABLED if busy else 'readonly')
        for name in ('project_entry','test_entry','project_scope_entry'):
            widget = getattr(a,name,None)
            if widget:
                widget.configure(state=tk.DISABLED if busy else tk.NORMAL)
        a.send_btn.configure(text='Подготовить запуск',state=tk.DISABLED if busy else tk.NORMAL)
        a.input.configure(state=tk.DISABLED if busy else tk.NORMAL)

    def message(self, text):
        self.a.project_status_var.set(text)
        self.a.status_var.set(text)

    def prepare(self):
        a = self.a
        if a._busy or self.active() or a._chrome_connecting:
            return
        pin = self.selected_pin()
        if not pin or a._chrome_state != 'ready' or a._chrome_verified_pin != pin:
            self.message('Сначала подключите отдельный чат проекта на вкладке «Чат», затем выберите его здесь.')
            return
        op = a.store._data.get('chrome_operations',{}).get(pin,{})
        if op.get('state') in ('pending','uncertain'):
            self.message('Прежняя отправка не подтверждена. Проверьте браузер и отметьте результат в Настройках. Повтора не будет.')
            return
        goal = a.input.get('1.0','end-1c').strip()
        project, command = a.project_var.get().strip(), a.test_cmd_var.get().strip()
        error = validate_approved_test_cmd(command)
        if not project or not goal or error:
            self.message('Укажите проект, задачу и реальную команду проверки в «Параметрах проверки». ' + (error or ''))
            return
        raw_scope = self.scope.get().strip() if self.scope else '.'
        allowed = None if raw_scope in ('','.') else [x.strip() for x in raw_scope.split(',') if x.strip()]
        a._project_gen += 1
        generation = a._project_gen
        a._project_preparing = True
        a._set_busy(True)
        self.message('Готовлю контекст. Сообщения ещё не отправляются.')
        def worker():
            try:
                value = prepare_project(project, goal, pin, command, allowed_paths=allowed)
                a._ui_q.put(('project_preview',(generation,value,None)))
            except Exception as exc:
                a._ui_q.put(('project_preview',(generation,None,str(exc))))
        threading.Thread(target=worker,daemon=True).start()

    def preview_text(self, preview):
        omissions = '\n'.join(f'- {o.path}: {o.reason}' for o in preview.omissions) or 'Нет'
        return (f'Проект: {preview.project}\nЧат: /c/{preview.chrome_session_id}\nЗадача: {preview.goal}\n'
                f'Проверка: {preview.test_cmd}\nРазрешённые пути: {preview.allowed_paths}\n'
                f'Только чтение (чужой WIP): {preview.dirty_paths}\n'
                'После подтверждения: автоматические сообщения в ЭТОТ чат и изменения выбранного проекта.\n'
                'Не более 60 минут и 6 запусков Cursor. Без публикаций, push и merge.\n\n'
                f'Пропуски/сокращения:\n{omissions}\n\nТочный передаваемый контекст:\n{preview.payload}')

    def handle(self, kind, payload):
        a = self.a
        generation = payload[0]
        if generation != a._project_gen:
            return
        if kind == 'project_preview':
            if not a._project_preparing:
                return
            _, preview, error = payload
            a._project_preparing = False
            # Keep busy during the modal so a second Start cannot race approval.
            if error or preview.error or preview.secrets_detected:
                a._set_busy(False)
                self.message('Запуск остановлен: ' + (error or preview.error or 'контекст содержит секреты'))
                return
            approved = a._show_text_window('Проектная задача — контекст и разрешения',
                         self.preview_text(preview), confirm=True, approval_label='Подтвердить и запустить')
            if not approved or generation != a._project_gen:
                a._set_busy(False)
                self.message('Запуск отменён. Ничего не отправлено.')
                return
            a._stop_flag.clear()
            a._project_loop_active = True
            a._project_started_mono = time.monotonic()
            def phase(name, details):
                a._ui_q.put(('project_update',(generation,name,details)))
            self.a._project_runner = ProjectLoopRunner(a.project_store,a.providers['Chrome GPT'],a.providers['Cursor'],
                 session_store=a.store,should_stop=a._stop_flag.is_set,on_phase=phase)
            runner = a._project_runner
            self.message('Запуск подтверждён. GPT получает задачу.')
            self.tick(generation)
            def run():
                try:
                    result = runner.run(preview,approved=True)
                    a._ui_q.put(('project_done',(generation,result,None)))
                except Exception as exc:
                    a._ui_q.put(('project_done',(generation,None,str(exc))))
            threading.Thread(target=run,daemon=True).start()
        elif kind == 'project_update':
            if not a._project_loop_active:
                return
            _, name, details = payload
            a._project_phase_label = PHASES.get(name,name)
            self.tick_text()
            a._refresh_project_list()
        elif kind == 'project_done':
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
                self.message('Нужно решение: ' + error + '. Автоповтора нет.')
            else:
                label = PHASES.get(result.state,result.state)
                self.message(f'{label} · запусков Cursor: {result.executor_count}/6 · {result.reason or result.error or ""}')
                self.render(result)

    def tick(self, generation):
        if generation != self.a._project_gen or not self.a._project_loop_active:
            return
        self.tick_text()
        self.a.root.after(500,lambda:self.tick(generation))

    def tick_text(self):
        a=self.a
        seconds=int(time.monotonic()-(a._project_started_mono or time.monotonic()))
        current=a.project_store.get(a.project_store.active_id() or '')
        count=current.executor_count if current else 0
        self.message(f'{getattr(a,"_project_phase_label","Подготовка")} · Cursor {count}/6 · {seconds//60:02}:{seconds%60:02} / 60:00')

    def stop(self):
        a=self.a
        if a._project_preparing:
            a._project_gen+=1
            a._project_preparing=False
            a._set_busy(False)
            self.message('Подготовка отменена. Ничего не отправлено.')
        elif a._project_loop_active:
            a._stop_flag.set()
            if a._project_runner:
                a._project_runner.stop()
            self.message('Останавливаю текущую задачу. Повторных отправок не будет.')

    def open_selected(self):
        a=self.a
        selection=a.chats_list.curselection()
        if selection and int(selection[0]) < len(a._project_task_ids):
            record=a.project_store.get(a._project_task_ids[int(selection[0])])
            self.render(record)

    def render(self, record=None):
        a=self.a
        record=record or self.last
        if record is None:
            text='Выберите проект и отдельный проверенный чат GPT. Опишите задачу и команду проверки.\nПодготовить запуск → просмотр контекста → одно подтверждение.'
        else:
            text=(f'{PHASES.get(record.state,record.state)}\n{record.goal}\n{record.project}\n'
                  f'Cursor: {record.executor_count}/6\nПроверки: {record.last_checks_passed}\n'
                  f'{record.reason or record.error or ""}\n')
            artifact=a.project_store.read_artifact(record.id) or {}
            for report in artifact.get('reports',[]):
                text+=f'\n--- {report["kind"]} ---\n{report["text"]}\n'
        a.chat.configure(state=tk.NORMAL)
        a.chat.delete('1.0',tk.END)
        a.chat.insert('1.0',text)
        a.chat.configure(state=tk.DISABLED)

    def new_task(self):
        if not self.active():
            self.last=None
            self.a.input.delete('1.0',tk.END)
            self.render()
