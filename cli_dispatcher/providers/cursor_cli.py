"""Cursor Agent CLI — subscription auth via `agent` / `cursor-agent`."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

from cli_dispatcher.cli_events import CliEvent, normalize_cursor_event, turn_result_event
from cli_dispatcher.model_info import UNKNOWN, extract_model_from_event, read_cursor_env_model
from cli_dispatcher.providers.base import OnDelta, OnEvent, OnStatus, TurnResult
from cli_dispatcher.stream_watch import DEFAULT_IDLE_TIMEOUT_S, iter_stdout_lines

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _direct_windows_runtime(entry: str) -> list[str] | None:
    """Use the installed official Node entry directly, not CMD argument expansion."""
    if os.name != "nt":
        return None
    parent = Path(entry).parent
    candidates = [parent]
    versions = parent / "versions"
    if versions.is_dir():
        candidates.extend(sorted((p for p in versions.iterdir() if p.is_dir() and re.fullmatch(r'\d{4}\.\d{2}\.\d{2}-[A-Za-z0-9]+', p.name)),
                                 key=lambda p: p.name, reverse=True))
    for folder in candidates:
        node, main = folder / "node.exe", folder / "index.js"
        if node.is_file() and main.is_file():
            return [str(node), str(main)]
    return None


def find_agent_cmd() -> list[str] | None:
    env = os.environ.get("CURSOR_AGENT_PATH")
    if env and Path(env).is_file():
        return [env] if env.lower().endswith(".exe") else (_direct_windows_runtime(env) or ["cmd.exe", "/c", env])

    which = shutil.which("agent") or shutil.which("cursor-agent")
    if which:
        if which.lower().endswith(".cmd") or which.lower().endswith(".bat"):
            return _direct_windows_runtime(which) or ["cmd.exe", "/c", which]
        return [which]

    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for rel in (
        local / "cursor-agent" / "agent.cmd",
        local / "Programs" / "cursor" / "resources" / "app" / "bin" / "cursor-agent.cmd",
    ):
        if rel.is_file():
            return _direct_windows_runtime(str(rel)) or ["cmd.exe", "/c", str(rel)]
    return None


class CursorCliProvider:
    name = "Cursor"

    def __init__(
        self,
        workspace: Path,
        *,
        timeout: float = 0,
        idle_timeout: float = DEFAULT_IDLE_TIMEOUT_S,
        model: str | None = None,
    ) -> None:
        self.workspace = workspace
        self.timeout = timeout
        self.idle_timeout = idle_timeout
        self.model_override: str | None = (model or "").strip() or None
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self.last_model: str | None = None

    def set_model_override(self, model: str | None) -> None:
        self.model_override = (model or "").strip() or None

    def configured_model(self) -> str | None:
        return self.model_override or read_cursor_env_model()

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
        if proc and proc.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=5,
                )
            else:
                proc.terminate()

    def execute(
        self,
        prompt: str,
        *,
        session_id: str | None = None,
        on_delta: OnDelta | None = None,
        on_status: OnStatus | None = None,
        on_event: OnEvent | None = None,
        should_stop: Callable[[], bool] | None = None,
        workspace: Path | None = None,
        idle_timeout: float | None = None,
        model: str | None = "auto",
        on_process_start: Callable[[], None] | None = None,
    ) -> TurnResult:
        """Real edit/default agent: omit ``--mode``, model auto, never force/yolo."""
        return self.send(
            prompt,
            session_id=session_id,
            on_delta=on_delta,
            on_status=on_status,
            on_event=on_event,
            should_stop=should_stop,
            workspace=workspace,
            mode="execute",
            force=False,
            idle_timeout=idle_timeout,
            model=(model or "auto").strip() or "auto",
            auto_review=True,
            on_process_start=on_process_start,
        )

    def send(
        self,
        prompt: str,
        *,
        session_id: str | None,
        on_delta: OnDelta | None = None,
        on_status: OnStatus | None = None,
        on_event: OnEvent | None = None,
        should_stop: Callable[[], bool] | None = None,
        workspace: Path | None = None,
        mode: str = "ask",
        force: bool = True,
        idle_timeout: float | None = None,
        model: str | None = None,
        auto_review: bool = False,
        on_process_start: Callable[[], None] | None = None,
    ) -> TurnResult:
        base = find_agent_cmd()
        if base is None:
            err = "Cursor agent CLI not found (agent / cursor-agent)"
            if on_event:
                on_event(turn_result_event(provider=self.name, text="", error=err, stopped=False, elapsed_s=0.0))
            return TurnResult(text="", error=err, model=UNKNOWN, outcome="error")

        cwd = workspace or self.workspace
        from bridge import host_send_gate
        automatic = host_send_gate.is_automatic_cursor_cli(prompt, cwd, session_id)
        if automatic and not cwd.is_dir():
            return TurnResult(text="", error="Cursor CLI workspace unavailable", outcome="error")
        if not automatic:
            cwd.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        mode_key = (mode or "ask").strip().lower()
        is_execute = mode_key in ("execute", "agent", "edit")
        # Execute/edit never uses --force / yolo; ask/plan keep caller force flag.
        use_force = bool(force) and not is_execute
        if (is_execute or automatic) and os.name == "nt" and Path(base[0]).name.lower() in ("cmd.exe", "powershell.exe", "pwsh.exe"):
            return TurnResult(text="", error="Direct Cursor runtime required", outcome="error")
        if automatic and (mode_key != "ask" or force or auto_review):
            return TurnResult(text="", error="Cursor CLI auto-transfer requires Ask mode", outcome="error")
        pass_model = (model or "").strip() or self.model_override
        if is_execute and not pass_model:
            pass_model = "auto"
        reported: str | None = pass_model or read_cursor_env_model()
        self.last_model = reported
        idle = self.idle_timeout if idle_timeout is None else idle_timeout

        if on_event:
            on_event(
                CliEvent(
                    "stage",
                    f"CLI started · mode={'default-agent' if is_execute else mode_key}",
                    provider=self.name,
                )
            )
            on_event(CliEvent("status", "model", reported or UNKNOWN, provider=self.name))

        cmd = [
            *base,
            "-p",
            *([] if automatic else ["--trust"]),
            "--output-format",
            "stream-json",
            "--workspace",
            str(cwd),
        ]
        # Default CLI agent/edit = omit --mode (do not invent --mode agent).
        if not is_execute:
            use_mode = mode_key if mode_key in ("ask", "plan") else "ask"
            cmd.extend(["--mode", use_mode])
        else:
            use_mode = "default-agent"

        # Safe task / execute: never yolo. Sandbox flag only where platform supports it.
        # Windows Cursor CLI rejects ``--sandbox enabled`` — omit there (ask/plan fix).
        if use_force:
            cmd.insert(len(base) + 1, "--force")
        elif os.name != "nt":
            cmd.extend(["--sandbox", "enabled"])
        if auto_review or is_execute:
            cmd.append("--auto-review")
        if pass_model:
            cmd.extend(["--model", pass_model])
        resume_id = None
        if session_id:
            from cli_dispatcher.cursor_cli_sessions import require_resume_session_id
            resume_id = require_resume_session_id(session_id)
            cmd.extend(["--resume", resume_id])
        if automatic:
            cmd.append("--")
        cmd.append(prompt)
        # ACP pair may already have consumed the permit (acp_pair.py) before agent -p.
        if not automatic:
            if host_send_gate.submit_already_open(prompt):
                host_send_gate.assert_submit_open(prompt)
            else:
                host_send_gate.assert_granted_submit(prompt)

        if on_status:
            on_status(
                f"Cursor agent → {use_mode}"
                f"{' force' if use_force else ' no-force'}"
                f"{' auto-review' if (auto_review or is_execute) else ''}"
                f" · {'resume ' + session_id if session_id else 'new chat'}"
            )

        events: list[dict] = []
        chunks: list[str] = []
        chat_id = None
        stopped = False
        err: str | None = None
        result_text = ""
        code = None
        outcome = "ok"
        got_result = False
        deadline = t0 + self.timeout if self.timeout else float('inf')
        exit_deadline = float('inf')
        unconfirmed_pid = None
        process_options = {}
        launch = host_send_gate.cursor_process_launch(prompt, cwd)
        if automatic:
            launch = host_send_gate.cursor_process_launch(prompt, cwd, resume_id)
            process_options["env"] = {k: v for k, v in os.environ.items()
                                      if k.upper() not in ("CURSOR_API_KEY", "CURSOR_AUTH_TOKEN")}
            process_options["stdin"] = subprocess.DEVNULL

        with launch:
            if should_stop and should_stop():
                return TurnResult(text='', session_id=resume_id, stopped=True, outcome='stopped')
            if on_process_start:
                on_process_start()
            proc = subprocess.Popen(
                cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW,
                **process_options,
            )
        with self._lock:
            self._proc = proc

        stderr_tail: deque[str] = deque(maxlen=32)

        def drain_stderr() -> None:
            if proc.stderr is not None:
                try:
                    while isinstance(chunk := proc.stderr.read(1024), str) and chunk:
                        stderr_tail.append(chunk)
                except (OSError, ValueError):
                    pass

        stderr_reader = threading.Thread(target=drain_stderr, name='cursor-cli-stderr', daemon=True)
        stderr_reader.start()

        def interrupted():
            return (bool(should_stop and should_stop())
                    or time.monotonic() >= min(deadline, exit_deadline))

        try:
            assert proc.stdout is not None
            for line in iter_stdout_lines(
                proc.stdout,
                idle_timeout=idle,
                should_stop=interrupted,
                on_idle=lambda: True,
                process_exited=lambda: proc.poll() is not None,
            ):
                if should_stop and should_stop():
                    stopped = True
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                events.append(ev)
                ev_model = extract_model_from_event(ev)
                if ev_model:
                    reported = ev_model
                    self.last_model = reported
                    if on_event:
                        on_event(CliEvent("status", "model", reported, provider=self.name))
                if on_event:
                    ne = normalize_cursor_event(ev, provider=self.name)
                    if ne:
                        on_event(ne)
                et = ev.get("type")
                if et == "system" and ev.get("subtype") == "init":
                    if ev.get("session_id"):
                        chat_id = str(ev["session_id"])
                        if resume_id and chat_id != resume_id:
                            outcome = "error"
                            self.stop()
                            break
                        if on_status:
                            on_status(f"session={chat_id}")
                elif et == "assistant":
                    msg = ev.get("message") or {}
                    for part in msg.get("content") or []:
                        if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                            t = str(part["text"])
                            if chunks and t.startswith("".join(chunks)):
                                delta = t[len("".join(chunks)) :]
                                if delta:
                                    chunks.append(delta)
                                    if on_delta:
                                        on_delta(delta)
                            else:
                                chunks.append(t)
                                if on_delta:
                                    on_delta(t)
                elif et == "result":
                    exit_deadline = min(exit_deadline, time.monotonic() + 5)
                    got_result = True
                    if ev.get("session_id"):
                        chat_id = str(ev["session_id"])
                        if automatic and chat_id != resume_id:
                            outcome = "error"
                            self.stop()
                            break
                    if ev.get("result"):
                        result_text = str(ev["result"])
                    if ev.get("is_error"):
                        err = str(ev.get("result") or "cursor agent error")
                        outcome = "error"
            exit_deadline = min(exit_deadline, time.monotonic() + 5)
            while not stopped and not interrupted():
                try:
                    code = proc.wait(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
            stopped = stopped or bool(should_stop and should_stop())
            if code is None:
                outcome = "stopped" if stopped else "uncertain"
                if not stopped:
                    err = (f"Исчерпан лимит выполнения CursorCLI ({self.timeout:g} с)"
                           if deadline <= exit_deadline else "CursorCLI не завершил процесс после окончания вывода")
                try:
                    self.stop()
                    code = proc.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    unconfirmed_pid = proc.pid
                    outcome = "uncertain"
                    err = f"{err or 'CursorCLI остановлен'}. Завершение процесса не подтверждено"
            stderr_reader.join(timeout=0.5)
            if code not in (0, None) and not stopped and outcome != "uncertain":
                err = err or ("".join(stderr_tail).strip() or f"agent exit {code}")
                outcome = "error"
        except (BrokenPipeError, ConnectionResetError, OSError) as exc:
            outcome = "disconnect"
            err = (
                f"Connection broken: {exc}. "
                f"Session kept ({chat_id or 'none'}). Manual Resume only — no auto-retry."
            )
            if on_event:
                on_event(CliEvent("error", "disconnect", err, provider=self.name))
            self.stop()
        except Exception as exc:  # noqa: BLE001
            outcome = "uncertain"
            err = str(exc)
            self.stop()
        finally:
            with self._lock:
                self._proc = None

        text = (result_text or "".join(chunks)).strip()
        elapsed = time.monotonic() - t0
        if resume_id and (chat_id and chat_id != resume_id or outcome == "ok" and not chat_id) and not stopped:
            # Official resume must keep the same session. Never treat a new id as success.
            outcome = "error"
            err = (
                f"Resume fail-closed: запрошен {resume_id}, CLI вернул {chat_id or 'нет ID'}. "
                "Новая сессия автоматически не принимается."
            )
            text = ""
        if stopped and unconfirmed_pid is None:
            outcome = "stopped"
        elif automatic and outcome == "ok" and (not got_result or not text):
            outcome = "uncertain"
            err = "Cursor CLI did not return a completed answer"
        elif outcome == "ok" and err and not text:
            outcome = "error"
        if on_event:
            on_event(
                turn_result_event(
                    provider=self.name,
                    text=text,
                    error=err if not text or outcome in ("stalled", "disconnect") else None,
                    stopped=stopped,
                    elapsed_s=elapsed,
                )
            )
        keep_err = bool(err) and (
            not text or outcome in ("stalled", "disconnect", "uncertain", "error")
        )
        return TurnResult(
            text=text,
            session_id=resume_id if resume_id and chat_id != resume_id else chat_id,
            raw_events=events,
            exit_code=code,
            unconfirmed_pid=unconfirmed_pid,
            stopped=stopped,
            error=err if keep_err else None,
            model=reported or UNKNOWN,
            outcome=outcome,
        )
