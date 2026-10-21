"""Minimal Windows Tk chat dispatcher — Codex / Cursor CLI, no Chrome."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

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
        self.root.title("CLI Chat Dispatcher")
        self.root.minsize(960, 620)
        self.root.geometry("1100x720")

        self.store = SessionStore()
        self.queue_store = TaskQueueStore()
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
        self.status_var = tk.StringVar(value="Ready")
        self.model_var = tk.StringVar(value=f"Model: {UNKNOWN}")
        self.codex_model_var = tk.StringVar(value=self.model_prefs.get("Codex"))
        self.cursor_model_var = tk.StringVar(value=self.model_prefs.get("Cursor"))
        self.chrome_pin_var = tk.StringVar(value=self.budget.prefs.chrome_pin or "")
        self.chrome_setup_var = tk.StringVar(value="")
        self.budget_var = tk.StringVar(value=self.budget.summary_line())
        self.escalate_var = tk.BooleanVar(value=self.budget.prefs.allow_auto_escalation)
        self._busy = False
        self._stop_flag = threading.Event()
        self._ui_q: queue.Queue[tuple] = queue.Queue()
        self._stream_mark: str | None = None
        self._active_provider: list[str] = []
        self._relay_running = False
        self._safe_plan: PlanResult | None = None
        self._queue_runner: QueueRunner | None = None
        self._queue_task_ids: list[str] = []
        self._resume_ready = False
        self._last_user_prompt: str | None = None
        self.project_var = tk.StringVar(value="")
        self.test_cmd_var = tk.StringVar(value="git status --short")
        self.max_steps_var = tk.StringVar(value=str(MAX_STEPS_DEFAULT))
        self._chat_id_by_list_index: list[str] = []

        self._build()
        notes = self.queue_store.recover_after_restart()
        self._load_history()
        if notes:
            self.status_var.set("Queue recovered · " + "; ".join(notes[:2]))
        self.root.after(80, self._drain_ui)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build(self) -> None:
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill=tk.X)

        ttk.Label(top, text="Mode:").pack(side=tk.LEFT)
        mode_box = ttk.Combobox(
            top,
            textvariable=self.mode_var,
            values=("Single", "Relay test", "Safe task", "Queue"),
            state="readonly",
            width=12,
        )
        mode_box.pack(side=tk.LEFT, padx=(4, 12))
        mode_box.bind("<<ComboboxSelected>>", lambda _e: self._on_mode_change())

        self.provider_label = ttk.Label(top, text="Provider:")
        self.provider_label.pack(side=tk.LEFT)
        self.provider_box = ttk.Combobox(
            top,
            textvariable=self.provider_name,
            values=list(self.providers.keys()),
            state="readonly",
            width=14,
        )
        self.provider_box.pack(side=tk.LEFT, padx=(4, 12))
        self.provider_box.bind("<<ComboboxSelected>>", lambda _e: self._on_provider_change())

        ttk.Label(top, text="Session:").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.session_var, width=22).pack(side=tk.LEFT, padx=4)
        ttk.Label(top, textvariable=self.model_var).pack(side=tk.LEFT, padx=(8, 4))
        ttk.Button(top, text="New chat", command=self._new_chat).pack(side=tk.LEFT, padx=4)
        ttk.Button(top, text="Open chat", command=self._open_selected_chat).pack(side=tk.LEFT, padx=2)
        self.resume_btn = ttk.Button(
            top, text="Resume", command=self._manual_resume, state=tk.DISABLED
        )
        self.resume_btn.pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Copy log", command=self._copy_log).pack(side=tk.LEFT, padx=4)
        ttk.Button(top, text="Open logs", command=self._open_logs_folder).pack(side=tk.LEFT, padx=2)

        models_row = ttk.Frame(self.root, padding=(8, 0, 8, 4))
        models_row.pack(fill=tk.X)
        ttk.Label(models_row, text="Codex model:").pack(side=tk.LEFT)
        self.codex_model_box = ttk.Combobox(
            models_row,
            textvariable=self.codex_model_var,
            values=list_codex_model_choices(),
            width=22,
        )
        self.codex_model_box.pack(side=tk.LEFT, padx=(4, 12))
        self.codex_model_box.bind("<<ComboboxSelected>>", lambda _e: self._on_model_pref("Codex"))
        self.codex_model_box.bind("<FocusOut>", lambda _e: self._on_model_pref("Codex"))
        self.codex_model_box.bind("<Return>", lambda _e: self._on_model_pref("Codex"))
        ttk.Label(models_row, text="Cursor model:").pack(side=tk.LEFT)
        self.cursor_model_box = ttk.Combobox(
            models_row,
            textvariable=self.cursor_model_var,
            values=list_cursor_model_choices(refresh=False),
            width=28,
        )
        self.cursor_model_box.pack(side=tk.LEFT, padx=(4, 8))
        self.cursor_model_box.bind("<<ComboboxSelected>>", lambda _e: self._on_model_pref("Cursor"))
        self.cursor_model_box.bind("<FocusOut>", lambda _e: self._on_model_pref("Cursor"))
        self.cursor_model_box.bind("<Return>", lambda _e: self._on_model_pref("Cursor"))
        ttk.Button(
            models_row, text="Refresh list", command=self._refresh_cursor_models
        ).pack(side=tk.LEFT, padx=2)
        ttk.Label(
            models_row,
            text="empty = CLI/config default · override via --model (не трогает ~/.codex)",
            foreground="#666",
        ).pack(side=tk.LEFT, padx=(8, 0))

        self.chrome_row = ttk.Frame(self.root, padding=(8, 0, 8, 4))
        chrome_btns = ttk.Frame(self.chrome_row)
        chrome_btns.pack(fill=tk.X)
        # Order = setup order: open window → connect → optional hide
        ttk.Button(
            chrome_btns,
            text="Show Bridge Chrome",
            command=self._chrome_show_window,
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            chrome_btns,
            text="Connect Chrome GPT",
            command=self._chrome_ready,
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            chrome_btns,
            text="Hide",
            command=self._chrome_hide_window,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(chrome_btns, text="pin (optional):").pack(side=tk.LEFT)
        self.chrome_pin_entry = ttk.Entry(
            chrome_btns, textvariable=self.chrome_pin_var, width=28
        )
        self.chrome_pin_entry.pack(side=tk.LEFT, padx=4)
        self._bind_entry_clipboard(self.chrome_pin_entry)
        ttk.Checkbutton(
            chrome_btns,
            text="Allow auto-escalate",
            variable=self.escalate_var,
            command=self._on_escalate_toggle,
        ).pack(side=tk.LEFT, padx=(12, 4))
        ttk.Label(chrome_btns, textvariable=self.budget_var, foreground="#444").pack(
            side=tk.LEFT, padx=(8, 0)
        )
        ttk.Label(
            self.chrome_row,
            textvariable=self.chrome_setup_var,
            foreground="#335577",
            wraplength=960,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(4, 0))

        self.safe_row = ttk.Frame(self.root, padding=(8, 0, 8, 4))
        ttk.Label(self.safe_row, text="Project:").pack(side=tk.LEFT)
        self.project_entry = ttk.Entry(self.safe_row, textvariable=self.project_var, width=42)
        self.project_entry.pack(side=tk.LEFT, padx=4)
        self._bind_entry_clipboard(self.project_entry)
        ttk.Button(self.safe_row, text="Browse…", command=self._browse_project).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Label(self.safe_row, text="Tests:").pack(side=tk.LEFT, padx=(8, 0))
        self.test_entry = ttk.Entry(self.safe_row, textvariable=self.test_cmd_var, width=22)
        self.test_entry.pack(side=tk.LEFT, padx=4)
        self._bind_entry_clipboard(self.test_entry)
        ttk.Label(self.safe_row, text="Max steps:").pack(side=tk.LEFT)
        self.steps_entry = ttk.Entry(self.safe_row, textvariable=self.max_steps_var, width=4)
        self.steps_entry.pack(side=tk.LEFT, padx=4)
        self._bind_entry_clipboard(self.steps_entry)

        body = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 4))
        self._body = body

        left = ttk.Frame(body, padding=4)
        body.add(left, weight=1)
        self.left_list_label = ttk.Label(left, text="Saved chats")
        self.left_list_label.pack(anchor=tk.W)
        self.chats_list = tk.Listbox(left, exportselection=False, font=("Segoe UI", 9), height=12)
        self.chats_list.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self.chats_list.bind("<Double-Button-1>", lambda _e: self._on_left_list_activate())

        right = ttk.Panedwindow(body, orient=tk.VERTICAL)
        body.add(right, weight=4)

        chat_frame = ttk.Frame(right)
        right.add(chat_frame, weight=3)
        self.chat = scrolledtext.ScrolledText(
            chat_frame,
            wrap=tk.WORD,
            state=tk.DISABLED,
            font=("Segoe UI", 10),
            padx=8,
            pady=8,
        )
        self.chat.pack(fill=tk.BOTH, expand=True)
        self.chat.tag_configure("user", foreground="#0b57d0")
        self.chat.tag_configure("assistant", foreground="#1a1a1a")
        self.chat.tag_configure("system", foreground="#666666", font=("Segoe UI", 9, "italic"))
        self.chat.tag_configure("error", foreground="#b00020")
        self.chat.tag_configure("relay", foreground="#5b21b6")
        self._bind_chat_clipboard(self.chat)

        ev_frame = ttk.Frame(right)
        right.add(ev_frame, weight=1)
        ttk.Label(ev_frame, text="Live CLI events (real JSONL only)").pack(anchor=tk.W)
        self.events = scrolledtext.ScrolledText(
            ev_frame,
            wrap=tk.WORD,
            state=tk.DISABLED,
            font=("Consolas", 9),
            height=8,
            padx=6,
            pady=4,
        )
        self.events.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self.events.tag_configure("error", foreground="#b00020")
        self.events.tag_configure("tool", foreground="#5b21b6")
        self.events.tag_configure("result", foreground="#0b57d0")
        self.events.tag_configure("session", foreground="#066")
        self.events.tag_configure("stage", foreground="#444")

        bottom = ttk.Frame(self.root, padding=8)
        bottom.pack(fill=tk.X)

        self.input = scrolledtext.ScrolledText(bottom, height=4, wrap=tk.WORD, font=("Segoe UI", 10))
        self.input.pack(fill=tk.X, side=tk.TOP, pady=(0, 6))
        self.input.bind("<Control-Return>", lambda _e: self._send())
        self._bind_input_clipboard(self.input)

        btns = ttk.Frame(bottom)
        btns.pack(fill=tk.X)
        self.send_btn = ttk.Button(btns, text="Send", command=self._send)
        self.send_btn.pack(side=tk.LEFT)
        self.stop_btn = ttk.Button(btns, text="Stop", command=self._stop, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=6)
        self.approve_btn = ttk.Button(
            btns, text="Approve", command=self._approve_clicked, state=tk.DISABLED
        )
        self.approve_btn.pack(side=tk.LEFT, padx=6)
        self.deny_btn = ttk.Button(
            btns, text="Deny", command=self._deny_clicked, state=tk.DISABLED
        )
        self.deny_btn.pack(side=tk.LEFT, padx=2)
        ttk.Label(btns, textvariable=self.status_var).pack(side=tk.LEFT, padx=12)

        self.hint = ttk.Label(
            bottom,
            text="Ctrl+Enter · events=real CLI JSONL · New chat keeps old chats · Open/double-click to resume",
            foreground="#666",
        )
        self.hint.pack(anchor=tk.W, pady=(6, 0))

    def _store_key(self) -> str:
        return self._history_key()

    def _on_model_pref(self, provider: str) -> None:
        if provider == "Codex":
            val = self.codex_model_var.get().strip()
        else:
            val = self.cursor_model_var.get().strip()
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
        choices = list_cursor_model_choices(refresh=True)
        self.cursor_model_box.configure(values=choices)
        self.codex_model_box.configure(values=list_codex_model_choices())
        self.status_var.set(f"Model lists refreshed · Cursor choices={len(choices)}")

    def _refresh_model_label(self, model: str | None = None) -> None:
        name = self.provider_name.get()
        if self._is_queue_mode() or self._is_relay_mode() or self._is_safe_mode():
            cdx = display_model_label("Codex", self.model_prefs)
            cur = display_model_label("Cursor", self.model_prefs)
            self.model_var.set(f"Models: Codex={cdx} · Cursor={cur}")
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
        self.model_var.set(f"Model: {shown}")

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
        key = self._store_key()
        active = self.store.get_active_chat_id(key)
        self.chats_list.delete(0, tk.END)
        self._chat_id_by_list_index = []
        self._queue_task_ids = []
        for meta in self.store.list_chats(key=key):
            mark = "● " if meta.id == active else "  "
            sid = (meta.session_id or "—")[:10]
            label = f"{mark}{meta.title}  [{sid}]  ·{meta.message_count}"
            self.chats_list.insert(tk.END, label)
            self._chat_id_by_list_index.append(meta.id)

    def _refresh_queue_list(self) -> None:
        self.chats_list.delete(0, tk.END)
        self._chat_id_by_list_index = []
        self._queue_task_ids = []
        aid = self.queue_store.active_id()
        for task in self.queue_store.list_tasks():
            mark = "● " if task.id == aid else "  "
            label = f"{mark}[{task.state}] {task.title}"
            self.chats_list.insert(tk.END, label)
            self._queue_task_ids.append(task.id)

    def _on_left_list_activate(self) -> None:
        if self._is_queue_mode():
            self._open_selected_queue_task()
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
            lines.extend(["", "## Report", task.report[:6000]])
        elif task.plan_text:
            lines.extend(["", "## Plan", task.plan_text[:4000]])
        self._append_view(
            "system",
            "\n".join(lines),
            tag="system",
            prefix="queue",
        )
        self.status_var.set(f"Queue task · {task.state} · {task.title}")
        if task.state == "awaiting_approve":
            self._restore_queue_approve_gate(task_id=task.id)

    def _open_selected_chat(self) -> None:
        if self._busy:
            messagebox.showinfo("Busy", "Stop the current turn first.")
            return
        if self._is_queue_mode():
            self._open_selected_queue_task()
            return
        sel = self.chats_list.curselection()
        if not sel:
            messagebox.showinfo("Chats", "Select a chat in the list.")
            return
        idx = int(sel[0])
        if idx < 0 or idx >= len(self._chat_id_by_list_index):
            return
        chat_id = self._chat_id_by_list_index[idx]
        meta = self.store.open_chat(chat_id)
        if meta is None:
            return
        # Align mode/provider with opened chat when possible
        if meta.mode in ("Single", "Relay test", "Safe task", "Queue"):
            self.mode_var.set(meta.mode)
        if meta.key in ("Codex", "Cursor") and meta.mode == "Single":
            self.provider_name.set(meta.key)
        elif meta.provider in self.providers and meta.mode == "Single":
            self.provider_name.set(meta.provider)
        self._on_mode_change()
        self._append_event(
            CliEvent(
                "session",
                "opened saved chat",
                f"{meta.title} · session={meta.session_id or '—'}",
                provider=meta.provider or meta.key,
            )
        )
        self.status_var.set(f"Opened: {meta.title}")

    def _clear_events(self) -> None:
        self.events.configure(state=tk.NORMAL)
        self.events.delete("1.0", tk.END)
        self.events.configure(state=tk.DISABLED)

    def _append_event(self, ev: CliEvent) -> None:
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
        self.budget_var.set(self.budget.summary_line())

    def _on_escalate_toggle(self) -> None:
        self.budget.set_auto_escalation(bool(self.escalate_var.get()))
        self._refresh_budget_label()
        self.status_var.set(
            "Auto-escalate "
            + ("ENABLED (not used by Queue yet)" if self.escalate_var.get() else "OFF")
        )

    def _show_chrome_row(self, show: bool) -> None:
        self.chrome_row.pack_forget()
        if show:
            self.chrome_row.pack(fill=tk.X, before=self._body)

    def _chrome_setup_steps_text(self) -> str:
        return (
            "Setup: 1) Show Bridge Chrome  →  2) in THAT window New chat "
            "(title with Bridge/test → ★/●, URL …/c/…)  →  "
            "3) Connect Chrome GPT  →  4) status Ready → Send  →  5) Hide (optional)"
        )

    def _set_chrome_setup(self, step: int, detail: str) -> None:
        """Update the in-app setup line (step numbers match button order)."""
        names = {
            1: "Show Bridge Chrome",
            2: "open ★/● /c/ chat in Bridge Chrome",
            3: "Connect Chrome GPT",
            4: "Ready — press Send",
            5: "Hide (optional)",
        }
        label = names.get(step, f"step {step}")
        self.chrome_setup_var.set(f"Chrome GPT · step {step}/5 · {label} · {detail}")

    def _normalize_chrome_pin(self, raw: str) -> str:
        pin = (raw or "").strip()
        if "/c/" in pin:
            pin = pin.split("/c/", 1)[1].split("?", 1)[0].split("/", 1)[0].strip()
        return pin

    def _pick_chrome_chat(self, chats: list[dict]) -> str | None:
        """Modal list — user must pick; personal ○ is never auto-bound."""
        from cli_dispatcher.providers.chrome_gpt import format_chrome_chat_label

        win = tk.Toplevel(self.root)
        win.title("Pick chat for Connect Chrome GPT")
        win.transient(self.root)
        win.grab_set()
        ttk.Label(
            win,
            text=(
                "Choose which Bridge Chrome /c/ tab to use (personal Chrome is not listed).\n"
                "★ = bridge/dispatcher · ● = test/smoke · ○ = other/personal — prefer ★/●.\n"
                "Then press Connect Chrome GPT below."
            ),
        ).pack(anchor=tk.W, padx=10, pady=(10, 4))
        lb = tk.Listbox(win, width=88, height=min(12, max(4, len(chats))), font=("Consolas", 10))
        lb.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        ids: list[str] = []
        n = 0
        for c in chats:
            cid = str(c.get("conversation_id") or "").strip()
            if not cid:
                continue
            n += 1
            lb.insert(tk.END, format_chrome_chat_label(c, index=n))
            ids.append(cid)
        # Prefer selecting first ★/● if present (still requires explicit Connect)
        prefer_idx = 0
        for c in chats:
            from cli_dispatcher.providers.chrome_gpt import chrome_chat_kind

            if chrome_chat_kind(str(c.get("title") or "")) in ("bridge", "test"):
                cid = str(c.get("conversation_id") or "").strip()
                if cid in ids:
                    prefer_idx = ids.index(cid)
                    break
        if ids:
            lb.selection_set(prefer_idx)
            lb.see(prefer_idx)
        picked: dict[str, str | None] = {"id": None}

        def ok() -> None:
            sel = lb.curselection()
            if not sel:
                return
            picked["id"] = ids[int(sel[0])]
            win.destroy()

        def cancel() -> None:
            picked["id"] = None
            win.destroy()

        btns = ttk.Frame(win)
        btns.pack(fill=tk.X, padx=10, pady=8)
        ttk.Button(btns, text="Connect Chrome GPT", command=ok).pack(side=tk.LEFT)
        ttk.Button(btns, text="Cancel", command=cancel).pack(side=tk.LEFT, padx=6)
        lb.bind("<Double-Button-1>", lambda _e: ok())
        win.wait_window()
        return picked["id"]

    def _chrome_show_window(self) -> None:
        """Step 1: bring .chrome-bridge on-screen for manual /c/ setup."""
        port = int(self.budget.prefs.chrome_port or 9222)
        self._set_chrome_setup(1, "opening Bridge Chrome window…")
        self.status_var.set("Show Bridge Chrome…")

        def worker() -> None:
            try:
                from bridge.cdp.launch import (
                    probe_cdp,
                    show_bridge_chrome_windows,
                    start_bridge_chrome,
                )

                if not probe_cdp(port).get("cdp_ok"):
                    self._ui_q.put(("status", f"Starting Bridge Chrome :{port} (visible)…"))
                    launch = start_bridge_chrome(
                        port=port,
                        log=lambda m: self._ui_q.put(("status", m)),
                        background=False,
                    )
                    if launch.get("error") and not probe_cdp(port).get("cdp_ok"):
                        self._ui_q.put(
                            (
                                "chrome_connect_fail",
                                f"Show Bridge Chrome failed: {launch['error']}. "
                                "Check Chrome is installed; personal Chrome is not used.",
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
                            f"Show Bridge Chrome failed: {out['error']}. "
                            "Press Show Bridge Chrome again.",
                        )
                    )
                    return
                self._ui_q.put(
                    (
                        "chrome_setup",
                        (
                            2,
                            "Bridge Chrome is visible. In THAT window: New chat until URL has /c/, "
                            "name it Bridge/test (★/●). Then press Connect Chrome GPT. "
                            "Do not press Hide yet.",
                        ),
                    )
                )
                self._ui_q.put(
                    (
                        "status",
                        "Step 2: open ★/● /c/ chat in Bridge Chrome → then Connect Chrome GPT",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(("chrome_connect_fail", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _chrome_hide_window(self) -> None:
        """Step 5: minimize .chrome-bridge after setup (explicit only)."""
        port = int(self.budget.prefs.chrome_port or 9222)
        pin = (self.chrome_pin_var.get() or "").strip()
        if not pin:
            messagebox.showinfo(
                "Hide",
                "Setup is not finished yet (no pin).\n\n"
                "1) Show Bridge Chrome\n"
                "2) Open a ★/● /c/ chat in that window\n"
                "3) Connect Chrome GPT\n"
                "4) Wait for Ready, then Send\n"
                "5) Only then press Hide",
            )
            self._set_chrome_setup(
                2,
                "Hide blocked until Connect Chrome GPT succeeds — finish setup first",
            )
            return
        self._set_chrome_setup(5, "hiding Bridge Chrome (personal Chrome untouched)…")
        self.status_var.set("Hide Bridge Chrome…")

        def worker() -> None:
            try:
                from bridge.cdp.launch import minimize_bridge_chrome_windows, probe_cdp

                if not probe_cdp(port).get("cdp_ok"):
                    self._ui_q.put(
                        (
                            "chrome_connect_fail",
                            "Hide: Bridge Chrome is not running. "
                            "Press Show Bridge Chrome if you still need the window.",
                        )
                    )
                    return
                out = minimize_bridge_chrome_windows(
                    port, log=lambda m: self._ui_q.put(("status", m))
                )
                if out.get("error") and not out.get("changed") and not out.get("minimized"):
                    self._ui_q.put(("chrome_connect_fail", f"Hide failed: {out['error']}"))
                    return
                self._ui_q.put(
                    (
                        "chrome_setup",
                        (5, "Bridge Chrome hidden. Chrome GPT still connected — Send works."),
                    )
                )
                self._ui_q.put(
                    ("status", "Hide done · Bridge Chrome on taskbar · personal Chrome untouched")
                )
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(("chrome_connect_fail", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _chrome_ready(self) -> None:
        """Step 3: discover /c/ → pin → connect. Keeps window visible until success."""
        if self._busy:
            messagebox.showinfo("Busy", "Stop the current turn first.")
            return
        prov = self.providers.get("Chrome GPT")
        if not isinstance(prov, ChromeGptProvider):
            return
        preferred = self._normalize_chrome_pin(self.chrome_pin_var.get())
        if preferred:
            self.chrome_pin_var.set(preferred)
        port = int(self.budget.prefs.chrome_port or prov.port or 9222)
        self._set_chrome_setup(3, "looking for /c/ tabs in Bridge Chrome…")
        self.status_var.set("Connect Chrome GPT…")

        def worker() -> None:
            try:
                from bridge.cdp.launch import (
                    probe_cdp,
                    show_bridge_chrome_windows,
                    start_bridge_chrome,
                )

                probe = probe_cdp(port)
                started = False
                if not probe.get("cdp_ok"):
                    self._ui_q.put(
                        (
                            "chrome_setup",
                            (
                                1,
                                "Bridge Chrome was not running — starting it visible. "
                                "If no /c/ yet, finish step 2 then press Connect Chrome GPT again.",
                            ),
                        )
                    )
                    self._ui_q.put(("status", f"Starting Bridge Chrome :{port} (visible)…"))
                    launch = start_bridge_chrome(
                        port=port,
                        log=lambda m: self._ui_q.put(("status", m)),
                        background=False,
                    )
                    if launch.get("error") and not probe_cdp(port).get("cdp_ok"):
                        self._ui_q.put(
                            (
                                "chrome_connect_fail",
                                f"Connect Chrome GPT: could not start Bridge Chrome: {launch['error']}. "
                                "Press Show Bridge Chrome and retry.",
                            )
                        )
                        return
                    started = bool(launch.get("started"))
                    time.sleep(1.0)
                else:
                    show_bridge_chrome_windows(
                        port, log=lambda m: self._ui_q.put(("status", m))
                    )

                chats = prov.list_pinned_targets()
                if not chats and started:
                    self._ui_q.put(
                        (
                            "chrome_setup",
                            (2, "waiting for a /c/ URL in Bridge Chrome…"),
                        )
                    )
                    for _ in range(6):
                        time.sleep(1.0)
                        chats = prov.list_pinned_targets()
                        if chats:
                            break

                pin, reason = resolve_chrome_pin(chats, preferred=preferred or None)
                if reason == "empty":
                    show_bridge_chrome_windows(
                        port, log=lambda m: self._ui_q.put(("status", m))
                    )
                    self._ui_q.put(
                        (
                            "chrome_setup",
                            (
                                2,
                                "no /c/ tab yet — open New chat in Bridge Chrome, then Connect Chrome GPT",
                            ),
                        )
                    )
                    self._ui_q.put(
                        (
                            "chrome_connect_fail",
                            "Connect Chrome GPT: Bridge Chrome is up, but there is no "
                            "chatgpt.com/c/… conversation tab yet.\n\n"
                            "Do this in the Bridge Chrome window (not your personal Chrome):\n"
                            "  • New chat (or open an existing thread)\n"
                            "  • wait until the address bar shows /c/…\n"
                            "  • optional: rename title to include Bridge or test (★/●)\n"
                            "Then press Connect Chrome GPT again.\n\n"
                            "Window missing? Press Show Bridge Chrome.\n"
                            "Do not press Hide until step 4 Ready.",
                        )
                    )
                    return
                if reason == "need_pick":
                    show_bridge_chrome_windows(
                        port, log=lambda m: self._ui_q.put(("status", m))
                    )
                    self._ui_q.put(
                        (
                            "chrome_setup",
                            (
                                3,
                                "pick a ★/● test chat (○ personal is not auto-selected)",
                            ),
                        )
                    )
                    self._ui_q.put(("chrome_need_pick", chats))
                    return

                assert pin
                cid = prov.connect(pin=pin)
                self.budget.set_pin(cid, port=port)
                self._ui_q.put(
                    (
                        "chrome_connected",
                        {"id": cid, "reason": reason, "started": started},
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(("chrome_connect_fail", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _chrome_connect_picked(self, pin: str) -> None:
        prov = self.providers.get("Chrome GPT")
        if not isinstance(prov, ChromeGptProvider):
            return
        pin = self._normalize_chrome_pin(pin)
        self.chrome_pin_var.set(pin)
        self.status_var.set("Chrome GPT: connecting…")

        def worker() -> None:
            try:
                cid = prov.connect(pin=pin)
                self.budget.set_pin(cid, port=prov.port)
                self._ui_q.put(("chrome_connected", {"id": cid, "reason": "pick"}))
            except Exception as exc:  # noqa: BLE001
                self._ui_q.put(("chrome_connect_fail", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _history_key(self) -> str:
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

    def _on_mode_change(self) -> None:
        if self._is_safe_mode():
            self._show_chrome_row(False)
            if self.provider_name.get() == "Chrome GPT":
                self.provider_name.set("Codex")
            self.provider_label.configure(text="Agent:")
            self.left_list_label.configure(text="Saved chats")
            self.safe_row.pack_forget()
            self.safe_row.pack(fill=tk.X, before=self._body)
            self.hint.configure(
                text=(
                    f"Safe task: Send=plan (read-only) → Approve runs ≤{MAX_STEPS_HARD_CAP} "
                    "cmds in worktree · no --force/yolo · Stop aborts"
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
            self._show_chrome_row(False)
            self.provider_label.configure(text="Roles:")
            self.provider_name.set("Codex")
            self.left_list_label.configure(text="Task queue")
            self.safe_row.pack_forget()
            self.safe_row.pack(fill=tk.X, before=self._body)
            paused = " · PAUSED" if self.queue_store.is_paused() else ""
            self.hint.configure(
                text=(
                    "Queue: Send=add task · Codex plan → Approve → apply → Cursor notes → "
                    f"Codex review · sequential · no auto-retry{paused} · Resume=unpause+next"
                )
            )
            self.session_var.set(self.queue_store.active_id() or "—")
            self._reload_chat_view()
            self._refresh_queue_list()
            self._restore_queue_approve_gate()
            self._set_resume_enabled(self.queue_store.is_paused())
            return
        self.safe_row.pack_forget()
        self._set_approve_enabled(False)
        self.left_list_label.configure(text="Saved chats")
        if self._is_relay_mode():
            self._show_chrome_row(False)
            self.provider_label.configure(text="Start with:")
            # Relay stays Codex↔Cursor for now — Chrome GPT not in auto hops
            if self.provider_name.get() == "Chrome GPT":
                self.provider_name.set("Codex")
            self.hint.configure(
                text=f"Relay test: starter answers, then up to {MAX_RELAYS} forwards to the other · Stop aborts"
            )
            self._refresh_relay_session_label()
            self._reload_chat_view()
            self._refresh_chats_list()
            return
        self.provider_label.configure(text="Provider:")
        self.hint.configure(
            text=(
                "Ctrl+Enter=Send · Chrome GPT setup: Show Bridge Chrome → ★/● /c/ → "
                "Connect Chrome GPT → Ready → Send → Hide"
            )
            if self._is_chrome_gpt()
            else "Ctrl+Enter · live events from CLI JSONL · Open chat resumes session_id"
        )
        self._on_provider_change()

    def _refresh_relay_session_label(self) -> None:
        s = self.store.get_relay_sessions()
        c = (s.get("Codex") or "—")[:13]
        u = (s.get("Cursor") or "—")[:13]
        self.session_var.set(f"Codex={c} · Cursor={u}")

    def _on_provider_change(self) -> None:
        if self._is_relay_mode():
            self._refresh_relay_session_label()
            self._reload_chat_view()
            return
        if self._is_safe_mode():
            self._reload_chat_view()
            return
        name = self.provider_name.get()
        self._show_chrome_row(name == "Chrome GPT" and not self._is_queue_mode())
        if name == "Chrome GPT":
            pin = self.budget.prefs.chrome_pin or self.chrome_pin_var.get().strip()
            if pin:
                self.chrome_pin_var.set(pin)
            sid = pin or self.store.get_session_id(name) or ""
            self.session_var.set(sid)
            self.budget.set_preferred("Chrome GPT")
            self._refresh_budget_label()
            if pin:
                self._set_chrome_setup(4, f"already pinned · pin={pin[:16]}… · Send or Hide")
            else:
                self.chrome_setup_var.set(self._chrome_setup_steps_text())
            self.hint.configure(
                text=(
                    "Buttons: Show Bridge Chrome → Connect Chrome GPT → Send → Hide · "
                    "○ personal chats are never auto-picked · Bridge journal off"
                )
            )
        else:
            sid = self.store.get_session_id(name)
            self.session_var.set(sid or "")
            if not self._is_relay_mode() and not self._is_safe_mode() and not self._is_queue_mode():
                self.hint.configure(
                    text="Ctrl+Enter · live events from CLI JSONL · Open chat resumes session_id"
                )
        self._refresh_model_label()
        self._reload_chat_view()
        self._refresh_chats_list()

    def _load_history(self) -> None:
        self._on_mode_change()
        self._refresh_model_label()

    def _reload_chat_view(self) -> None:
        key = self._history_key()
        self.chat.configure(state=tk.NORMAL)
        self.chat.delete("1.0", tk.END)
        for m in self.store.get_messages(key):
            if m.role == "user":
                tag, prefix = "user", "You"
            elif m.role == "system":
                tag, prefix = "system", "sys"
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
        if self._busy:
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
        self.send_btn.configure(state=tk.DISABLED if busy else tk.NORMAL)
        self.stop_btn.configure(state=tk.NORMAL if busy else tk.DISABLED)
        state = tk.DISABLED if busy else "readonly"
        self.provider_box.configure(state=state)
        if busy:
            self._set_approve_enabled(False)
        elif self._is_safe_mode() and self._safe_plan is not None:
            self._set_approve_enabled(self._safe_plan.can_approve)
        elif self._is_queue_mode():
            self._restore_queue_approve_gate()

    def _send(self) -> None:
        if self._busy:
            return
        prompt = self.input.get("1.0", tk.END).strip()
        if not prompt:
            return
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
        project = Path(self.project_var.get().strip())
        if not project.exists():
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
        if not self.queue_store.has_active() and not self.queue_store.is_paused():
            self._queue_kick_next()
        else:
            self.status_var.set(
                f"Queued (waiting) · active={self.queue_store.active_id() or 'none'} · "
                f"paused={self.queue_store.is_paused()}"
            )

    def _queue_kick_next(self) -> None:
        if self._busy:
            return
        if self.queue_store.is_paused() or self.queue_store.has_active():
            self._refresh_queue_list()
            return
        if not self.queue_store.next_waiting():
            self.status_var.set("Queue idle · nothing waiting")
            self._refresh_queue_list()
            return
        self._stop_flag.clear()
        self._set_busy(True)
        self.status_var.set("Queue: Codex planning…")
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
            lines.append((plan.patch_text or "")[:1000])
            lines.append("")
        if plan.commands:
            lines.append("COMMANDS:")
            lines.extend(f"  • {c}" for c in plan.commands[:MAX_STEPS_HARD_CAP])
        lines.append(f"\nWorktree: {plan.worktree.path}")
        if not messagebox.askyesno("Approve queue task", "\n".join(lines)):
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
        project = Path(self.project_var.get().strip())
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
            preview = (plan.patch_text or "")[:1200]
            lines.append("")
            lines.append(preview)
            if plan.patch_text and len(plan.patch_text) > 1200:
                lines.append("…(truncated)")
            lines.append("")
        if plan.commands:
            lines.append("COMMANDS:")
            lines.extend(f"  • {c}" for c in plan.commands[:MAX_STEPS_HARD_CAP])
        lines.append("")
        lines.append(f"Worktree: {plan.worktree.path}")
        lines.append(f"Main repo untouched: {plan.worktree.repo}")
        if not messagebox.askyesno("Approve patch/commands", "\n".join(lines)):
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
            pin = self._normalize_chrome_pin(self.chrome_pin_var.get())
            if pin:
                self.chrome_pin_var.set(pin)
            prov = self.providers["Chrome GPT"]
            if isinstance(prov, ChromeGptProvider) and not (pin or prov.pin):
                messagebox.showinfo(
                    "Chrome GPT — finish setup first",
                    "Send needs a connected /c/ chat.\n\n"
                    "1) Press Show Bridge Chrome\n"
                    "2) In THAT window: New chat (title Bridge/test → ★/●), URL must have /c/\n"
                    "3) Press Connect Chrome GPT\n"
                    "4) Wait for Ready in the setup line\n"
                    "5) Then Send (Hide is optional after that)",
                )
                self.chrome_setup_var.set(self._chrome_setup_steps_text())
                self.status_var.set("Chrome GPT: not connected — follow setup steps")
                return
            if not pin and isinstance(prov, ChromeGptProvider):
                pin = prov.pin or ""
            if not pin:
                messagebox.showerror(
                    "Chrome GPT",
                    "No pin yet. Press Connect Chrome GPT after a ★/● /c/ chat is open "
                    "in Bridge Chrome.",
                )
                return
            sid = pin
            self.session_var.set(pin)
            if isinstance(prov, ChromeGptProvider):
                prov.set_pin(pin, port=self.budget.prefs.chrome_port)
            self.budget.set_pin(pin)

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

        def worker() -> None:
            def on_delta(chunk: str) -> None:
                self._ui_q.put(("delta", chunk))

            def on_status(msg: str) -> None:
                self._ui_q.put(("status", msg))

            result = provider.send(
                prompt,
                session_id=sid,
                on_delta=on_delta,
                on_status=on_status,
                on_event=self._emit_cli_event,
                should_stop=self._stop_flag.is_set,
            )
            self._ui_q.put(("done_single", result))

        threading.Thread(target=worker, daemon=True).start()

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
                elif kind == "chrome_connected":
                    info = payload if isinstance(payload, dict) else {"id": str(payload)}
                    cid = str(info.get("id") or "")
                    reason = str(info.get("reason") or "")
                    self.chrome_pin_var.set(cid)
                    self.session_var.set(cid)
                    self.store.set_session_id("Chrome GPT", cid)
                    how = {
                        "preferred": "from pin field",
                        "tagged": "★/● bridge|test title",
                        "pick": "picked from list",
                    }.get(reason, reason or "ok")
                    extra = " · Bridge Chrome was started" if info.get("started") else ""
                    msg = (
                        f"Ready · connected via {how}{extra} · pin={cid[:18]}… · "
                        f"press Send · Hide is optional (does not disconnect)"
                    )
                    self._append_view("system", msg, tag="system", prefix="sys")
                    self.store.append_message(
                        "Chrome GPT",
                        ChatMessage(
                            role="system",
                            text=f"connected pin={cid} · {how}",
                            provider="Chrome GPT",
                        ),
                    )
                    self._refresh_budget_label()
                    self._set_chrome_setup(
                        4, f"connected · pin={cid[:16]}… · press Send (Hide optional)"
                    )
                    self.status_var.set(f"Ready · Chrome GPT · {cid[:16]}… · Send")
                    self._append_event(
                        CliEvent("session", "chrome pin bound", cid, provider="Chrome GPT")
                    )
                elif kind == "chrome_need_pick":
                    chats = payload if isinstance(payload, list) else []
                    chosen = self._pick_chrome_chat(chats)
                    if chosen:
                        self._chrome_connect_picked(chosen)
                    else:
                        self._set_chrome_setup(
                            3,
                            "pick cancelled — select a ★/● chat and press Connect Chrome GPT",
                        )
                        self.status_var.set("Connect Chrome GPT: pick cancelled")
                elif kind == "chrome_connect_fail":
                    self._append_view("error", str(payload), tag="error", prefix="!")
                    short = str(payload).split("\n", 1)[0][:120]
                    self.status_var.set(f"Connect Chrome GPT failed: {short}")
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
        name = self.provider_name.get()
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
            self.status_var.set(f"{outcome}: session kept — use Resume, then Send")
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
            self.status_var.set("Ready")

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
        if self._busy:
            self._stop()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.25)
    except tk.TclError:
        pass
    # Taskbar pin: custom ico + AUMID so Windows does not collapse to bare Python.
    try:
        from cli_dispatcher.win_taskbar import apply_to_tk_root, icon_path

        ico = icon_path()
        if ico is not None:
            try:
                root.iconbitmap(default=str(ico))
            except tk.TclError:
                try:
                    root.iconbitmap(str(ico))
                except tk.TclError:
                    pass
        CliChatApp(root)
        root.update_idletasks()
        apply_to_tk_root(root)
    except Exception:  # noqa: BLE001
        CliChatApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
