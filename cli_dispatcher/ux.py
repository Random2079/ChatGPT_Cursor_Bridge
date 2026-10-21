"""Russian Tk layout for CLI Chat Dispatcher — tabs, labels, grid panels.

Backend modes stay on ``mode_var``: Single · Queue · Safe task · Relay test.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import scrolledtext, ttk
from typing import TYPE_CHECKING

from cli_dispatcher.model_prefs import list_codex_model_choices, list_cursor_model_choices
from cli_dispatcher.safe_task import MAX_STEPS_HARD_CAP

if TYPE_CHECKING:
    from cli_dispatcher.app import CliChatApp

# --- Chrome button labels (canonical; tests import these) ---
CHROME_BTN_SHOW = "Показать браузер"
CHROME_BTN_REFRESH = "Обновить список чатов"
CHROME_BTN_CONNECT = "Подключить выбранный чат"
CHROME_BTN_HIDE = "Скрыть"

TAB_TASKS = "tasks"
TAB_CHATS = "chats"
TAB_AGENTS = "agents"
TAB_DIAG = "diag"

TAB_TITLES = {
    TAB_TASKS: "Задачи",
    TAB_CHATS: "Чаты",
    TAB_AGENTS: "Агенты и подключения",
    TAB_DIAG: "Диагностика",
}

TASK_KIND_QUEUE = "Queue"
TASK_KIND_SAFE = "Safe task"

TASK_KIND_DISPLAY = {
    TASK_KIND_QUEUE: "Очередь",
    TASK_KIND_SAFE: "Одна задача",
}
TASK_KIND_FROM_DISPLAY = {v: k for k, v in TASK_KIND_DISPLAY.items()}

PRIMARY_LABEL = {
    "Queue": "Добавить задачу",
    "Safe task": "Подготовить план",
    "Single": "Отправить сообщение",
    "Relay test": "Запустить проверку",
}

BTN_APPROVE = "Подтвердить изменения"
BTN_DENY = "Отклонить"
BTN_STOP = "Стоп"

QUEUE_ROLES_HINT = (
    "Мозг — Codex: составляет план и проверяет результат. "
    "Помощник — Cursor: даёт замечания без редактирования. "
    "Патч применяет диспетчер после вашего подтверждения. Роли пока фиксированы."
)

BUDGET_HELP = (
    "Счётчики учитывают только попытки в отдельных чатах (не очередь и диагностику), "
    "не остаток лимита ChatGPT/Codex/Cursor и не денежный бюджет. "
    "Авто-эскалация дорогих моделей выключена по умолчанию."
)


@dataclass
class UxShell:
    notebook: ttk.Notebook
    tab_ids: dict[str, str]  # logical tab -> notebook tab id
    task_kind_var: tk.StringVar
    empty_state_var: tk.StringVar
    chrome_chat_list: tk.Listbox
    chrome_chat_ids: list[str]
    _last_tab: str


def normalize_task_kind(display_or_mode: str) -> str:
    if display_or_mode in TASK_KIND_FROM_DISPLAY:
        return TASK_KIND_FROM_DISPLAY[display_or_mode]
    if display_or_mode in (TASK_KIND_QUEUE, TASK_KIND_SAFE):
        return display_or_mode
    return TASK_KIND_QUEUE


def mode_for_tab(tab: str, task_kind: str) -> str:
    kind = normalize_task_kind(task_kind)
    if tab == TAB_TASKS:
        return kind
    if tab == TAB_CHATS:
        return "Single"
    if tab == TAB_DIAG:
        return "Relay test"
    return task_kind  # agents: keep current mode via callback


def tab_for_mode(mode: str) -> tuple[str, str]:
    """Return (notebook tab, task_kind)."""
    if mode == "Queue":
        return TAB_TASKS, TASK_KIND_QUEUE
    if mode == "Safe task":
        return TAB_TASKS, TASK_KIND_SAFE
    if mode == "Relay test":
        return TAB_DIAG, TASK_KIND_QUEUE
    return TAB_CHATS, TASK_KIND_QUEUE


def empty_state_text(mode: str) -> str:
    if mode == "Queue":
        return (
            "Очередь пуста или задачи ждут. Укажите проект, опишите задачу и нажмите "
            "«Добавить задачу». Слева — список задач и состояния."
        )
    if mode == "Safe task":
        return (
            "Одна задача с проверкой: опишите цель → «Подготовить план» → "
            "«Подтвердить изменения» или «Отклонить». Патч только в worktree."
        )
    if mode == "Relay test":
        return (
            "Диагностика: короткий обмен Codex ↔ Cursor (до 2 пересылок). "
            "Введите сообщение и «Запустить проверку»."
        )
    return (
        "Выберите провайдера (Codex / Cursor / Chrome GPT). "
        "Для Chrome GPT — вкладка «Агенты и подключения»."
    )


def chrome_setup_steps_text() -> str:
    return (
        f"Chrome GPT: 1) {CHROME_BTN_SHOW} → 2) чат /c/ в Bridge Chrome → "
        f"3) {CHROME_BTN_REFRESH} → выберите строку → 4) {CHROME_BTN_CONNECT} → "
        f"5) отправка во вкладке «Чаты»; {CHROME_BTN_HIDE} — по желанию"
    )


def build_dispatcher_ui(app: CliChatApp) -> UxShell:
    """Build notebook + shared body; attach widgets on ``app`` like legacy _build."""
    root = app.root

    header = ttk.Frame(root, padding=(8, 6, 8, 0))
    header.pack(fill=tk.X)
    ttk.Label(header, text="CLI Chat Dispatcher", font=("Segoe UI", 11, "bold")).pack(
        anchor=tk.W
    )

    app.current_task_var = tk.StringVar(master=root, value="Сейчас: задач нет. Начните с выбора проекта и описания задачи.")
    app.agent_activity_var = tk.StringVar(master=root, value="Агенты ещё не запускались; подключения не проверены.")
    ttk.Label(header, textvariable=app.current_task_var, wraplength=900).pack(anchor=tk.W, pady=(4, 0))
    ttk.Label(header, textvariable=app.agent_activity_var, wraplength=900, foreground="#335577").pack(anchor=tk.W)
    ttk.Label(header, textvariable=app.model_var, wraplength=900, foreground="#555").pack(anchor=tk.W)

    ttk.Label(header, textvariable=app.status_var, wraplength=900).pack(anchor=tk.W, pady=(2, 0))

    notebook = ttk.Notebook(root)
    notebook.pack(fill=tk.X, padx=8, pady=(4, 0))

    tab_tasks = ttk.Frame(notebook, padding=8)
    tab_chats = ttk.Frame(notebook, padding=8)
    tab_agents = ttk.Frame(notebook, padding=8)
    tab_diag = ttk.Frame(notebook, padding=8)

    pages = {TAB_TASKS: tab_tasks, TAB_CHATS: tab_chats,
             TAB_AGENTS: tab_agents, TAB_DIAG: tab_diag}
    for key, page in pages.items():
        notebook.add(page, text=TAB_TITLES[key])
    tab_ids = {key: str(page) for key, page in pages.items()}

    task_kind_var = tk.StringVar(value=TASK_KIND_DISPLAY[TASK_KIND_QUEUE])

    # --- Tasks tab (grid) ---
    tasks_panel = ttk.LabelFrame(tab_tasks, text="Режим задач", padding=6)
    tasks_panel.pack(fill=tk.X)
    tasks_panel.columnconfigure(1, weight=1)
    ttk.Label(tasks_panel, text="Тип:").grid(row=0, column=0, sticky=tk.W, pady=2)
    task_kind_box = ttk.Combobox(
        tasks_panel,
        textvariable=task_kind_var,
        values=tuple(TASK_KIND_DISPLAY.values()),
        state="readonly",
        width=18,
    )
    task_kind_box.grid(row=0, column=1, sticky=tk.W, padx=(6, 0), pady=2)
    app._task_kind_box = task_kind_box

    app.queue_roles_label = ttk.Label(
        tasks_panel,
        text=QUEUE_ROLES_HINT,
        wraplength=900,
        justify=tk.LEFT,
        foreground="#444",
    )
    app.queue_roles_label.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(6, 0))

    app.safe_row = ttk.Frame(tab_tasks, padding=(0, 8, 0, 0))
    app.safe_row.columnconfigure(1, weight=1)
    ttk.Label(app.safe_row, text="Проект:").grid(row=0, column=0, sticky=tk.W, pady=2)
    app.project_entry = ttk.Entry(app.safe_row, textvariable=app.project_var, width=48)
    app.project_entry.grid(row=0, column=1, sticky=tk.EW, padx=(6, 4), pady=2)
    app._bind_entry_clipboard(app.project_entry)
    ttk.Button(app.safe_row, text="Обзор…", command=app._browse_project).grid(
        row=0, column=2, padx=2, pady=2
    )
    ttk.Label(app.safe_row, text="Тесты:").grid(row=1, column=0, sticky=tk.W, pady=2)
    app.test_entry = ttk.Entry(app.safe_row, textvariable=app.test_cmd_var, width=32)
    app.test_entry.grid(row=1, column=1, sticky=tk.W, padx=(6, 0), pady=2)
    app._bind_entry_clipboard(app.test_entry)
    ttk.Label(app.safe_row, text="Макс. шагов:").grid(row=1, column=2, sticky=tk.W, padx=(8, 0))
    app.steps_entry = ttk.Entry(app.safe_row, textvariable=app.max_steps_var, width=5)
    app.steps_entry.grid(row=1, column=3, sticky=tk.W, padx=4, pady=2)
    app.queue_step_cap_label = ttk.Label(app.safe_row, text="5 (очередь)")
    app.queue_step_cap_label.grid(row=1, column=3, sticky=tk.W, padx=4)
    app._bind_entry_clipboard(app.steps_entry)
    app.safe_agent_row = ttk.Frame(tab_tasks)
    ttk.Label(app.safe_agent_row, text="Агент плана:").pack(side=tk.LEFT)
    app.safe_agent_box = ttk.Combobox(app.safe_agent_row, textvariable=app.provider_name,
                                     values=("Codex", "Cursor"), state="readonly", width=16)
    app.safe_agent_box.pack(side=tk.LEFT, padx=6)
    app.safe_agent_box.bind("<<ComboboxSelected>>", lambda _e: app._on_provider_change())
    app.safe_row.pack(fill=tk.X)

    # --- Chats tab ---
    chats_panel = ttk.Frame(tab_chats)
    chats_panel.columnconfigure(1, weight=1)
    chats_panel.pack(fill=tk.X)
    app.provider_label = ttk.Label(chats_panel, text="Провайдер:")
    app.provider_label.grid(row=0, column=0, sticky=tk.W, pady=2)
    app.provider_box = ttk.Combobox(
        chats_panel,
        textvariable=app.provider_name,
        values=list(app.providers.keys()),
        state="readonly",
        width=16,
    )
    app.provider_box.grid(row=0, column=1, sticky=tk.W, padx=(6, 12), pady=2)
    app.provider_box.bind("<<ComboboxSelected>>", lambda _e: app._on_provider_change())

    ttk.Label(chats_panel, text="Сессия:").grid(row=0, column=2, sticky=tk.W, pady=2)
    ttk.Entry(chats_panel, textvariable=app.session_var, width=24).grid(
        row=0, column=3, sticky=tk.W, padx=4, pady=2
    )
    ttk.Label(chats_panel, textvariable=app.model_var).grid(
        row=1, column=0, columnspan=4, sticky=tk.W, pady=(4, 0)
    )

    chat_toolbar = ttk.Frame(tab_chats)
    chat_toolbar.pack(fill=tk.X, pady=(8, 0))
    ttk.Button(chat_toolbar, text="Новый чат", command=app._new_chat).pack(side=tk.LEFT, padx=(0, 4))
    ttk.Button(chat_toolbar, text="Открыть чат", command=app._open_selected_chat).pack(
        side=tk.LEFT, padx=2
    )
    app.resume_btn = ttk.Button(
        chat_toolbar, text="Продолжить", command=app._manual_resume, state=tk.DISABLED
    )
    ttk.Button(chat_toolbar, text="Копировать лог", command=app._copy_log).pack(
        side=tk.LEFT, padx=4
    )
    ttk.Button(chat_toolbar, text="Папка логов", command=app._open_logs_folder).pack(
        side=tk.LEFT, padx=2
    )

    # --- Agents tab ---
    agents_outer = ttk.Frame(tab_agents)
    agents_outer.pack(fill=tk.BOTH, expand=True)

    models_frame = ttk.LabelFrame(agents_outer, text="Модели CLI", padding=6)
    models_frame.columnconfigure(1, weight=1)
    models_frame.pack(fill=tk.X, pady=(0, 8))
    ttk.Label(models_frame, text="Codex:").grid(row=0, column=0, sticky=tk.W, pady=2)
    app.codex_model_box = ttk.Combobox(
        models_frame,
        textvariable=app.codex_model_var,
        values=list_codex_model_choices(),
        width=28,
    )
    app.codex_model_box.grid(row=0, column=1, sticky=tk.W, padx=(6, 8), pady=2)
    for ev in ("<<ComboboxSelected>>", "<FocusOut>", "<Return>"):
        app.codex_model_box.bind(ev, lambda _e, p="Codex": app._on_model_pref(p))
    ttk.Label(models_frame, text="Cursor:").grid(row=1, column=0, sticky=tk.W, pady=2)
    app.cursor_model_box = ttk.Combobox(
        models_frame,
        textvariable=app.cursor_model_var,
        values=list_cursor_model_choices(refresh=False),
        width=32,
    )
    app.cursor_model_box.grid(row=1, column=1, sticky=tk.W, padx=(6, 8), pady=2)
    for ev in ("<<ComboboxSelected>>", "<FocusOut>", "<Return>"):
        app.cursor_model_box.bind(ev, lambda _e, p="Cursor": app._on_model_pref(p))
    ttk.Button(
        models_frame, text="Обновить список Cursor", command=app._refresh_cursor_models
    ).grid(row=1, column=2, padx=4, pady=2)
    ttk.Label(
        models_frame,
        text="Пустое поле: модель из настроек CLI. Здесь можно выбрать модель для следующих запросов.",
        foreground="#666",
    ).grid(row=2, column=0, columnspan=3, sticky=tk.W, pady=(4, 0))

    app.chrome_row = ttk.LabelFrame(agents_outer, text="Chrome GPT (Bridge, не личный Chrome)", padding=6)
    app.chrome_row.pack(fill=tk.X, pady=(0, 8))
    chrome_grid = ttk.Frame(app.chrome_row)
    chrome_grid.pack(fill=tk.X)
    chrome_grid.columnconfigure(0, weight=1)
    ttk.Button(chrome_grid, text=CHROME_BTN_SHOW, command=app._chrome_show_window).grid(
        row=0, column=0, sticky=tk.W, padx=(0, 4), pady=2
    )
    ttk.Button(chrome_grid, text=CHROME_BTN_REFRESH, command=app._chrome_refresh_chat_list).grid(
        row=0, column=1, sticky=tk.W, padx=4, pady=2
    )
    ttk.Button(chrome_grid, text=CHROME_BTN_CONNECT, command=app._chrome_connect_selected).grid(
        row=0, column=2, sticky=tk.W, padx=4, pady=2
    )
    ttk.Button(chrome_grid, text=CHROME_BTN_HIDE, command=app._chrome_hide_window).grid(
        row=0, column=3, sticky=tk.W, padx=4, pady=2
    )
    ttk.Label(chrome_grid, text="Закреплённый чат (URL / ID):").grid(row=1, column=0, sticky=tk.W, pady=2)
    app.chrome_pin_entry = ttk.Entry(chrome_grid, textvariable=app.chrome_pin_var, width=36)
    app.chrome_pin_entry.grid(row=1, column=1, columnspan=2, sticky=tk.EW, padx=(6, 4), pady=2)
    app._bind_entry_clipboard(app.chrome_pin_entry)
    ttk.Checkbutton(
        chrome_grid,
        text="Автосмена моделей (пока не используется)",
        state=tk.DISABLED,
        variable=app.escalate_var,
        command=app._on_escalate_toggle,
    ).grid(row=1, column=3, sticky=tk.W, pady=2)

    chrome_list_frame = ttk.Frame(app.chrome_row)
    chrome_list_frame.pack(fill=tk.X, pady=(6, 0))
    ttk.Label(
        chrome_list_frame,
        text="Обнаруженные чаты /c/ (★ bridge · ● test · ○ личное — не выбирается автоматически):",
    ).pack(anchor=tk.W)
    chrome_chat_list = tk.Listbox(
        chrome_list_frame, height=5, exportselection=False, font=("Consolas", 9)
    )
    chrome_chat_list.pack(fill=tk.X, pady=(4, 0))
    chrome_chat_ids: list[str] = []

    ttk.Label(
        app.chrome_row,
        textvariable=app.chrome_setup_var,
        foreground="#335577",
        wraplength=960,
        justify=tk.LEFT,
    ).pack(anchor=tk.W, pady=(6, 0))
    app.chrome_setup_var.set(chrome_setup_steps_text())

    budget_frame = ttk.LabelFrame(agents_outer, text="Учёт запросов", padding=6)
    budget_frame.pack(fill=tk.X)
    ttk.Label(budget_frame, textvariable=app.budget_var, foreground="#444").pack(anchor=tk.W)
    ttk.Label(budget_frame, text=BUDGET_HELP, wraplength=920, foreground="#666").pack(
        anchor=tk.W, pady=(4, 0)
    )

    # --- Diagnostics tab ---
    diag_panel = ttk.Frame(tab_diag)
    diag_panel.pack(fill=tk.X)
    diag_panel.columnconfigure(1, weight=1)
    ttk.Label(diag_panel, text="Старт с:").grid(row=0, column=0, sticky=tk.W, pady=2)
    app.relay_starter_box = ttk.Combobox(
        diag_panel,
        values=("Codex", "Cursor"),
        state="readonly",
        width=14,
    )
    app.relay_starter_box.grid(row=0, column=1, sticky=tk.W, padx=(6, 0), pady=2)
    app.relay_starter_box.set("Codex")
    app.relay_starter_box.bind(
        "<<ComboboxSelected>>", lambda _e: app._on_relay_starter_change()
    )
    ttk.Label(
        diag_panel,
        text="Relay test: Codex ↔ Cursor, read-only sandbox, без Chrome GPT в цепочке.",
        wraplength=900,
        foreground="#444",
    ).grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(6, 0))

    # --- Shared body ---
    body = ttk.Panedwindow(root, orient=tk.HORIZONTAL)
    body.pack(fill=tk.BOTH, expand=True, padx=8, pady=(4, 4))
    app._body = body

    left = ttk.Frame(body, padding=4)
    body.add(left, weight=1)
    app.left_list_label = ttk.Label(left, text="Очередь задач")
    app.left_list_label.pack(anchor=tk.W)
    app.chats_list = tk.Listbox(left, exportselection=False, font=("Segoe UI", 9), height=12)
    app.chats_list.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
    app.chats_list.bind("<Double-Button-1>", lambda _e: app._on_left_list_activate())
    ttk.Button(left, text="Открыть выбранное", command=app._on_left_list_activate).pack(side=tk.BOTTOM, fill=tk.X, pady=4, before=app.chats_list)

    right = ttk.Panedwindow(body, orient=tk.VERTICAL)
    body.add(right, weight=4)

    chat_frame = ttk.Frame(right)
    right.add(chat_frame, weight=3)
    app.chat = scrolledtext.ScrolledText(
        chat_frame,
        wrap=tk.WORD,
        state=tk.DISABLED,
        font=("Segoe UI", 10),
        padx=8,
        pady=8,
    )
    app.chat.pack(fill=tk.BOTH, expand=True)
    app.chat.tag_configure("user", foreground="#0b57d0")
    app.chat.tag_configure("assistant", foreground="#1a1a1a")
    app.chat.tag_configure("system", foreground="#666666", font=("Segoe UI", 9, "italic"))
    app.chat.tag_configure("error", foreground="#b00020")
    app.chat.tag_configure("relay", foreground="#5b21b6")
    app._bind_chat_clipboard(app.chat)

    ev_frame = ttk.Frame(right)
    right.add(ev_frame, weight=1)
    ttk.Label(ev_frame, text="Что делают агенты · подробные события").pack(anchor=tk.W)
    app.events = scrolledtext.ScrolledText(
        ev_frame,
        wrap=tk.WORD,
        state=tk.DISABLED,
        font=("Consolas", 9),
        height=8,
        padx=6,
        pady=4,
    )
    app.events.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
    app.events.tag_configure("error", foreground="#b00020")
    app.events.tag_configure("tool", foreground="#5b21b6")
    app.events.tag_configure("result", foreground="#0b57d0")
    app.events.tag_configure("session", foreground="#066")
    app.events.tag_configure("stage", foreground="#444")

    bottom = ttk.Frame(root, padding=8)
    bottom.pack(side=tk.BOTTOM, fill=tk.X, before=body)
    app._compose_panel = bottom

    empty_state_var = tk.StringVar(value=empty_state_text(normalize_task_kind(task_kind_var.get())))
    ttk.Label(bottom, textvariable=empty_state_var, foreground="#555", wraplength=1050).pack(
        anchor=tk.W, pady=(0, 6)
    )

    app.input = scrolledtext.ScrolledText(bottom, height=4, wrap=tk.WORD, font=("Segoe UI", 10))
    app.input.pack(fill=tk.X, pady=(0, 6))
    app.input.bind("<Control-Return>", lambda _e: app._send())
    app._bind_input_clipboard(app.input)

    btns = ttk.Frame(bottom)
    btns.pack(fill=tk.X)
    app.send_btn = ttk.Button(btns, text=PRIMARY_LABEL["Queue"], command=app._send)
    app.send_btn.pack(side=tk.LEFT)
    app.stop_btn = ttk.Button(btns, text=BTN_STOP, command=app._stop, state=tk.DISABLED)
    app.stop_btn.pack(side=tk.LEFT, padx=6)

    approve_frame = ttk.LabelFrame(btns, text="Запрос на изменения", padding=(6, 2))
    approve_frame.pack(side=tk.LEFT, padx=(12, 0))
    app.approve_btn = ttk.Button(
        approve_frame, text=BTN_APPROVE, command=app._approve_clicked, state=tk.DISABLED
    )
    app.approve_btn.pack(side=tk.LEFT, padx=(0, 4))
    app.deny_btn = ttk.Button(
        approve_frame, text=BTN_DENY, command=app._deny_clicked, state=tk.DISABLED
    )
    app.deny_btn.pack(side=tk.LEFT)

    # Always available in Queue as well as Chats (never resend a failed task).
    app.resume_btn = ttk.Button(btns, text="Продолжить очередь", command=app._manual_resume,
                                state=tk.DISABLED)
    app.resume_btn.pack(side=tk.LEFT, padx=8)
    ttk.Button(btns, text="Папка отчётов", command=app._open_logs_folder).pack(side=tk.RIGHT)
    app.approval_frame = approve_frame
    app.approval_hint = ttk.Label(bottom, text="", foreground="#704700", wraplength=900)
    app.approval_hint.pack(anchor=tk.W, pady=(4, 0))
    ttk.Label(bottom, textvariable=app.status_var, wraplength=900).pack(anchor=tk.W, pady=4)

    app.hint = ttk.Label(bottom, text="", foreground="#666", wraplength=1050)
    app.hint.pack(anchor=tk.W, pady=(6, 0))

    app._shell_pages = pages
    app._selected_page = TAB_TASKS
    shell = UxShell(
        notebook=notebook,
        tab_ids=tab_ids,
        task_kind_var=task_kind_var,
        empty_state_var=empty_state_var,
        chrome_chat_list=chrome_chat_list,
        chrome_chat_ids=chrome_chat_ids,
        _last_tab=TAB_TASKS,
    )
    app._ux = shell

    def on_task_kind(_e=None) -> None:
        app._apply_mode_from_shell()

    task_kind_box.bind("<<ComboboxSelected>>", on_task_kind)

    def on_tab_changed(_e=None) -> None:
        app._on_shell_tab_changed()

    notebook.bind("<<NotebookTabChanged>>", on_tab_changed)

    return shell


def sync_primary_button(app: CliChatApp) -> None:
    mode = app.mode_var.get()
    app.send_btn.configure(text=PRIMARY_LABEL.get(mode, "Отправить"))
    if hasattr(app, "_ux"):
        app._ux.empty_state_var.set(empty_state_text(mode))


def set_notebook_busy(shell: UxShell, busy: bool) -> None:
    state = "disabled" if busy else "normal"
    for tid in shell.notebook.tabs():
        shell.notebook.tab(tid, state=state)


def select_tab(shell: UxShell, tab: str) -> None:
    tid = shell.tab_ids.get(tab)
    if tid:
        shell.notebook.select(tid)
