"""Minimal Windows Tk chat dispatcher — Codex / Cursor CLI, no Chrome."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from cli_dispatcher.providers.codex_cli import CodexCliProvider
from cli_dispatcher.providers.cursor_cli import CursorCliProvider
from cli_dispatcher.session_store import ChatMessage, SessionStore


def _default_workspace() -> Path:
    return Path.home() / ".cli_chat_dispatcher" / "workspace"


class CliChatApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("CLI Chat Dispatcher")
        self.root.minsize(720, 520)
        self.root.geometry("900x640")

        self.store = SessionStore()
        self.workspace = _default_workspace()
        self.workspace.mkdir(parents=True, exist_ok=True)

        self.providers = {
            "Codex": CodexCliProvider(self.workspace),
            "Cursor": CursorCliProvider(self.workspace),
        }
        self.provider_name = tk.StringVar(value="Codex")
        self.session_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Ready")
        self._busy = False
        self._stop_flag = threading.Event()
        self._ui_q: queue.Queue[tuple] = queue.Queue()
        self._stream_mark: str | None = None

        self._build()
        self._load_history()
        self.root.after(80, self._drain_ui)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build(self) -> None:
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill=tk.X)

        ttk.Label(top, text="Provider:").pack(side=tk.LEFT)
        box = ttk.Combobox(
            top,
            textvariable=self.provider_name,
            values=list(self.providers.keys()),
            state="readonly",
            width=12,
        )
        box.pack(side=tk.LEFT, padx=(4, 12))
        box.bind("<<ComboboxSelected>>", lambda _e: self._on_provider_change())

        ttk.Label(top, text="Session:").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.session_var, width=36).pack(side=tk.LEFT, padx=4)
        ttk.Button(top, text="New chat", command=self._new_chat).pack(side=tk.LEFT, padx=4)

        self.chat = scrolledtext.ScrolledText(
            self.root,
            wrap=tk.WORD,
            state=tk.DISABLED,
            font=("Segoe UI", 10),
            padx=8,
            pady=8,
        )
        self.chat.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 4))
        self.chat.tag_configure("user", foreground="#0b57d0")
        self.chat.tag_configure("assistant", foreground="#1a1a1a")
        self.chat.tag_configure("system", foreground="#666666", font=("Segoe UI", 9, "italic"))
        self.chat.tag_configure("error", foreground="#b00020")

        bottom = ttk.Frame(self.root, padding=8)
        bottom.pack(fill=tk.X)

        self.input = scrolledtext.ScrolledText(bottom, height=4, wrap=tk.WORD, font=("Segoe UI", 10))
        self.input.pack(fill=tk.X, side=tk.TOP, pady=(0, 6))
        self.input.bind("<Control-Return>", lambda _e: self._send())

        btns = ttk.Frame(bottom)
        btns.pack(fill=tk.X)
        self.send_btn = ttk.Button(btns, text="Send", command=self._send)
        self.send_btn.pack(side=tk.LEFT)
        self.stop_btn = ttk.Button(btns, text="Stop", command=self._stop, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=6)
        ttk.Label(btns, textvariable=self.status_var).pack(side=tk.LEFT, padx=12)

        hint = ttk.Label(
            bottom,
            text="Ctrl+Enter to send · uses local Codex / Cursor CLI (subscription) · no Chrome",
            foreground="#666",
        )
        hint.pack(anchor=tk.W, pady=(6, 0))

    def _provider(self):
        return self.providers[self.provider_name.get()]

    def _on_provider_change(self) -> None:
        name = self.provider_name.get()
        sid = self.store.get_session_id(name)
        self.session_var.set(sid or "")
        self._reload_chat_view()

    def _load_history(self) -> None:
        self._on_provider_change()

    def _reload_chat_view(self) -> None:
        name = self.provider_name.get()
        self.chat.configure(state=tk.NORMAL)
        self.chat.delete("1.0", tk.END)
        for m in self.store.get_messages(name):
            tag = m.role if m.role in ("user", "assistant", "system") else "assistant"
            prefix = {"user": "You", "assistant": name, "system": "sys"}.get(m.role, m.role)
            self.chat.insert(tk.END, f"{prefix}: {m.text}\n\n", tag)
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def _append_view(self, role: str, text: str, *, tag: str | None = None) -> None:
        name = self.provider_name.get()
        prefix = {"user": "You", "assistant": name, "system": "sys", "error": "!"}.get(role, role)
        use_tag = tag or (role if role in ("user", "assistant", "system", "error") else "assistant")
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END, f"{prefix}: {text}\n\n", use_tag)
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def _new_chat(self) -> None:
        if self._busy:
            messagebox.showinfo("Busy", "Stop the current turn first.")
            return
        name = self.provider_name.get()
        if not messagebox.askyesno("New chat", f"Clear {name} session and history?"):
            return
        self.store.clear_session(name)
        self.session_var.set("")
        self._reload_chat_view()
        self.status_var.set(f"{name}: new chat")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_btn.configure(state=tk.DISABLED if busy else tk.NORMAL)
        self.stop_btn.configure(state=tk.NORMAL if busy else tk.DISABLED)

    def _send(self) -> None:
        if self._busy:
            return
        prompt = self.input.get("1.0", tk.END).strip()
        if not prompt:
            return
        name = self.provider_name.get()
        sid = self.session_var.get().strip() or None

        self.input.delete("1.0", tk.END)
        self.store.append_message(name, ChatMessage(role="user", text=prompt, provider=name))
        self._append_view("user", prompt)
        self._stop_flag.clear()
        self._set_busy(True)
        self.status_var.set(f"{name}: sending…")

        # prepare assistant streaming slot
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
                should_stop=self._stop_flag.is_set,
            )
            self._ui_q.put(("done", result))

        threading.Thread(target=worker, daemon=True).start()

    def _stop(self) -> None:
        self._stop_flag.set()
        try:
            self._provider().stop()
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
                    if str(payload).startswith("session="):
                        sid = str(payload).split("=", 1)[1].strip()
                        if sid:
                            self.session_var.set(sid)
                elif kind == "done":
                    self._finish_turn(payload)
        except queue.Empty:
            pass
        self.root.after(80, self._drain_ui)

    def _finish_turn(self, result) -> None:
        name = self.provider_name.get()
        self.chat.configure(state=tk.NORMAL)
        # ensure trailing newlines after stream
        self.chat.insert(tk.END, "\n\n", "assistant")
        self.chat.configure(state=tk.DISABLED)

        if result.session_id:
            self.session_var.set(result.session_id)
            self.store.set_session_id(name, result.session_id)

        text = (result.text or "").strip()
        if text:
            self.store.append_message(
                name, ChatMessage(role="assistant", text=text, provider=name)
            )
            # if stream missed (batch only), fill from result
            if self._stream_mark:
                current = self.chat.get(self._stream_mark, "end-2c").strip()
                if not current and text:
                    self.chat.configure(state=tk.NORMAL)
                    self.chat.insert(self._stream_mark, text, "assistant")
                    self.chat.configure(state=tk.DISABLED)

        if result.stopped:
            self.status_var.set("Stopped")
            self.store.append_message(
                name, ChatMessage(role="system", text="(stopped)", provider=name)
            )
        elif result.error and not text:
            self.status_var.set(f"Error: {result.error}")
            self._append_view("error", result.error, tag="error")
            self.store.append_message(
                name, ChatMessage(role="system", text=f"error: {result.error}", provider=name)
            )
        else:
            self.status_var.set("Ready")

        self._stream_mark = None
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
    CliChatApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
