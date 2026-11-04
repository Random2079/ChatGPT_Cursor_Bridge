"""
ChatGPT ↔ Cursor Bridge — control panel (mock + CDP live).

Live path is CDP-only: no Alt+Tab, no OS keys, no mouse.
"""

from __future__ import annotations

from pathlib import Path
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
        launch_dir = Path(__file__).resolve().parent / "launch"
        for name in ("bridge_taskbar.ico", "app.ico"):
            ico = launch_dir / name
            if ico.is_file():
                try:
                    self.root.iconbitmap(default=str(ico))
                    break
                except tk.TclError:
                    pass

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
        # After HWND exists: tell taskbar our .ico (else pythonw icon wins on pin).
        self.root.after(50, self._apply_taskbar_identity)

    def _apply_taskbar_identity(self) -> None:
        from bridge.win_taskbar import apply_to_tk_root

        err = apply_to_tk_root(self.root, repo_root=Path(__file__).resolve().parent)
        if err:
            self._append_log(f"SYS | TASKBAR | WARN | {err}")
        else:
            self._append_log("SYS | TASKBAR | OK | custom icon + relaunch for pin")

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
        row1 = ttk.Frame(live)
        row1.pack(fill="x", padx=6, pady=4)
        ttk.Button(row1, text="Refresh chats", command=self._refresh_targets).pack(
            side="left", padx=4
        )
        ttk.Button(row1, text="Connect CDP", command=self._connect_cdp).pack(
            side="left", padx=4
        )
        ttk.Button(row1, text="Pin-test preset", command=self._apply_pin_preset).pack(
            side="left", padx=4
        )
        ttk.Button(row1, text="Prep pin-test", command=self._prep_pin_test).pack(
            side="left", padx=4
        )
        self.chrome_cdp_status = tk.StringVar(value="Chrome: ?")
        self.cursor_cdp_status = tk.StringVar(value="Cursor: ?")
        ttk.Label(row1, textvariable=self.chrome_cdp_status).pack(side="left", padx=6)
        ttk.Label(row1, textvariable=self.cursor_cdp_status).pack(side="left", padx=6)
        row2 = ttk.Frame(live)
        row2.pack(fill="x", padx=6, pady=4)
        ttk.Label(row2, text="Bridge-only ChatGPT /c/").pack(side="left")
        self.win_a = ttk.Combobox(row2, width=36, state="readonly")
        self.win_a.pack(side="left", padx=4)
        ttk.Label(row2, text="Cursor").pack(side="left")
        self.win_b = ttk.Combobox(row2, width=28, state="readonly")
        self.win_b.pack(side="left", padx=4)
        self.prep_status = tk.StringVar(value="Prep: not run")
        ttk.Label(live, textvariable=self.prep_status, wraplength=720).pack(
            fill="x", padx=8, pady=2
        )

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
                "Pick an exclusive Bridge-only /c/ chat (no auto-select). "
                "Guest /uc/ ignored. Conversation pin + draft guard. On doubt — pause."
            ),
            wraplength=740,
        ).pack(fill="x", **pad)
        ttk.Label(
            self.root,
            text=(
                "Pin-test: Preset (Live+relays=2+targets) → Prep (safe CDP prep, "
                "no auto-Start; refuses Cursor switch while another agent generates) → Start."
            ),
            wraplength=740,
        ).pack(fill="x", **pad)

        log_frame = ttk.LabelFrame(self.root, text="Exchange log")
        log_frame.pack(fill="both", expand=True, **pad)
        log_btns = ttk.Frame(log_frame)
        log_btns.pack(fill="x", padx=6, pady=(6, 0))
        ttk.Button(log_btns, text="Copy log", command=self._copy_log).pack(
            side="left", padx=2
        )
        ttk.Button(log_btns, text="Save log", command=self._save_log).pack(
            side="left", padx=2
        )
        ttk.Button(log_btns, text="Clear view", command=self._clear_log_view).pack(
            side="left", padx=2
        )
        self.log = scrolledtext.ScrolledText(log_frame, height=20, state="disabled")
        self.log.pack(fill="both", expand=True, padx=6, pady=6)

        self._refresh_targets()

    def _log_raw_text(self) -> str:
        return self.log.get("1.0", "end-1c")

    def _copy_log(self) -> None:
        from bridge.log_export import exportable_log

        text = exportable_log(self._log_raw_text())
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._append_log("SYS | LOG | copied to clipboard (sanitized)")

    def _save_log(self) -> None:
        from tkinter import filedialog

        from bridge.log_export import exportable_log

        path = filedialog.asksaveasfilename(
            title="Save Bridge log",
            defaultextension=".log",
            filetypes=[
                ("Log files", "*.log"),
                ("Text files", "*.txt"),
                ("All files", "*.*"),
            ],
            initialfile="bridge-session.log",
        )
        if not path:
            return
        text = exportable_log(self._log_raw_text())
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        self._append_log(f"SYS | LOG | saved {path}")

    def _clear_log_view(self) -> None:
        """Clear on-screen journal only — does not delete diagnostic files on disk."""

        def ui() -> None:
            self.log.configure(state="normal")
            self.log.delete("1.0", "end")
            self.log.configure(state="disabled")

        self.root.after(0, ui)
        # After clear, one breadcrumb line (timestamped via _append_log)
        self.root.after(10, lambda: self._append_log("SYS | LOG | view cleared (files untouched)"))

    def _append_log(self, line: str) -> None:
        from bridge.log_export import format_log_line, sanitize_log_text

        safe = sanitize_log_text(format_log_line(line))

        def ui() -> None:
            self.log.configure(state="normal")
            self.log.insert("end", safe + "\n")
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

        # Never auto-select ChatGPT — Bridge-only chat must be chosen explicitly.
        prev_a = self.win_a.get()
        prev_b = self.win_b.get()
        labels_a = [t.label() for t in self._chatgpt_targets]
        labels_b = [t.label() for t in self._cursor_targets]
        self.win_a["values"] = labels_a
        self.win_b["values"] = labels_b
        if prev_a in labels_a:
            self.win_a.set(prev_a)
        else:
            self.win_a.set("")
        if prev_b in labels_b:
            self.win_b.set(prev_b)
        elif labels_b:
            self.win_b.current(0)
        else:
            self.win_b.set("")
        self._append_log(
            f"SYS | CDP | chatgpt=/c/×{len(self._chatgpt_targets)} cursor×{len(self._cursor_targets)} "
            "(select Bridge-only ChatGPT explicitly)"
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
            # Steal = FG hwnd changed across paste/send (pre→post), not "user left Bridge GUI".
            from bridge.fg_guard import fg_step_logs

            assert self._fg is not None
            for status, detail, pause in fg_step_logs(self._fg, step):
                logger.log("SYS", status, detail)
                if pause and self.engine:
                    self.engine.pause()

        try:
            if self.mode.get() == "test":
                source, target = self._build_mock_pair()
            else:
                source, target = self._build_live_pair()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Bridge", str(exc))
            return

        from bridge.mock_journal import journal_for_bridge_start

        try:
            send_journal = journal_for_bridge_start(source, target, mode=self.mode.get())
        except Exception as exc:
            self._append_log(f"SYS | SEND_BLOCKED | journal unavailable: {exc}")
            messagebox.showerror("Bridge journal", str(exc))
            return
        self._append_log(f"SYS | JOURNAL | {send_journal.path}")

        if self.mode.get() == "live":
            from bridge.prep_pin_live import validate_live_start_pair

            cg = source if source.role == AgentRole.CHATGPT else target
            cu = source if source.role == AgentRole.CURSOR else target
            start_blockers = validate_live_start_pair(
                cg, cu, journal=send_journal
            )
            if start_blockers:
                for b in start_blockers:
                    self._append_log(f"SYS | START_BLOCK | {b}")
                messagebox.showerror(
                    "Bridge",
                    "Start refused (read-only checks):\n\n"
                    + "\n".join(f"• {b}" for b in start_blockers),
                )
                send_journal.close()
                self._close_live()
                return

        self.engine = BridgeEngine(
            source,
            target,
            safety=safety,
            logger=logger,
            on_state=self._on_state,
            on_fg_check=on_fg,
            send_journal=send_journal,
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
        label_a = (self.win_a.get() or "").strip()
        label_b = (self.win_b.get() or "").strip()
        if not label_a:
            raise ValueError(
                "Select an exclusive Bridge-only ChatGPT /c/ chat "
                "(no automatic first-chat binding)"
            )
        if not label_b:
            raise ValueError("Select Cursor workbench")
        ia = next(
            (i for i, t in enumerate(self._chatgpt_targets) if t.label() == label_a),
            -1,
        )
        ib = next(
            (i for i, t in enumerate(self._cursor_targets) if t.label() == label_b),
            -1,
        )
        if ia < 0 or ib < 0:
            raise ValueError("Selected CDP target no longer available — Refresh chats")
        cg = ChatGPTCdpAdapter(self._chatgpt_targets[ia])
        cu = CursorCdpAdapter(self._cursor_targets[ib])
        self._live_adapters = [cg, cu]
        self._append_log(
            f"SYS | PIN | chatgpt={cg.pinned_conversation_id} target={cg.pinned_target_id}"
        )
        if self.who_starts.get() == "a":
            return cg, cu
        return cu, cg

    def _set_cdp_badges(self, report: dict) -> None:
        chrome_ok = bool(report.get("chrome_ok"))
        cursor_ok = bool(report.get("cursor_ok"))
        self.chrome_cdp_status.set(
            f"Chrome: {report.get('chrome_status') or ('OK' if chrome_ok else '—')}"
        )
        self.cursor_cdp_status.set(
            f"Cursor: {report.get('cursor_status') or ('OK' if cursor_ok else '—')}"
        )

    def _apply_pin_preset(self) -> None:
        """GUI-only: Live CDP, max_relays=2, select Bridge test + Cursor Agents. No Start."""
        self.mode.set("live")
        self.max_relays.set(2)
        self.who_starts.set("a")
        self._refresh_targets()
        import re

        # Prefer Bridge test ChatGPT
        for i, t in enumerate(self._chatgpt_targets):
            if re.search(r"bridge\s*test", t.title or "", re.I):
                self.win_a.current(i)
                break
        else:
            self.win_a.set("")
            self._append_log("SYS | PRESET | Bridge test ChatGPT not in list — Connect/Refresh")
        for i, t in enumerate(self._cursor_targets):
            if "agent" in t.title.lower():
                self.win_b.current(i)
                break
        self.prep_status.set("Preset: Live CDP · max_relays=2 · targets selected if found")
        self._append_log("SYS | PRESET | Live CDP max_relays=2 (Start not pressed)")

    def _prep_pin_test(self) -> None:
        """Safe CDP prep: diagnose, optional agent switch/seed. Never starts bridge."""
        try:
            from bridge.durable_submit import find_progress_blocker
            from bridge.prep_pin_live import diagnose_pin_prep, run_prep
            blocked = find_progress_blocker()
            if blocked:
                self._append_log(f"SYS | SEND_BLOCKED | {blocked}")
                self.prep_status.set("SEND_BLOCKED — resolve journal before Prep")
                messagebox.showwarning(
                    "Prep pin-test",
                    "Send journal blocks progress until resolved.\n\n"
                    f"{blocked}\n\n"
                    "Resolve with: python -m bridge.send_journal resolve …",
                )
                return

            self._apply_pin_preset()
            # If another agent is busy, only diagnose — do not switch/seed cursor
            diag = diagnose_pin_prep()
            for b in diag.blockers:
                self._append_log(f"SYS | PREP_BLOCK | {b}")
            for n in diag.notes:
                self._append_log(f"SYS | PREP | {n}")

            if diag.composer_blockers:
                self.prep_status.set("PREP_BLOCK: " + "; ".join(diag.composer_blockers))
                messagebox.showwarning(
                    "Prep pin-test",
                    "PREP_BLOCK — preparation stopped. Drafts were preserved.\n\n"
                    + "\n".join(diag.composer_blockers),
                )
                return

            interrupt = any("refusing auto-switch" in b for b in diag.blockers)
            if interrupt:
                self.prep_status.set(
                    "BLOCKED: Cursor busy on another agent — wait IDLE, then Prep again"
                )
                messagebox.showwarning(
                    "Prep pin-test",
                    "Cannot auto-switch to Bridge test protocol while another agent "
                    "is generating (Stop visible).\n\n"
                    "Wait until that agent is IDLE, then click Prep pin-test again.\n"
                    "Bridge will not interrupt it.",
                )
                return

            if not messagebox.askyesno(
                "Prep pin-test",
                "Run safe prep?\n"
                "• Select Cursor «Bridge test protocol» if IDLE\n"
                "• Seed ChatGPT «Bridge test» with [[BRIDGE:SEND]] if missing\n"
                "• Does NOT Start the bridge\n"
                "• Does NOT touch personal ChatGPT chats",
            ):
                self.prep_status.set("Prep: cancelled")
                return

            report = run_prep(
                switch_cursor_agent=True,
                send_chatgpt_seed=True,
                send_cursor_seed=False,
            )
            for line in report.notes:
                self._append_log(f"SYS | PREP | {line}")
            for b in report.blockers:
                self._append_log(f"SYS | PREP_BLOCK | {b}")
            for a in report.actions_done:
                self._append_log(f"SYS | PREP_ACTION | {a}")
            self._refresh_targets()
            self._apply_pin_preset()
            if report.ok:
                self.prep_status.set("Prep OK — press Start when ready (max_relays=2)")
                messagebox.showinfo(
                    "Prep pin-test",
                    "Prep looks ready.\nPress Start for one live run (max 2 relays).\n"
                    "Keep personal ChatGPT in another tab.",
                )
            else:
                self.prep_status.set(
                    "Prep incomplete: " + ("; ".join(report.blockers[:2]) or "see log")
                )
                messagebox.showwarning(
                    "Prep pin-test",
                    "Prep unfinished:\n" + "\n".join(report.blockers[:6] or report.notes[:4]),
                )
        except Exception as exc:  # noqa: BLE001
            self.prep_status.set(f"Prep error: {exc}")
            self._append_log(f"SYS | PREP | ERROR {exc}")
            messagebox.showerror("Prep pin-test", str(exc))

    def _connect_cdp(self) -> None:
        """Probe :9222/:9226; start Bridge Chrome if needed; Cursor only after confirm."""
        try:
            from bridge.cdp.launch import (
                diagnose_cursor,
                ensure_cdp_ready,
                start_cursor_with_cdp,
            )

            report = ensure_cdp_ready(log=self._append_log)
            for line in report.get("notes") or []:
                self._append_log(f"SYS | CDP_LAUNCH | {line}")
            self._set_cdp_badges(report)

            diag = report.get("cursor_diag") or diagnose_cursor()
            action = diag.get("action")

            if action == "offer_start":
                if messagebox.askyesno(
                    "Cursor CDP",
                    (diag.get("message") or "")
                    + "\n\nЗапустить Cursor с --remote-debugging-port=9226?\n"
                    "(Bridge не трогает уже открытые процессы.)",
                ):
                    launched = start_cursor_with_cdp(log=self._append_log)
                    if launched.get("error"):
                        self._append_log(f"SYS | CDP_LAUNCH | {launched['error']}")
                        messagebox.showwarning("Cursor CDP", launched["error"][:800])
                    else:
                        self._append_log(
                            "SYS | CDP_LAUNCH | Cursor start requested; probing…"
                        )
                    report = ensure_cdp_ready(
                        start_chrome_if_needed=False, log=self._append_log
                    )
                    self._set_cdp_badges(report)
                    for line in report.get("notes") or []:
                        self._append_log(f"SYS | CDP_LAUNCH | {line}")

            elif action == "offer_restart":
                # Never kill. User must close Cursor manually, then we may start CDP build.
                if messagebox.askyesno(
                    "Cursor CDP — нужен перезапуск",
                    (diag.get("message") or "")
                    + "\n\nШаги:\n"
                    "1) Сохрани работу в Cursor\n"
                    "2) Закрой Cursor сам (File → Exit / крестик)\n"
                    "3) Нажми Yes — Bridge проверит, что процесса нет, "
                    "и запустит Cursor С CDP\n\n"
                    "No — только оставить подсказку. Bridge НИЧЕГО не убивает.",
                ):
                    launched = start_cursor_with_cdp(log=self._append_log)
                    if launched.get("error"):
                        self._append_log(f"SYS | CDP_LAUNCH | {launched['error']}")
                        messagebox.showwarning("Cursor CDP", launched["error"][:800])
                    report = ensure_cdp_ready(
                        start_chrome_if_needed=False, log=self._append_log
                    )
                    self._set_cdp_badges(report)
                    for line in report.get("notes") or []:
                        self._append_log(f"SYS | CDP_LAUNCH | {line}")

            if report.get("chrome_ok") or report.get("cursor_ok"):
                self._refresh_targets()
            if not report.get("chrome_ok") or not report.get("cursor_ok"):
                # Soft notice only if still incomplete after dialogs
                if action is None:
                    messagebox.showwarning(
                        "CDP",
                        "\n".join(report.get("notes") or ["CDP incomplete"])[:800],
                    )
        except Exception as exc:  # noqa: BLE001
            self.chrome_cdp_status.set("Chrome: error")
            self.cursor_cdp_status.set("Cursor: error")
            self._append_log(f"SYS | CDP_LAUNCH | ERROR {exc}")
            messagebox.showerror("CDP", str(exc))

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
        try:
            from bridge.cdp.launch import stop_owned_bridge_chrome

            stop_owned_bridge_chrome(log=self._append_log)
        except Exception as exc:  # noqa: BLE001
            try:
                self._append_log(f"SYS | chrome teardown diagnostic: {exc}")
            except Exception:  # noqa: BLE001
                pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    BridgeApp().run()


if __name__ == "__main__":
    main()
