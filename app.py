"""
ChatGPT ↔ Cursor Bridge — control panel.

Modes:
  - Test (mock): two local chat windows with scripted replies
  - Live: bind two existing OS windows (ChatGPT browser + Cursor)

Do not promise fully autonomous live relays until both UIs are verified.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from bridge.adapters.base import AgentRole, WindowRef
from bridge.adapters.mock import MockAgentAdapter, MockChatWindow, default_demo_scripts
from bridge.adapters.uia_live import LiveHotkeyAdapter, list_top_windows
from bridge.engine import BridgeEngine, BridgeState
from bridge.hotkeys import EmergencyHotkey
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER, STOP_MARKER
from bridge.safety import DEFAULT_MAX_RELAYS, SafetyConfig


class BridgeApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("ChatGPT ↔ Cursor Bridge (MVP)")
        self.root.geometry("720x560")
        self.root.minsize(640, 480)

        self.engine: BridgeEngine | None = None
        self.mock_a: MockChatWindow | None = None
        self.mock_b: MockChatWindow | None = None
        self._windows: list = []
        self.hotkey = EmergencyHotkey(self._emergency)

        self._build()
        err = self.hotkey.start()
        if err:
            self._append_log(f"HOTKEY | WARN | {err}")
        else:
            self._append_log(f"HOTKEY | OK | emergency = {self.hotkey.combo}")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build(self) -> None:
        pad = {"padx": 8, "pady": 4}

        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)

        ttk.Label(top, text="Mode").grid(row=0, column=0, sticky="w")
        self.mode = tk.StringVar(value="test")
        ttk.Radiobutton(top, text="Test (mock windows)", variable=self.mode, value="test").grid(
            row=0, column=1, sticky="w"
        )
        ttk.Radiobutton(top, text="Live (real windows)", variable=self.mode, value="live").grid(
            row=0, column=2, sticky="w"
        )

        ttk.Label(top, text="Who starts").grid(row=1, column=0, sticky="w")
        self.who_starts = tk.StringVar(value="a")
        self.who_a = ttk.Radiobutton(top, text="A / ChatGPT", variable=self.who_starts, value="a")
        self.who_a.grid(row=1, column=1, sticky="w")
        self.who_b = ttk.Radiobutton(top, text="B / Cursor", variable=self.who_starts, value="b")
        self.who_b.grid(row=1, column=2, sticky="w")

        ttk.Label(top, text="Max relays").grid(row=2, column=0, sticky="w")
        self.max_relays = tk.IntVar(value=DEFAULT_MAX_RELAYS)
        ttk.Spinbox(top, from_=1, to=50, textvariable=self.max_relays, width=6).grid(
            row=2, column=1, sticky="w"
        )

        live = ttk.LabelFrame(self.root, text="Live window binding")
        live.pack(fill="x", **pad)
        ttk.Button(live, text="Refresh windows", command=self._refresh_windows).pack(
            side="left", padx=6, pady=6
        )
        ttk.Label(live, text="ChatGPT / A").pack(side="left")
        self.win_a = ttk.Combobox(live, width=36, state="readonly")
        self.win_a.pack(side="left", padx=4)
        ttk.Label(live, text="Cursor / B").pack(side="left")
        self.win_b = ttk.Combobox(live, width=36, state="readonly")
        self.win_b.pack(side="left", padx=4)

        btns = ttk.Frame(self.root)
        btns.pack(fill="x", **pad)
        self.btn_start = ttk.Button(btns, text="Start", command=self._start)
        self.btn_start.pack(side="left", padx=4)
        self.btn_pause = ttk.Button(btns, text="Pause", command=self._pause, state="disabled")
        self.btn_pause.pack(side="left", padx=4)
        self.btn_resume = ttk.Button(btns, text="Resume", command=self._resume, state="disabled")
        self.btn_resume.pack(side="left", padx=4)
        self.btn_stop = ttk.Button(btns, text="Stop", command=self._stop, state="disabled")
        self.btn_stop.pack(side="left", padx=4)

        self.status = tk.StringVar(value="IDLE")
        ttk.Label(btns, textvariable=self.status).pack(side="right", padx=8)

        hint = ttk.Label(
            self.root,
            text=(
                f"Agents must end replies with {SEND_MARKER} or {STOP_MARKER}. "
                "Markers are stripped and never forwarded. "
                "On doubt the bridge pauses."
            ),
            wraplength=680,
        )
        hint.pack(fill="x", **pad)

        log_frame = ttk.LabelFrame(self.root, text="Exchange log")
        log_frame.pack(fill="both", expand=True, **pad)
        self.log = scrolledtext.ScrolledText(log_frame, height=18, state="disabled")
        self.log.pack(fill="both", expand=True, padx=6, pady=6)

        self._refresh_windows()

    def _append_log(self, line: str) -> None:
        def ui() -> None:
            self.log.configure(state="normal")
            self.log.insert("end", line + "\n")
            self.log.configure(state="disabled")
            self.log.see("end")

        self.root.after(0, ui)

    def _on_state(self, state: BridgeState) -> None:
        def ui() -> None:
            self.status.set(state.name)
            running = state == BridgeState.RUNNING
            paused = state == BridgeState.PAUSED
            idleish = state in (BridgeState.IDLE, BridgeState.STOPPED)
            self.btn_start.configure(state="normal" if idleish else "disabled")
            self.btn_pause.configure(state="normal" if running else "disabled")
            self.btn_resume.configure(state="normal" if paused else "disabled")
            self.btn_stop.configure(state="normal" if (running or paused) else "disabled")

        self.root.after(0, ui)

    def _refresh_windows(self) -> None:
        self._windows = list_top_windows()
        labels = [f"{w.title}  [{w.handle}]" for w in self._windows]
        self.win_a["values"] = labels
        self.win_b["values"] = labels
        if labels:
            if not self.win_a.get():
                # Prefer browser-ish / Cursor titles when present
                self.win_a.current(0)
            if not self.win_b.get() and len(labels) > 1:
                self.win_b.current(min(1, len(labels) - 1))
            for i, w in enumerate(self._windows):
                t = w.title.casefold()
                if "chatgpt" in t or "openai" in t:
                    self.win_a.current(i)
                if t.startswith("cursor") or "cursor" in t:
                    self.win_b.current(i)

    def _selected_ref(self, combo: ttk.Combobox, role: AgentRole) -> WindowRef:
        idx = combo.current()
        if idx < 0 or idx >= len(self._windows):
            raise ValueError("Select both windows")
        w = self._windows[idx]
        return WindowRef(title=w.title, handle=w.handle, role=role)

    def _cleanup_mocks(self) -> None:
        if self.mock_a:
            self.mock_a.destroy()
            self.mock_a = None
        if self.mock_b:
            self.mock_b.destroy()
            self.mock_b = None

    def _start(self) -> None:
        if self.engine and self.engine.state == BridgeState.RUNNING:
            return

        try:
            max_r = int(self.max_relays.get())
        except (TypeError, ValueError):
            max_r = DEFAULT_MAX_RELAYS
        max_r = max(1, min(50, max_r))

        safety = SafetyConfig(max_relays=max_r)
        logger = BridgeLogger(on_line=self._append_log)

        try:
            if self.mode.get() == "test":
                source, target = self._build_mock_pair()
            else:
                source, target = self._build_live_pair()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Bridge", str(exc))
            return

        self.engine = BridgeEngine(
            source,
            target,
            safety=safety,
            logger=logger,
            on_state=self._on_state,
        )
        # Source already has the first assistant message (seeded or user-prepared)
        self.engine.start(bootstrap_from_source=True)

    def _build_mock_pair(self):
        self._cleanup_mocks()
        script_a, script_b = default_demo_scripts()
        # Who starts already has an initial completed reply with SEND
        if self.who_starts.get() == "a":
            seed = f"MockA seed — kickoff {SEND_MARKER}"
            # After seed is consumed, continue with scripts on receive
            self.mock_a = MockChatWindow(self.root, "Mock ChatGPT (A)", script=script_a[1:])
            self.mock_b = MockChatWindow(self.root, "Mock Cursor (B)", script=script_b)
            self.mock_a.seed_assistant(seed)
            # First scripted A reply after receiving B is turn2…; also queue remaining
            # Re-seed script properly: A starts with seed (already sent-ready);
            # when A receives later, use remaining scripts starting at index 0 of leftover.
            a = MockAgentAdapter(self.mock_a, AgentRole.MOCK_A)
            b = MockAgentAdapter(self.mock_b, AgentRole.MOCK_B)
            return a, b

        seed = f"MockB seed — kickoff {SEND_MARKER}"
        self.mock_a = MockChatWindow(self.root, "Mock ChatGPT (A)", script=script_a)
        self.mock_b = MockChatWindow(self.root, "Mock Cursor (B)", script=script_b[1:])
        self.mock_b.seed_assistant(seed)
        b = MockAgentAdapter(self.mock_b, AgentRole.MOCK_B)
        a = MockAgentAdapter(self.mock_a, AgentRole.MOCK_A)
        return b, a

    def _build_live_pair(self):
        self._cleanup_mocks()
        ref_a = self._selected_ref(self.win_a, AgentRole.CHATGPT)
        ref_b = self._selected_ref(self.win_b, AgentRole.CURSOR)
        if ref_a.handle == ref_b.handle:
            raise ValueError("Pick two different windows")
        a = LiveHotkeyAdapter(ref_a, AgentRole.CHATGPT)
        b = LiveHotkeyAdapter(ref_b, AgentRole.CURSOR)
        if self.who_starts.get() == "a":
            return a, b
        return b, a

    def _pause(self) -> None:
        if self.engine:
            self.engine.pause()

    def _resume(self) -> None:
        if self.engine:
            self.engine.resume()

    def _stop(self) -> None:
        if self.engine:
            self.engine.stop(reason="manual")

    def _emergency(self) -> None:
        if self.engine:
            self.engine.emergency_stop()
        self._append_log("SYS | EMERGENCY | hotkey")

    def _on_close(self) -> None:
        if self.engine:
            self.engine.stop(reason="app close")
        self.hotkey.stop()
        self._cleanup_mocks()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    BridgeApp().run()


if __name__ == "__main__":
    main()
