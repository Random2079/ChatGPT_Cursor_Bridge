"""
ChatGPT ↔ Cursor Bridge — control panel (mock + CDP live).

Live path is CDP-only: no Alt+Tab, no OS keys, no mouse.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from bridge.adapters.base import AgentRole
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.cdp_cursor import CursorCdpAdapter
from bridge.adapters.mock import MockAgentAdapter, MockChatWindow
from bridge.adapters.simple_mock import demo_pair_limit3
from bridge.cdp.discover import list_chatgpt_chats, list_cursor_workbenches
from bridge.engine import BridgeEngine, BridgeState
from bridge.fg_guard import FgGuard
from bridge.hotkeys import EmergencyHotkey
from bridge.logging_util import BridgeLogger
from bridge.markers import SEND_MARKER, STOP_MARKER
from bridge.safety import SafetyConfig


class BridgeApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("ChatGPT ↔ Cursor Bridge (CDP)")
        self.root.geometry("780x600")
        self.root.minsize(700, 520)

        self.engine: BridgeEngine | None = None
        self.mock_a = None
        self.mock_b = None
        self._chatgpt_targets: list = []
        self._cursor_targets: list = []
        self._live_adapters: list = []
        self._fg: FgGuard | None = None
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
        ttk.Radiobutton(top, text="Test mock", variable=self.mode, value="test").grid(
            row=0, column=1, sticky="w"
        )
        ttk.Radiobutton(top, text="Live CDP", variable=self.mode, value="live").grid(
            row=0, column=2, sticky="w"
        )

        ttk.Label(top, text="Who starts").grid(row=1, column=0, sticky="w")
        self.who_starts = tk.StringVar(value="a")
        ttk.Radiobutton(top, text="ChatGPT", variable=self.who_starts, value="a").grid(
            row=1, column=1, sticky="w"
        )
        ttk.Radiobutton(top, text="Cursor", variable=self.who_starts, value="b").grid(
            row=1, column=2, sticky="w"
        )

        ttk.Label(top, text="Max relays").grid(row=2, column=0, sticky="w")
        self.max_relays = tk.IntVar(value=3)
        ttk.Spinbox(top, from_=1, to=50, textvariable=self.max_relays, width=6).grid(
            row=2, column=1, sticky="w"
        )

        live = ttk.LabelFrame(self.root, text="CDP binding (Chrome 9222 / Cursor 9226)")
        live.pack(fill="x", **pad)
        ttk.Button(live, text="Refresh chats", command=self._refresh_targets).pack(
            side="left", padx=6, pady=6
        )
        ttk.Label(live, text="ChatGPT /c/").pack(side="left")
        self.win_a = ttk.Combobox(live, width=40, state="readonly")
        self.win_a.pack(side="left", padx=4)
        ttk.Label(live, text="Cursor").pack(side="left")
        self.win_b = ttk.Combobox(live, width=28, state="readonly")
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

        ttk.Label(
            self.root,
            text=(
                f"Background CDP only. Markers {SEND_MARKER} / {STOP_MARKER}. "
                "Guest /uc/ tabs ignored. On doubt — pause."
            ),
            wraplength=740,
        ).pack(fill="x", **pad)

        log_frame = ttk.LabelFrame(self.root, text="Exchange log")
        log_frame.pack(fill="both", expand=True, **pad)
        self.log = scrolledtext.ScrolledText(log_frame, height=20, state="disabled")
        self.log.pack(fill="both", expand=True, padx=6, pady=6)

        self._refresh_targets()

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

    def _refresh_targets(self) -> None:
        try:
            self._chatgpt_targets = list_chatgpt_chats(9222)
        except Exception as exc:  # noqa: BLE001
            self._chatgpt_targets = []
            self._append_log(f"SYS | CDP | ChatGPT list failed: {exc}")
        try:
            self._cursor_targets = list_cursor_workbenches(9226)
        except Exception as exc:  # noqa: BLE001
            self._cursor_targets = []
            self._append_log(f"SYS | CDP | Cursor list failed: {exc}")

        self.win_a["values"] = [t.label() for t in self._chatgpt_targets]
        self.win_b["values"] = [t.label() for t in self._cursor_targets]
        if self._chatgpt_targets:
            self.win_a.current(0)
        if self._cursor_targets:
            self.win_b.current(0)
        self._append_log(
            f"SYS | CDP | chatgpt=/c/×{len(self._chatgpt_targets)} cursor×{len(self._cursor_targets)}"
        )

    def _cleanup_mocks(self) -> None:
        for m in (self.mock_a, self.mock_b):
            if m is not None:
                try:
                    m.destroy()
                except Exception:
                    pass
        self.mock_a = self.mock_b = None

    def _close_live(self) -> None:
        for ad in self._live_adapters:
            try:
                ad.close()
            except Exception:
                pass
        self._live_adapters = []

    def _start(self) -> None:
        if self.engine and self.engine.state == BridgeState.RUNNING:
            return
        try:
            max_r = max(1, min(50, int(self.max_relays.get())))
        except (TypeError, ValueError):
            max_r = 3

        self._close_live()
        safety = SafetyConfig(max_relays=max_r)
        self._fg = FgGuard()
        logger = BridgeLogger(on_line=self._append_log)

        def on_fg(step: str) -> None:
            assert self._fg is not None
            if not self._fg.check(step):
                logger.log("SYS", "FG_CHANGE", self._fg.events[-1])
                if self.engine:
                    self.engine.pause()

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
            on_fg_check=on_fg,
        )
        self.engine.start(bootstrap_from_source=True)

    def _build_mock_pair(self):
        self._cleanup_mocks()
        # Prefer headless pair if tk mock windows unavailable
        try:
            from bridge.markers import SEND_MARKER as SM

            self.mock_a = MockChatWindow(
                self.root, "Mock ChatGPT", script=[f"A2 {SM}"], generate_delay=0.3
            )
            self.mock_b = MockChatWindow(
                self.root, "Mock Cursor", script=[f"B1 {SM}", f"B2 {SM}"], generate_delay=0.3
            )
            self.mock_a.seed_assistant(f"A seed {SM}")
            a = MockAgentAdapter(self.mock_a, AgentRole.MOCK_A)
            b = MockAgentAdapter(self.mock_b, AgentRole.MOCK_B)
            return (a, b) if self.who_starts.get() == "a" else (b, a)
        except Exception:
            a, b = demo_pair_limit3()
            return (a, b) if self.who_starts.get() == "a" else (b, a)

    def _build_live_pair(self):
        if not self._chatgpt_targets or not self._cursor_targets:
            self._refresh_targets()
        ia, ib = self.win_a.current(), self.win_b.current()
        if ia < 0 or ib < 0:
            raise ValueError("Select ChatGPT /c/ chat and Cursor workbench")
        cg = ChatGPTCdpAdapter(self._chatgpt_targets[ia])
        cu = CursorCdpAdapter(self._cursor_targets[ib])
        self._live_adapters = [cg, cu]
        if self.who_starts.get() == "a":
            return cg, cu
        return cu, cg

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
        self._close_live()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    BridgeApp().run()


if __name__ == "__main__":
    main()
