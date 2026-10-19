"""Two tkinter chat panes for offline bridge tests (no real AI)."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import scrolledtext
from typing import Callable

from bridge.adapters.base import AdapterAmbiguity, AgentAdapter, AgentRole
from bridge.markers import SEND_MARKER, STOP_MARKER


class MockChatWindow:
    """Simple chat UI: history + input. Can auto-reply with scripted lines."""

    def __init__(
        self,
        root: tk.Misc,
        title: str,
        *,
        script: list[str] | None = None,
        generate_delay: float = 0.6,
    ) -> None:
        self.title = title
        self.script = list(script or [])
        self.generate_delay = generate_delay
        self._script_i = 0
        self._generating = False
        self._last_assistant = ""
        self._on_user_message: Callable[[str], None] | None = None

        self.win = tk.Toplevel(root)
        self.win.title(title)
        self.win.geometry("420x360")
        self.history = scrolledtext.ScrolledText(self.win, state="disabled", wrap="word")
        self.history.pack(fill="both", expand=True, padx=8, pady=8)
        row = tk.Frame(self.win)
        row.pack(fill="x", padx=8, pady=(0, 8))
        self.entry = tk.Entry(row)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _e: self._manual_send())
        tk.Button(row, text="Send", command=self._manual_send).pack(side="left", padx=(6, 0))
        tk.Button(row, text="Copy last", command=self.copy_last_to_clipboard).pack(
            side="left", padx=(6, 0)
        )

    def set_auto_handler(self, handler: Callable[[str], None] | None) -> None:
        self._on_user_message = handler

    def append(self, who: str, text: str) -> None:
        self.history.configure(state="normal")
        self.history.insert("end", f"{who}: {text}\n\n")
        self.history.configure(state="disabled")
        self.history.see("end")
        if who == "assistant":
            self._last_assistant = text

    def receive_from_bridge(self, text: str) -> None:
        """Incoming paste from the other agent (via bridge)."""
        self.append("user", text)
        if self._on_user_message:
            self._on_user_message(text)
        else:
            self._auto_reply(text)

    def _manual_send(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.append("user", text)
        if self._on_user_message:
            self._on_user_message(text)
        else:
            self._auto_reply(text)

    def _auto_reply(self, _incoming: str) -> None:
        if self._script_i >= len(self.script):
            # No more scripted lines — stay silent (tests missing marker / idle).
            return

        reply = self.script[self._script_i]
        self._script_i += 1

        def worker() -> None:
            self._generating = True
            time.sleep(self.generate_delay)
            self.win.after(0, lambda: self._finish_reply(reply))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_reply(self, reply: str) -> None:
        self.append("assistant", reply)
        self._generating = False

    def is_generating(self) -> bool:
        return self._generating

    def last_assistant(self) -> str:
        return self._last_assistant

    def copy_last_to_clipboard(self) -> str:
        import pyperclip

        text = self._last_assistant
        if not text:
            raise AdapterAmbiguity(f"{self.title}: no assistant reply to copy")
        pyperclip.copy(text)
        return text

    def seed_assistant(self, text: str) -> None:
        """Place an initial assistant message (who starts the bridge)."""
        self.append("assistant", text)

    def destroy(self) -> None:
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class MockAgentAdapter(AgentAdapter):
    def __init__(self, window: MockChatWindow, role: AgentRole) -> None:
        self.window = window
        self.role = role
        self.name = window.title

    def focus(self) -> None:
        try:
            self.window.win.lift()
            self.window.win.focus_force()
        except tk.TclError as exc:
            raise AdapterAmbiguity(f"{self.name}: window closed") from exc

    def is_generating(self) -> bool:
        return self.window.is_generating()

    def copy_last_response(self) -> str:
        if self.is_generating():
            raise AdapterAmbiguity(f"{self.name}: still generating")
        return self.window.copy_last_to_clipboard()

    def paste_and_send(self, text: str) -> None:
        if self.is_generating():
            raise AdapterAmbiguity(f"{self.name}: still generating")
        self.focus()
        self.window.receive_from_bridge(text)

    def describe(self) -> str:
        return f"mock:{self.name}"


def default_demo_scripts() -> tuple[list[str], list[str]]:
    """Scripted A/B exchange for offline verification."""
    a = [
        f"MockA turn1 — hello from A {SEND_MARKER}",
        f"MockA turn2 — continuing {SEND_MARKER}",
        f"MockA final — done {STOP_MARKER}",
    ]
    b = [
        f"MockB turn1 — reply from B {SEND_MARKER}",
        f"MockB turn2 — reply again {SEND_MARKER}",
    ]
    return a, b
