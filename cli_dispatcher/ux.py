"""Russian Tk layout for CLI Chat Dispatcher — tabs, labels, grid panels.

Backend modes stay on ``mode_var``:
Single · Queue · Safe task · Relay test · Project task.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import scrolledtext, ttk
from typing import TYPE_CHECKING

from cli_dispatcher.model_prefs import list_codex_model_choices, list_cursor_model_choices

if TYPE_CHECKING:
    from cli_dispatcher.app import CliChatApp

# --- Theme (light desktop tool) ---
THEME_BG = "#f3f6fa"
THEME_FG = "#172033"
THEME_MUTED = "#5a6578"
THEME_ACCENT = "#0b57d0"
THEME_ACCENT_HOVER = "#0842a0"
THEME_PANEL = "#ffffff"
THEME_BORDER = "#d8dee8"
THEME_DANGER = "#b42318"
THEME_DANGER_HOVER = "#8f1c13"
THEME_FONT = ("Segoe UI", 10)
THEME_FONT_HEAD = ("Segoe UI", 11, "bold")
THEME_FONT_MONO = ("Consolas", 9)

PAD_S = 8
PAD_M = 12
PAD_L = 16

# --- Chrome button labels (canonical; tests import these) ---
CHROME_BTN_SHOW = "Показать браузер"
CHROME_BTN_REFRESH = "Обновить список чатов"
CHROME_BTN_CONNECT = "Подключиться"
CHROME_BTN_CONNECT_SELECTED = "Подключить выбранный чат"
CHROME_BTN_HIDE = "Скрыть"

# Sequential ChatGPT connect flow shown on the Chats tab (no fake %).
CHROME_FLOW_STEPS = (
    (1, "Подготовка браузера / список из боковой панели"),
    (2, "Выбор конкретного разговора"),
    (3, "Открытие выбранного чата и проверка"),
    (4, "Подключено — можно отправлять"),
)

TAB_TASKS = "tasks"
TAB_CHATS = "chats"
TAB_SETTINGS = "settings"
# Legacy keys used in handlers/tests — map to settings notebook page.
TAB_AGENTS = TAB_SETTINGS
TAB_DIAG = TAB_SETTINGS

TAB_TITLES = {
    TAB_CHATS: "Чат",
    TAB_TASKS: "Мои проекты",
    TAB_SETTINGS: "Настройки",
}

AGENT_DISPLAY_TO_KEY = {
    "ChatGPT (браузер)": "Chrome GPT",
    "Cursor": "Cursor",
    "Codex": "Codex",
}
AGENT_KEY_TO_DISPLAY = {v: k for k, v in AGENT_DISPLAY_TO_KEY.items()}
AGENT_CHOICES_DISPLAY = tuple(AGENT_DISPLAY_TO_KEY.keys())

SCENARIO_HINT = {
    TAB_CHATS: "Сообщение одному агенту: ответ справа, локальная история слева.",
    TAB_TASKS: (
        "Мои проекты: выберите папку и проект, подключите GPT один раз, "
        "затем цель → подготовка → подтверждение. Очередь — legacy-сценарий."
    ),
}

TASK_KIND_QUEUE = "Queue"
TASK_KIND_SAFE = "Safe task"
TASK_KIND_PROJECT = "Project task"

TASK_KIND_DISPLAY = {
    TASK_KIND_QUEUE: "Очередь",
    TASK_KIND_SAFE: "Одна задача",
    TASK_KIND_PROJECT: "Проектная задача",
}
TASK_KIND_FROM_DISPLAY = {v: k for k, v in TASK_KIND_DISPLAY.items()}

# Visible on Tasks page (Safe stays under Settings → additional modes).
TASKS_PAGE_SCENARIO_DISPLAY = {
    TASK_KIND_PROJECT: "Проектная задача",
    TASK_KIND_QUEUE: "Очередь",
}
SETTINGS_EXTRA_KIND_DISPLAY = {
    TASK_KIND_QUEUE: "Очередь",
    TASK_KIND_SAFE: "Одна задача",
}

PRIMARY_LABEL = {
    "Queue": "Добавить задачу",
    "Safe task": "Подготовить план",
    "Project task": "Подготовить запуск",
    "Single": "Отправить",
    "Relay test": "Запустить проверку",
}

PROJECT_CHAT_PLACEHOLDER = "Подключите отдельный проектный чат на вкладке «Чат»"

BTN_APPROVE = "Подтвердить изменения"
BTN_DENY = "Отклонить"
BTN_STOP = "Стоп"
BTN_COPY = "Копировать"

QUEUE_ROLES_HINT = (
    "Мозг — Codex (план и проверка), помощник — Cursor (замечания). "
    "Патч только после «Подтвердить изменения»."
)

BUDGET_HELP = (
    "Счётчики — только попытки в отдельных чатах (не очередь и не диагностика). "
    "Не лимит ChatGPT/Codex/Cursor и не денежный бюджет. "
    "Авто-эскалация дорогих моделей выключена."
)

MODELS_HINT = (
    "Пустое поле — модель из настроек CLI. Выбор здесь влияет на следующие запросы."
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


def apply_theme(root: tk.Misc) -> ttk.Style:
    """Central light theme: clam + Segoe UI 10, primary/danger button styles."""
    root.configure(bg=THEME_BG)
    root.option_add("*Font", f"{{{THEME_FONT[0]}}} {THEME_FONT[1]}")
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", background=THEME_BG, foreground=THEME_FG, font=THEME_FONT)
    style.configure("TFrame", background=THEME_BG)
    style.configure("Card.TFrame", background=THEME_PANEL)
    style.configure(
        "TLabel",
        background=THEME_BG,
        foreground=THEME_FG,
        font=THEME_FONT,
    )
    style.configure(
        "Muted.TLabel",
        background=THEME_BG,
        foreground=THEME_MUTED,
        font=THEME_FONT,
    )
    style.configure(
        "Header.TLabel",
        background=THEME_BG,
        foreground=THEME_FG,
        font=THEME_FONT_HEAD,
    )
    style.configure(
        "TLabelframe",
        background=THEME_BG,
        foreground=THEME_MUTED,
        bordercolor=THEME_BORDER,
        relief="solid",
    )
    style.configure(
        "TLabelframe.Label",
        background=THEME_BG,
        foreground=THEME_MUTED,
        font=("Segoe UI", 9, "bold"),
    )
    style.configure(
        "TNotebook",
        background=THEME_BG,
        borderwidth=0,
        tabmargins=(2, 4, 2, 0),
    )
    style.configure(
        "TNotebook.Tab",
        background=THEME_PANEL,
        foreground=THEME_MUTED,
        padding=(12, 6),
        font=THEME_FONT,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", THEME_PANEL), ("active", THEME_BG)],
        foreground=[("selected", THEME_FG), ("active", THEME_FG)],
    )
    style.configure(
        "TEntry",
        fieldbackground=THEME_PANEL,
        foreground=THEME_FG,
        bordercolor=THEME_BORDER,
        lightcolor=THEME_BORDER,
        darkcolor=THEME_BORDER,
        padding=4,
    )
    style.configure(
        "Readonly.TEntry",
        fieldbackground="#eef1f6",
        foreground=THEME_FG,
        bordercolor=THEME_BORDER,
        padding=4,
    )
    style.configure(
        "TCombobox",
        fieldbackground=THEME_PANEL,
        foreground=THEME_FG,
        bordercolor=THEME_BORDER,
        arrowsize=14,
        padding=4,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", "#eef1f6")],
        foreground=[("readonly", THEME_FG)],
    )

    style.configure(
        "Secondary.TButton",
        background=THEME_PANEL,
        foreground=THEME_FG,
        bordercolor=THEME_BORDER,
        focusthickness=1,
        padding=(10, 5),
        font=THEME_FONT,
    )
    style.map(
        "Secondary.TButton",
        background=[("active", "#e8ecf2"), ("pressed", "#dde3ec")],
        foreground=[("disabled", THEME_MUTED)],
    )
    style.configure(
        "Primary.TButton",
        background=THEME_ACCENT,
        foreground="#ffffff",
        bordercolor=THEME_ACCENT,
        focusthickness=1,
        padding=(14, 6),
        font=("Segoe UI", 10, "bold"),
    )
    style.map(
        "Primary.TButton",
        background=[("active", THEME_ACCENT_HOVER), ("pressed", THEME_ACCENT_HOVER)],
        foreground=[("disabled", "#c8d4e8")],
    )
    style.configure(
        "Danger.TButton",
        background=THEME_DANGER,
        foreground="#ffffff",
        bordercolor=THEME_DANGER,
        padding=(10, 5),
        font=THEME_FONT,
    )
    style.map(
        "Danger.TButton",
        background=[("disabled", "#e8ecf2"), ("pressed", THEME_DANGER_HOVER), ("active", THEME_DANGER_HOVER)],
        foreground=[("disabled", THEME_MUTED)],
    )
    style.configure(
        "TCheckbutton",
        background=THEME_BG,
        foreground=THEME_FG,
        font=THEME_FONT,
    )
    style.configure("TPanedwindow", background=THEME_BORDER)
    style.configure("Sash", sashthickness=6, background=THEME_BORDER)
    return style


def copy_text_to_clipboard(root: tk.Misc, text: str) -> None:
    root.clipboard_clear()
    root.clipboard_append(text)


def copy_stringvar_to_clipboard(root: tk.Misc, var: tk.StringVar) -> None:
    copy_text_to_clipboard(root, var.get())


def _readonly_entry_row(
    parent: ttk.Frame,
    row: int,
    label: str,
    textvariable: tk.StringVar,
    root: tk.Misc,
    *,
    width: int = 28,
    column: int = 0,
    colspan_label: int = 1,
) -> ttk.Entry:
    ttk.Label(parent, text=label).grid(
        row=row, column=column, sticky=tk.W, pady=2, padx=(0, PAD_S)
    )
    cell = ttk.Frame(parent)
    cell.grid(row=row, column=column + 1, sticky=tk.EW, pady=2)
    cell.columnconfigure(0, weight=1)
    entry = ttk.Entry(
        cell, textvariable=textvariable, width=width, state="readonly", style="Readonly.TEntry"
    )
    entry.grid(row=0, column=0, sticky=tk.EW)
    ttk.Button(
        cell,
        text=BTN_COPY,
        style="Secondary.TButton",
        command=lambda: copy_stringvar_to_clipboard(root, textvariable),
    ).grid(row=0, column=1, padx=(PAD_S, 0))
    return entry


def _collapsible_section(
    parent: ttk.Frame,
    title: str,
    *,
    open_default: bool = False,
) -> tuple[ttk.Frame, tk.BooleanVar]:
    """Return (body frame, open var). Toggle via checkbutton in parent."""
    shell = ttk.Frame(parent)
    shell.pack(fill=tk.X, pady=(PAD_S, 0))
    open_var = tk.BooleanVar(value=open_default)
    body = ttk.Frame(shell, padding=(PAD_M, PAD_S, 0, 0))

    def _sync() -> None:
        if open_var.get():
            body.pack(fill=tk.X)
        else:
            body.pack_forget()
        shell.event_generate("<<SectionResized>>", when="tail")

    ttk.Checkbutton(
        shell,
        text=title,
        variable=open_var,
        command=_sync,
    ).pack(anchor=tk.W)
    if open_default:
        body.pack(fill=tk.X)
    return body, open_var


def normalize_task_kind(display_or_mode: str) -> str:
    if display_or_mode in TASK_KIND_FROM_DISPLAY:
        return TASK_KIND_FROM_DISPLAY[display_or_mode]
    if display_or_mode in (TASK_KIND_QUEUE, TASK_KIND_SAFE, TASK_KIND_PROJECT):
        return display_or_mode
    return TASK_KIND_QUEUE


def mode_for_tab(tab: str, task_kind: str) -> str:
    kind = normalize_task_kind(task_kind)
    if tab == TAB_TASKS:
        if kind == TASK_KIND_PROJECT:
            return TASK_KIND_PROJECT
        # Safe is Settings-only; Tasks page stays Queue unless Project selected.
        return TASK_KIND_QUEUE
    if tab == TAB_CHATS:
        return "Single"
    return kind  # settings: keep or switch via extra controls


def tab_for_mode(mode: str) -> tuple[str, str]:
    """Return (notebook tab, task_kind)."""
    if mode == "Queue":
        return TAB_TASKS, TASK_KIND_QUEUE
    if mode == "Project task":
        return TAB_TASKS, TASK_KIND_PROJECT
    if mode == "Safe task":
        return TAB_SETTINGS, TASK_KIND_SAFE
    if mode == "Relay test":
        return TAB_SETTINGS, TASK_KIND_QUEUE
    return TAB_CHATS, TASK_KIND_QUEUE


def sync_agent_display_from_key(app: CliChatApp) -> None:
    if not hasattr(app, "agent_display_var"):
        return
    app.agent_display_var.set(
        AGENT_KEY_TO_DISPLAY.get(app.provider_name.get(), AGENT_CHOICES_DISPLAY[2])
    )


def empty_state_text(mode: str) -> str:
    if mode == "Queue":
        return "Укажите проект, опишите задачу внизу и нажмите «Добавить задачу»."
    if mode == "Project task":
        return (
            "Выберите проект и проверенный Chrome-чат проекта, укажите цель и команду проверки, "
            "затем «Подготовить запуск». Сообщения уйдут только после подтверждения превью."
        )
    if mode == "Safe task":
        return "В «Настройках» выберите «Одна задача», задайте проект и нажмите «Подготовить план»."
    if mode == "Relay test":
        return "В «Настройках» — Relay test: короткий обмен Codex ↔ Cursor (до 2 пересылок)."
    return "Выберите агента, при необходимости нажмите «Подключиться», затем отправьте сообщение."


def chrome_setup_steps_text() -> str:
    return (
        "Последовательность: «Подключиться» → список из боковой панели ChatGPT → "
        "выбор разговора → открытие только выбранного → проверка → «Отправить». "
        "При обнаружении списка чужие чаты не открываются и сообщения не читаются. "
        "Новый чат — в «Настройках». Сообщения при подключении не отправляются."
    )


def chrome_flow_progress(step: int, *, waiting_user: bool = False, busy: bool = False) -> str:
    """Visible current + next step for the Chats primary path."""
    names = {n: label for n, label in CHROME_FLOW_STEPS}
    step = max(1, min(int(step or 1), 4))
    current = names[step]
    nxt = names.get(step + 1, "")
    if busy:
        phase = f"Сейчас: {current} (выполняется)"
    elif waiting_user:
        phase = f"Сейчас: {current} (ждём вас)"
    else:
        phase = f"Сейчас: {current}"
    return f"{phase} · Далее: {nxt}" if nxt else phase


def on_agent_display_selected(app: CliChatApp) -> None:
    if (
        getattr(app, "_busy", False)
        or getattr(app, "_chrome_connecting", False)
        or getattr(app, "_chrome_picking", False)
    ):
        sync_agent_display_from_key(app)
        return
    key = AGENT_DISPLAY_TO_KEY.get(app.agent_display_var.get())
    if key and key != app.provider_name.get():
        app.provider_name.set(key)
        app._on_provider_change()


def build_dispatcher_ui(app: CliChatApp) -> UxShell:
    """Build notebook + shared body; attach widgets on ``app`` like legacy _build."""
    root = app.root
    apply_theme(root)
    root.bind("<<SectionResized>>", lambda _e: root.after_idle(
        lambda: app._layout_shell_page(app._shell_tab_key())), add="+")

    header = ttk.Frame(root, padding=(PAD_S, PAD_S, PAD_S, 0))
    header.pack(fill=tk.X)
    ttk.Label(header, text="CLI Chat Dispatcher", style="Header.TLabel").pack(anchor=tk.W)
    status_row = ttk.Frame(header)
    status_row.pack(fill=tk.X, pady=(PAD_S, 0))
    status_row.columnconfigure(1, weight=1)
    ttk.Label(status_row, text="Статус:", style="Muted.TLabel", width=10).grid(
        row=0, column=0, sticky=tk.W
    )
    ttk.Label(status_row, textvariable=app.status_var, wraplength=860).grid(
        row=0, column=1, sticky=tk.W
    )
    # Hidden from main UI; diagnostics copy still includes these fields.
    app.current_task_var = tk.StringVar(master=root, value="")
    app.agent_activity_var = tk.StringVar(master=root, value="")

    notebook = ttk.Notebook(root)
    notebook.pack(fill=tk.X, padx=PAD_S, pady=(PAD_S, 0))

    tab_tasks = ttk.Frame(notebook, padding=PAD_S)
    tab_chats = ttk.Frame(notebook, padding=PAD_S)
    tab_settings = ttk.Frame(notebook, padding=PAD_S)

    pages = {
        TAB_CHATS: tab_chats,
        TAB_TASKS: tab_tasks,
        TAB_SETTINGS: tab_settings,
    }
    for key, page in pages.items():
        notebook.add(page, text=TAB_TITLES[key])
    tab_ids = {key: str(page) for key, page in pages.items()}

    task_kind_var = tk.StringVar(value=TASK_KIND_DISPLAY[TASK_KIND_QUEUE])

    app.scenario_hint_var = tk.StringVar(value=SCENARIO_HINT[TAB_CHATS])

    # --- Tasks tab ---
    tasks_panel = ttk.Frame(tab_tasks)
    tasks_panel.pack(fill=tk.X)
    tasks_panel.columnconfigure(1, weight=1)
    ttk.Label(
        tasks_panel,
        textvariable=app.scenario_hint_var,
        wraplength=880,
        justify=tk.LEFT,
        style="Muted.TLabel",
    ).grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, PAD_S))

    ttk.Label(tasks_panel, text="Сценарий:").grid(row=1, column=0, sticky=tk.W, pady=2)
    app.tasks_scenario_box = ttk.Combobox(
        tasks_panel,
        textvariable=task_kind_var,
        values=tuple(TASKS_PAGE_SCENARIO_DISPLAY.values()),
        state="readonly",
        width=22,
    )
    app.tasks_scenario_box.grid(row=1, column=1, sticky=tk.W, padx=(PAD_S, 0), pady=2)

    app.queue_roles_label = ttk.Label(
        tasks_panel,
        text=QUEUE_ROLES_HINT,
        wraplength=880,
        justify=tk.LEFT,
        style="Muted.TLabel",
    )
    app.queue_roles_label.grid(row=2, column=0, columnspan=3, sticky=tk.W, pady=(0, PAD_S))

    app.safe_row = ttk.Frame(tab_tasks, padding=(0, PAD_S, 0, 0))
    app.safe_row.columnconfigure(1, weight=1)
    ttk.Label(app.safe_row, text="Проект:").grid(row=0, column=0, sticky=tk.W, pady=2)
    app.project_entry = ttk.Entry(app.safe_row, textvariable=app.project_var, width=48)
    app.project_entry.grid(row=0, column=1, sticky=tk.EW, padx=(PAD_S, 4), pady=2)
    app._bind_entry_clipboard(app.project_entry)
    ttk.Button(
        app.safe_row,
        text="Обзор…",
        style="Secondary.TButton",
        command=app._browse_project,
    ).grid(row=0, column=2, padx=2, pady=2)

    app.project_chat_row = ttk.Frame(app.safe_row)
    app.project_chat_row.columnconfigure(1, weight=1)
    ttk.Label(app.project_chat_row, text="Чат проекта:").grid(row=0, column=0, sticky=tk.W, pady=2)
    app.project_chat_var = tk.StringVar(master=root, value=PROJECT_CHAT_PLACEHOLDER)
    app.project_chat_box = ttk.Combobox(
        app.project_chat_row,
        textvariable=app.project_chat_var,
        values=(PROJECT_CHAT_PLACEHOLDER,),
        state="readonly",
        width=56,
    )
    app.project_chat_box.grid(row=0, column=1, sticky=tk.EW, padx=(PAD_S, 0), pady=2)
    app.project_chat_ids: list[str | None] = [None]
    app.project_chat_hint = ttk.Label(
        app.project_chat_row,
        text="Нужен отдельный проверенный Chrome-чат (вкладка «Чат»). Личный чат не выбирается сам.",
        wraplength=780,
        style="Muted.TLabel",
        justify=tk.LEFT,
    )
    app.project_chat_hint.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(2, 0))
    # Shown only in Project task mode (see app._on_mode_change).

    app.project_status_var = tk.StringVar(master=root, value="")
    app.project_status_label = ttk.Label(
        app.safe_row,
        textvariable=app.project_status_var,
        wraplength=880,
        style="Muted.TLabel",
        justify=tk.LEFT,
    )

    details_host = ttk.Frame(app.safe_row)
    details_host.grid(row=3, column=0, columnspan=4, sticky=tk.EW)
    task_options, app._task_options_open = _collapsible_section(
        details_host, "Параметры проверки", open_default=False
    )
    ttk.Label(task_options, text="Команда проверки:").grid(row=1, column=0, sticky=tk.W, pady=2)
    app.test_entry = ttk.Entry(task_options, textvariable=app.test_cmd_var, width=32)
    app.test_entry.grid(row=1, column=1, sticky=tk.W, padx=(PAD_S, 0), pady=2)
    app._bind_entry_clipboard(app.test_entry)
    ttk.Label(task_options, text="Макс. шагов:").grid(row=1, column=2, sticky=tk.W, padx=(PAD_S, 0))
    app.steps_entry = ttk.Entry(task_options, textvariable=app.max_steps_var, width=5)
    app.steps_entry.grid(row=1, column=3, sticky=tk.W, padx=4, pady=2)
    app.queue_step_cap_label = ttk.Label(task_options, text="5 (очередь)")
    app.queue_step_cap_label.grid(row=1, column=3, sticky=tk.W, padx=4)
    app._bind_entry_clipboard(app.steps_entry)
    app.safe_row.pack(fill=tk.X)

    # --- Chats tab ---
    chats_panel = ttk.Frame(tab_chats)
    chats_panel.columnconfigure(1, weight=1)
    chats_panel.pack(fill=tk.X)
    ttk.Label(
        chats_panel,
        textvariable=app.scenario_hint_var,
        wraplength=880,
        style="Muted.TLabel",
        justify=tk.LEFT,
    ).grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, PAD_S))
    app.provider_label = ttk.Label(chats_panel, text="Агент:")
    app.provider_label.grid(row=1, column=0, sticky=tk.W, pady=2)
    app.agent_display_var = tk.StringVar(
        value=AGENT_KEY_TO_DISPLAY.get(app.provider_name.get(), AGENT_CHOICES_DISPLAY[2])
    )
    app.provider_box = ttk.Combobox(
        chats_panel,
        textvariable=app.agent_display_var,
        values=AGENT_CHOICES_DISPLAY,
        state="readonly",
        width=22,
    )
    app.provider_box.grid(row=1, column=1, sticky=tk.W, padx=(PAD_S, PAD_M), pady=2)
    app.provider_box.bind("<<ComboboxSelected>>", lambda _e: on_agent_display_selected(app))
    app.cli_status_var = tk.StringVar(master=root, value="")
    ttk.Label(
        chats_panel,
        textvariable=app.cli_status_var,
        style="Muted.TLabel",
        wraplength=640,
    ).grid(row=2, column=0, columnspan=3, sticky=tk.W)

    app.selected_chat_var = tk.StringVar(master=root, value="Чат не выбран")
    app.chrome_selected_var = tk.StringVar(master=root, value="ChatGPT · чат не выбран")
    app.chrome_connection_var = tk.StringVar(master=root, value="Не подключено")
    app.chrome_progress_var = tk.StringVar(
        master=root, value=chrome_flow_progress(1, waiting_user=True)
    )
    app.chrome_chat_status = ttk.Label(
        tab_chats, textvariable=app.chrome_connection_var, wraplength=720, style="Muted.TLabel"
    )
    app.chrome_chat_status.pack(anchor=tk.W, pady=(PAD_S, 0))
    app.chrome_progress_label = ttk.Label(
        tab_chats, textvariable=app.chrome_progress_var, wraplength=720, style="Muted.TLabel"
    )
    app.chrome_progress_label.pack(anchor=tk.W, pady=(2, 0))

    app.chrome_picker = ttk.Frame(tab_chats)
    app.chrome_picker_title_var = tk.StringVar(
        master=root, value="Разговоры ChatGPT (боковая панель):"
    )
    ttk.Label(app.chrome_picker, textvariable=app.chrome_picker_title_var).pack(anchor=tk.W)
    chrome_chat_list = tk.Listbox(
        app.chrome_picker,
        # Compact so Connect Selected stays on-screen at 960×620 with long errors.
        height=4,
        exportselection=False,
        font=THEME_FONT_MONO,
        bg=THEME_PANEL,
        fg=THEME_FG,
        selectbackground=THEME_ACCENT,
        selectforeground="#ffffff",
    )
    chrome_chat_list.pack(fill=tk.X, pady=4)
    chrome_chat_list.bind("<<ListboxSelect>>", lambda _e: app._on_chrome_list_select())
    chrome_chat_list.bind("<Double-Button-1>", lambda _e: app._chrome_connect_selected())
    chrome_chat_ids: list[str] = []
    picker_tools = ttk.Frame(app.chrome_picker)
    picker_tools.pack(fill=tk.X)
    ttk.Button(
        picker_tools, text=CHROME_BTN_REFRESH, command=app._chrome_refresh_chat_list
    ).pack(side=tk.LEFT)

    chat_toolbar = ttk.Frame(tab_chats)
    chat_toolbar.pack(fill=tk.X, pady=(PAD_S, 0))
    manage_row, _manage_open = _collapsible_section(
        tab_chats, "История и логи (локально)", open_default=False
    )
    app.new_chat_btn = ttk.Button(chat_toolbar, text="Новый чат", command=app._new_chat)
    app.new_chat_btn.pack(side=tk.LEFT)
    app.change_chrome_btn = ttk.Button(
        chat_toolbar, text="Сменить чат ChatGPT…", command=app._chrome_choose_chat
    )
    for label, action in (("Переименовать", "rename"), ("В архив", "archive"), ("Вернуть", "restore")):
        ttk.Button(
            manage_row, text=label, command=lambda a=action: app._manage_local_chat(a)
        ).pack(side=tk.LEFT, padx=4)
    ttk.Checkbutton(
        manage_row,
        text="Показать архив",
        variable=app.show_archived_var,
        command=app._refresh_chats_list,
    ).pack(side=tk.LEFT, padx=4)
    ttk.Button(manage_row, text="Копировать лог", command=app._copy_log).pack(side=tk.LEFT, padx=4)
    ttk.Button(manage_row, text="Папка логов", command=app._open_logs_folder).pack(side=tk.LEFT, padx=4)

    # --- Settings tab ---
    settings_outer = ttk.Frame(tab_settings)
    settings_outer.pack(fill=tk.BOTH, expand=True)

    extra_modes, _em_open = _collapsible_section(
        settings_outer, "Дополнительные режимы (Relay test, одна задача)", open_default=False
    )
    extra_modes.columnconfigure(1, weight=1)
    ttk.Label(extra_modes, text="Тип задачи:").grid(row=0, column=0, sticky=tk.W, pady=2)
    task_kind_box = ttk.Combobox(
        extra_modes,
        textvariable=task_kind_var,
        values=tuple(SETTINGS_EXTRA_KIND_DISPLAY.values()),
        state="readonly",
        width=18,
    )
    task_kind_box.grid(row=0, column=1, sticky=tk.W, padx=(PAD_S, 0), pady=2)
    app._task_kind_box = task_kind_box
    ttk.Label(
        extra_modes,
        text="Relay test — короткий обмен Codex ↔ Cursor без Chrome.",
        wraplength=720,
        style="Muted.TLabel",
        justify=tk.LEFT,
    ).grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(PAD_S, 0))

    diag_panel = ttk.Frame(extra_modes)
    diag_panel.grid(row=2, column=0, columnspan=2, sticky=tk.EW, pady=(PAD_S, 0))
    ttk.Label(diag_panel, text="Relay — старт с:").pack(side=tk.LEFT)
    app.relay_starter_box = ttk.Combobox(
        diag_panel,
        values=("Codex", "Cursor"),
        state="readonly",
        width=14,
    )
    app.relay_starter_box.pack(side=tk.LEFT, padx=PAD_S)
    app.relay_starter_box.set("Codex")
    app.relay_starter_box.bind("<<ComboboxSelected>>", lambda _e: app._on_relay_starter_change())

    safe_agent_host = ttk.Frame(extra_modes)
    safe_agent_host.grid(row=3, column=0, columnspan=2, sticky=tk.EW)
    app.safe_agent_row = ttk.Frame(safe_agent_host)
    ttk.Label(app.safe_agent_row, text="Агент плана (одна задача):").pack(side=tk.LEFT)
    app.safe_agent_box = ttk.Combobox(
        app.safe_agent_row,
        textvariable=app.provider_name,
        values=("Codex", "Cursor"),
        state="readonly",
        width=16,
    )
    app.safe_agent_box.pack(side=tk.LEFT, padx=PAD_S)
    app.safe_agent_box.bind("<<ComboboxSelected>>", lambda _e: app._on_provider_change())
    app.safe_agent_row.pack(fill=tk.X, pady=(PAD_S, 0))

    tech_body, _tech_open = _collapsible_section(
        settings_outer, "Техническое (сессии, модели, учёт)", open_default=False
    )
    chats_details = ttk.Frame(tech_body)
    chats_details.columnconfigure(1, weight=1)
    chats_details.pack(fill=tk.X)
    app.session_entry = _readonly_entry_row(
        chats_details,
        0,
        "ID сессии:",
        app.session_var,
        root,
        width=32,
    )
    ttk.Label(chats_details, text="Модель:", style="Muted.TLabel").grid(
        row=1, column=0, sticky=tk.W, pady=2, padx=(0, PAD_S)
    )
    ttk.Label(chats_details, textvariable=app.model_var, wraplength=640).grid(
        row=1, column=1, sticky=tk.W, pady=2
    )
    app.copy_diagnostics_btn = ttk.Button(
        tech_body,
        text="Скопировать диагностику",
        style="Secondary.TButton",
        command=app._copy_diagnostics,
    )
    app.copy_diagnostics_btn.pack(anchor=tk.W, pady=(PAD_S, 0))

    models_frame = ttk.LabelFrame(tech_body, text="Модели CLI", padding=PAD_S)
    models_frame.columnconfigure(1, weight=1)
    models_frame.pack(fill=tk.X, pady=(0, PAD_S))
    ttk.Label(models_frame, text="Codex:").grid(row=0, column=0, sticky=tk.W, pady=2)
    app.codex_model_box = ttk.Combobox(
        models_frame,
        textvariable=app.codex_model_var,
        values=list_codex_model_choices(),
        width=28,
        state="readonly",
    )
    app.codex_model_box.grid(row=0, column=1, sticky=tk.W, padx=(PAD_S, PAD_S), pady=2)
    for ev in ("<<ComboboxSelected>>", "<FocusOut>", "<Return>"):
        app.codex_model_box.bind(ev, lambda _e, p="Codex": app._on_model_pref(p))
    ttk.Label(models_frame, text="Cursor:").grid(row=1, column=0, sticky=tk.W, pady=2)
    app.cursor_model_box = ttk.Combobox(
        models_frame,
        textvariable=app.cursor_model_var,
        values=list_cursor_model_choices(refresh=False),
        width=32,
        state="readonly",
    )
    app.cursor_model_box.grid(row=1, column=1, sticky=tk.W, padx=(PAD_S, PAD_S), pady=2)
    for ev in ("<<ComboboxSelected>>", "<FocusOut>", "<Return>"):
        app.cursor_model_box.bind(ev, lambda _e, p="Cursor": app._on_model_pref(p))
    ttk.Button(
        models_frame,
        text="Обновить список Cursor",
        style="Secondary.TButton",
        command=app._refresh_cursor_models,
    ).grid(row=1, column=2, padx=4, pady=2)

    models_meta = ttk.Frame(models_frame)
    models_meta.grid(row=2, column=0, columnspan=3, sticky=tk.EW, pady=(PAD_S, 0))
    models_details, _md_open = _collapsible_section(
        models_meta, "Расширенные настройки модели", open_default=False
    )
    for provider in ("Codex", "Cursor"):
        ttk.Button(models_details, text=f"Ввести ID модели {provider} вручную…",
                   command=lambda p=provider: app._advanced_model(p)).pack(anchor=tk.W, pady=2)
    ttk.Label(
        models_details,
        text=MODELS_HINT,
        wraplength=720,
        style="Muted.TLabel",
        justify=tk.LEFT,
    ).pack(anchor=tk.W)
    if hasattr(app, "settings_error_var"):
        ttk.Label(
            models_details,
            textvariable=app.settings_error_var,
            wraplength=720,
            foreground=THEME_DANGER,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(PAD_S, 0))

    app.chrome_setup_var.set(chrome_setup_steps_text())
    app.chrome_seed_var = tk.StringVar(master=root, value="")
    # Seed wait belongs on Chats (visible sequence), not only in technical settings.
    app.chrome_seed_row = ttk.Frame(tab_chats)
    ttk.Label(
        app.chrome_seed_row,
        text="Текст для одного ручного сообщения в новом пустом чате Chrome:",
        style="Muted.TLabel",
    ).pack(anchor=tk.W)
    seed_tools = ttk.Frame(app.chrome_seed_row)
    seed_tools.pack(fill=tk.X, pady=(4, 0))
    ttk.Entry(seed_tools, textvariable=app.chrome_seed_var, state="readonly").pack(
        side=tk.LEFT, fill=tk.X, expand=True
    )
    ttk.Button(
        seed_tools,
        text="Копировать текст",
        command=lambda: copy_stringvar_to_clipboard(root, app.chrome_seed_var),
    ).pack(side=tk.LEFT, padx=8)
    ttk.Button(
        seed_tools,
        text="Приостановить подключение",
        command=app._cancel_chrome_setup,
    ).pack(side=tk.LEFT)
    chrome_advanced, _advanced_open = _collapsible_section(
        tech_body, "ChatGPT: технические действия и неопределённая отправка", open_default=False
    )
    app.chrome_row = chrome_advanced
    app.chrome_connect_btn = ttk.Button(
        chrome_advanced,
        text=CHROME_BTN_CONNECT,
        style="Secondary.TButton",
        command=app._chrome_main_action,
    )
    app.chrome_connect_btn.pack(anchor=tk.W, pady=(0, PAD_S))
    ttk.Button(
        chrome_advanced,
        text="Создать новый чат Chrome…",
        command=app._chrome_first_run,
    ).pack(anchor=tk.W, pady=2)
    ttk.Label(
        chrome_advanced,
        textvariable=app.chrome_setup_var,
        wraplength=900,
        justify=tk.LEFT,
        style="Muted.TLabel",
    ).pack(anchor=tk.W, pady=4)
    pin_fields = ttk.Frame(chrome_advanced)
    pin_fields.pack(fill=tk.X)
    app.chrome_pin_entry = _readonly_entry_row(
        pin_fields, 1, "Conversation ID:", app.chrome_pin_var, root, width=36
    )
    tools = ttk.Frame(pin_fields)
    tools.grid(row=2, column=0, columnspan=3, sticky=tk.W)
    ttk.Button(tools, text=CHROME_BTN_SHOW, command=app._chrome_show_window).pack(side=tk.LEFT)
    ttk.Button(tools, text=CHROME_BTN_HIDE, command=app._chrome_hide_window).pack(side=tk.LEFT, padx=8)
    ttk.Button(tools, text=CHROME_BTN_REFRESH, command=app._chrome_refresh_chat_list).pack(
        side=tk.LEFT, padx=8
    )
    ttk.Button(
        tools,
        text="Я проверил результат отправки в браузере",
        command=app._chrome_result_checked,
    ).pack(side=tk.LEFT, padx=8)

    budget_frame = ttk.LabelFrame(tech_body, text="Учёт запросов", padding=PAD_S)
    budget_frame.pack(fill=tk.X, pady=(PAD_S, 0))
    ttk.Label(budget_frame, textvariable=app.budget_var, style="Muted.TLabel").pack(anchor=tk.W)
    budget_details, _bd_open = _collapsible_section(
        budget_frame, "Подробнее о счётчиках", open_default=False
    )
    ttk.Label(
        budget_details,
        text=BUDGET_HELP,
        wraplength=900,
        style="Muted.TLabel",
        justify=tk.LEFT,
    ).pack(anchor=tk.W)

    # --- Shared body ---
    body = ttk.Panedwindow(root, orient=tk.HORIZONTAL)
    body.pack(fill=tk.BOTH, expand=True, padx=PAD_S, pady=(PAD_S, PAD_S))
    app._body = body

    left = ttk.Frame(body, padding=4)
    body.add(left, weight=1)
    try:
        body.pane(left, minsize=160)
    except tk.TclError:
        pass
    app.left_list_label = ttk.Label(left, text="Очередь задач")
    app.left_list_label.pack(anchor=tk.W)
    app.open_selected_btn = open_selected_btn = ttk.Button(
        left,
        text="Открыть выбранное",
        style="Secondary.TButton",
        command=app._on_left_list_activate,
    )
    # Open a history entry by double-click or Enter; no extra main button.
    app.chats_list = tk.Listbox(
        left,
        exportselection=False,
        font=THEME_FONT,
        height=12,
        bg=THEME_PANEL,
        fg=THEME_FG,
        selectbackground=THEME_ACCENT,
        selectforeground="#ffffff",
        relief=tk.FLAT,
        highlightthickness=1,
        highlightbackground=THEME_BORDER,
    )
    app.chats_list.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
    app.chats_list.bind("<Double-Button-1>", lambda _e: app._on_left_list_activate())
    app.chats_list.bind("<Return>", lambda _e: app._on_left_list_activate())

    right = ttk.Panedwindow(body, orient=tk.VERTICAL)
    body.add(right, weight=4)
    try:
        body.pane(right, minsize=320)
    except tk.TclError:
        pass

    chat_frame = ttk.Frame(right, padding=(0, 0, 0, 4))
    app.chat_frame = chat_frame
    right.add(chat_frame, weight=3)
    try:
        right.pane(chat_frame, minsize=160)
    except tk.TclError:
        pass
    ttk.Label(chat_frame, text="История чата", style="Muted.TLabel").pack(anchor=tk.W)
    app.chat = scrolledtext.ScrolledText(
        chat_frame,
        wrap=tk.WORD,
        state=tk.DISABLED,
        font=THEME_FONT,
        padx=PAD_S,
        pady=PAD_S,
        bg=THEME_PANEL,
        fg=THEME_FG,
        relief=tk.FLAT,
        highlightthickness=1,
        highlightbackground=THEME_BORDER,
    )
    app.chat.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
    app.chat.tag_configure("user", foreground=THEME_ACCENT)
    app.chat.tag_configure("assistant", foreground=THEME_FG)
    app.chat.tag_configure("system", foreground=THEME_MUTED, font=("Segoe UI", 9, "italic"))
    app.chat.tag_configure("error", foreground=THEME_DANGER)
    app.chat.tag_configure("relay", foreground="#5b21b6")
    app._bind_chat_clipboard(app.chat)

    ev_frame = ttk.Frame(right, padding=(0, 4, 0, 0))
    app.ev_frame = ev_frame
    app._right_pane = right
    right.add(ev_frame, weight=1)
    try:
        right.pane(ev_frame, minsize=80)
    except tk.TclError:
        pass
    ttk.Label(ev_frame, text="События агентов", style="Muted.TLabel").pack(anchor=tk.W)
    app.events = scrolledtext.ScrolledText(
        ev_frame,
        wrap=tk.WORD,
        state=tk.DISABLED,
        font=THEME_FONT_MONO,
        height=8,
        padx=PAD_S,
        pady=PAD_S,
        bg=THEME_PANEL,
        fg=THEME_FG,
        relief=tk.FLAT,
        highlightthickness=1,
        highlightbackground=THEME_BORDER,
    )
    app.events.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
    app.events.tag_configure("error", foreground=THEME_DANGER)
    app.events.tag_configure("tool", foreground="#5b21b6")
    app.events.tag_configure("result", foreground=THEME_ACCENT)
    app.events.tag_configure("session", foreground="#066")
    app.events.tag_configure("stage", foreground=THEME_MUTED)

    bottom = ttk.Frame(root, padding=PAD_S)
    bottom.pack(side=tk.BOTTOM, fill=tk.X, before=body)
    app._compose_panel = bottom

    empty_state_var = tk.StringVar(value=empty_state_text(normalize_task_kind(task_kind_var.get())))
    app.composer_hint_label = ttk.Label(
        bottom,
        textvariable=empty_state_var,
        style="Muted.TLabel",
        wraplength=920,
    )
    app.composer_hint_label.pack(anchor=tk.W, pady=(0, PAD_S))

    app.input_label = ttk.Label(bottom, text="Задача / сообщение", style="Muted.TLabel")
    app.input_label.pack(anchor=tk.W)
    app.input = scrolledtext.ScrolledText(
        bottom,
        height=3,
        wrap=tk.WORD,
        font=THEME_FONT,
        bg=THEME_PANEL,
        fg=THEME_FG,
        relief=tk.FLAT,
        highlightthickness=1,
        highlightbackground=THEME_BORDER,
    )
    app.input.pack(fill=tk.X, pady=(4, PAD_S))
    app.input.bind("<Control-Return>", lambda _e: app._send())
    app._bind_input_clipboard(app.input)

    btns = ttk.Frame(bottom)
    app._composer_actions = btns
    btns.pack(fill=tk.X)
    app.send_btn = ttk.Button(
        btns,
        text=PRIMARY_LABEL["Queue"],
        style="Primary.TButton",
        command=app._send,
    )
    app.send_btn.pack(side=tk.LEFT)
    app.stop_btn = ttk.Button(
        btns,
        text=BTN_STOP,
        style="Danger.TButton",
        command=app._stop,
        state=tk.DISABLED,
    )
    # Stop appears while an operation is running.

    approve_frame = ttk.LabelFrame(btns, text="Запрос на изменения", padding=(PAD_S, 2))
    app._approval_frame = approve_frame
    # Shown only when a plan actually awaits approval.
    app.approve_btn = ttk.Button(
        approve_frame,
        text=BTN_APPROVE,
        style="Secondary.TButton",
        command=app._approve_clicked,
        state=tk.DISABLED,
    )
    app.approve_btn.pack(side=tk.LEFT, padx=(0, 4))
    app.deny_btn = ttk.Button(
        approve_frame,
        text=BTN_DENY,
        style="Danger.TButton",
        command=app._deny_clicked,
        state=tk.DISABLED,
    )
    app.deny_btn.pack(side=tk.LEFT)

    app.resume_btn = ttk.Button(
        btns,
        text="Продолжить очередь",
        style="Secondary.TButton",
        command=app._manual_resume,
        state=tk.DISABLED,
    )
    # Continue appears only after a queue pause.
    ttk.Button(
        manage_row,
        text="Папка отчётов",
        style="Secondary.TButton",
        command=app._open_logs_folder,
    ).pack(side=tk.RIGHT)
    app.approval_frame = approve_frame
    app.approval_hint = ttk.Label(
        bottom,
        text="",
        foreground="#704700",
        wraplength=900,
        justify=tk.LEFT,
    )
    # Shown only while a decision is required.

    app.hint = ttk.Label(bottom, text="", style="Muted.TLabel", wraplength=920)
    # Detailed mode guidance lives in the contextual help section.
    help_body, _help_open = _collapsible_section(bottom, "Как работает этот режим", open_default=False)
    app.hint.pack(in_=help_body, anchor=tk.W)

    app._shell_pages = pages
    app._selected_page = TAB_CHATS
    shell = UxShell(
        notebook=notebook,
        tab_ids=tab_ids,
        task_kind_var=task_kind_var,
        empty_state_var=empty_state_var,
        chrome_chat_list=chrome_chat_list,
        chrome_chat_ids=chrome_chat_ids,
        _last_tab=TAB_CHATS,
    )
    app._ux = shell

    def on_task_kind(_e=None) -> None:
        if getattr(app, "_busy", False) or getattr(app, "_project_loop_active", False):
            # Keep selection stable while a project loop / send is running.
            tab, kind = tab_for_mode(app.mode_var.get())
            task_kind_var.set(TASK_KIND_DISPLAY.get(kind, TASKS_PAGE_SCENARIO_DISPLAY.get(kind, kind)))
            return
        kind = normalize_task_kind(task_kind_var.get())
        if kind == TASK_KIND_SAFE:
            app.mode_var.set("Safe task")
            select_tab(shell, TAB_SETTINGS)
        elif kind == TASK_KIND_PROJECT:
            app.mode_var.set("Project task")
            select_tab(shell, TAB_TASKS)
        else:
            app.mode_var.set("Queue")
            select_tab(shell, TAB_TASKS)
        app._on_mode_change()
        app._apply_mode_from_shell()

    task_kind_box.bind("<<ComboboxSelected>>", on_task_kind)
    app.tasks_scenario_box.bind("<<ComboboxSelected>>", on_task_kind)

    def on_tab_changed(_e=None) -> None:
        app._on_shell_tab_changed()

    notebook.bind("<<NotebookTabChanged>>", on_tab_changed)

    return shell


def sync_primary_button(app: CliChatApp) -> None:
    mode = app.mode_var.get()
    app.send_btn.configure(text=PRIMARY_LABEL.get(mode, "Отправить"))
    if hasattr(app, "_ux"):
        app._ux.empty_state_var.set(empty_state_text(mode))
    # Chrome sync may replace empty_state with current/next connect step near primary.
    if hasattr(app, "chrome_connection_var"):
        app._sync_chrome_ui()


def set_notebook_busy(shell: UxShell, busy: bool) -> None:
    # Disabling the selected tab makes ttk deselect it. Enabling everything
    # later does not restore it, leaving a blank page after Send.
    selected = shell.notebook.select() or shell.tab_ids.get(shell._last_tab)
    for tid in shell.notebook.tabs():
        shell.notebook.tab(tid, state="disabled" if busy and str(tid) != str(selected) else "normal")
    if selected and not shell.notebook.select():
        shell.notebook.select(selected)


def select_tab(shell: UxShell, tab: str) -> None:
    tid = shell.tab_ids.get(tab)
    if tid:
        shell.notebook.select(tid)
