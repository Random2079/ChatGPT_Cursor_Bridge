"""OpenAI Codex CLI — subscription auth, no paid API key."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

from cli_dispatcher.cli_events import CliEvent, normalize_codex_event, turn_result_event
from cli_dispatcher.model_info import UNKNOWN, extract_model_from_event, read_codex_config_model
from cli_dispatcher.providers.base import OnDelta, OnEvent, OnStatus, TurnResult
from cli_dispatcher.stream_watch import DEFAULT_IDLE_TIMEOUT_S, iter_stdout_lines

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_EXIT_GRACE_S = 5.0
DEFAULT_BUDGET_S = 0


def find_codex_exe() -> Path | None:
    env = os.environ.get("CODEX_CLI_PATH")
    if env and Path(env).is_file():
        return Path(env)
    which = shutil.which("codex")
    if which:
        return Path(which)
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "OpenAI" / "Codex" / "bin"
    if root.is_dir():
        candidates = sorted(root.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
        if candidates:
            return candidates[0]
    return None


class CodexCliProvider:
    name = "Codex"

    def __init__(
        self,
        workspace: Path,
        *,
        timeout: float = DEFAULT_BUDGET_S,
        idle_timeout: float = DEFAULT_IDLE_TIMEOUT_S,
        model: str | None = None,
        sandbox: str = "read-only",
        approve_for_me: bool = False,
    ) -> None:
        self.workspace = workspace
        self.timeout = timeout
        self.idle_timeout = idle_timeout
        self.model_override: str | None = (model or "").strip() or None
        if sandbox not in ("read-only", "workspace-write"):
            raise ValueError("Unsupported Codex sandbox")
        self.sandbox = sandbox
        self.approve_for_me = bool(approve_for_me)
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self.last_model: str | None = None

    def set_model_override(self, model: str | None) -> None:
        self.model_override = (model or "").strip() or None

    def configured_model(self) -> str | None:
        return self.model_override or read_codex_config_model()

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
        if proc and proc.poll() is None:
            if os.name == "nt":
                try:
                    subprocess.run(
                        ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=_EXIT_GRACE_S,
                        check=False,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass  # The turn's final wait records an unconfirmed exit.
            else:
                proc.terminate()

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
        mode: str | None = None,  # noqa: ARG002
        force: bool = False,  # noqa: ARG002
        idle_timeout: float | None = None,
        model: str | None = None,
        on_budget_warning: Callable[[], None] | None = None,
        on_process: Callable[[int], None] | None = None,
        on_partial: Callable[[str], None] | None = None,
        images: list[str] | None = None,
    ) -> TurnResult:
        exe = find_codex_exe()
        if exe is None:
            err = "codex.exe not found (OpenAI Codex CLI)"
            if on_event:
                on_event(turn_result_event(provider=self.name, text="", error=err, stopped=False, elapsed_s=0.0))
            return TurnResult(text="", error=err, model=UNKNOWN, outcome="error")

        cwd = workspace or self.workspace
        cwd.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        use_model = (model or "").strip() or self.model_override or read_codex_config_model()
        reported: str | None = use_model
        self.last_model = reported
        idle = self.idle_timeout if idle_timeout is None else idle_timeout
        # Explicit override for this call (arg or provider setting) → pass -m
        pass_model = (model or "").strip() or self.model_override

        if on_event:
            on_event(CliEvent("stage", "CLI started", provider=self.name))
            on_event(
                CliEvent(
                    "status",
                    "model",
                    reported or UNKNOWN,
                    provider=self.name,
                )
            )

        exec_opts = [
            str(exe),
            "exec",
            "--json",
            "--color",
            "never",
            "--skip-git-repo-check",
            "-C",
            str(cwd),
        ]
        if self.approve_for_me:
            exec_opts.append("--approve-for-me")
        else:
            exec_opts.extend(["--sandbox", self.sandbox])
        if pass_model:
            exec_opts.extend(["-m", pass_model])
        # Visual attachments. `--image <FILE>...` is variadic and would swallow the prompt,
        # so every image uses the explicit `--image=<path>` form.
        for image in (images or []):
            exec_opts.append(f"--image={image}")
        if session_id:
            cmd = [*exec_opts, "resume", session_id, prompt]
        else:
            cmd = [*exec_opts, prompt]

        if on_status:
            on_status(f"Codex CLI → {'resume ' + session_id if session_id else 'new thread'}")

        events: list[dict] = []
        parts: list[str] = []
        final_parts: list[str] = []
        partial_messages: dict[str, str] = {}
        thread_id = session_id
        stopped = False
        err: str | None = None
        outcome = "ok"
        turn_started = False
        exit_deadline = None
        saw_phase = False
        saw_final_answer = False
        saw_unphased_answer = False
        failed_turn = False
        confirmed_success = False
        deadline = t0 + self.timeout if self.timeout else float('inf')
        warning_sent = False
        interrupted_process = False
        unconfirmed_pid = None
        exit_code = None
        exit_diagnostics: dict[str, int | str] = {}

        def turn_confirmed() -> bool:
            has_final = saw_final_answer if saw_phase else saw_unphased_answer
            return (
                exit_diagnostics.get('terminal_event') == 'turn.completed'
                and has_final
                and not failed_turn
            )

        def mark_exit_event(name: str) -> None:
            exit_diagnostics.setdefault(name, round((time.monotonic() - t0) * 1000))

        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        with self._lock:
            self._proc = proc
        exit_diagnostics['pid'] = proc.pid

        def observe_exit(code: int) -> None:
            mark_exit_event('exit_observed_ms')
            exit_diagnostics['exit_code'] = code

        def process_exited() -> bool:
            code = proc.poll()
            if code is None:
                return False
            observe_exit(code)
            return True

        stderr_lines: deque[str] = deque(maxlen=80)

        def drain_stderr() -> None:
            if proc.stderr is not None:
                try:
                    for line in proc.stderr:
                        stderr_lines.append(line)
                except OSError:
                    pass

        stderr_reader = threading.Thread(target=drain_stderr, daemon=True)
        stderr_reader.start()

        def interrupted() -> bool:
            nonlocal warning_sent
            now = time.monotonic()
            if (bool(should_stop and should_stop()) or now >= deadline
                    or (exit_deadline is not None and now >= exit_deadline)):
                return True
            if turn_started and exit_deadline is None and on_budget_warning and not warning_sent and deadline-now <= 60:
                warning_sent = True
                on_budget_warning()
            return False

        def interrupt_process():
            nonlocal interrupted_process
            interrupted_process = True
            mark_exit_event('cleanup_started_ms')
            try:
                process_exited()
            except OSError:
                pass
            try:
                self.stop()
            except OSError:
                pass

        def keep_waiting_on_idle() -> bool:
            detail = ("Waiting for CLI exit" if exit_deadline else
                      "Turn active; no stdout" if turn_started else "Waiting for CLI activity")
            if on_event:
                on_event(CliEvent("status", "CLI quiet", detail, provider=self.name))
            if on_status:
                on_status(detail)
            return True

        try:
            if on_process:
                on_process(proc.pid)
            assert proc.stdout is not None
            for line in iter_stdout_lines(
                proc.stdout,
                idle_timeout=idle,
                should_stop=interrupted,
                on_idle=keep_waiting_on_idle,
                process_exited=process_exited,
                on_eof=lambda: mark_exit_event('stdout_eof_ms'),
            ):
                if interrupted():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                events.append(ev)
                et = ev.get("type")
                if et in ("turn.completed", "turn.failed"):
                    exit_diagnostics.setdefault('terminal_event', et)
                    mark_exit_event('terminal_ms')
                ev_model = extract_model_from_event(ev)
                if ev_model:
                    reported = ev_model
                    self.last_model = reported
                    if on_event:
                        on_event(CliEvent("status", "model", reported, provider=self.name))
                if on_event:
                    ne = normalize_codex_event(ev, provider=self.name)
                    if ne:
                        on_event(ne)
                if et in ("turn.started", "item.started", "item.updated", "item.completed"):
                    turn_started = True
                elif et in ("turn.completed", "turn.failed"):
                    turn_started = True
                    exit_deadline = exit_deadline or (time.monotonic() + _EXIT_GRACE_S)
                if et == "thread.started" and ev.get("thread_id"):
                    thread_id = str(ev["thread_id"])
                    if on_status:
                        on_status(f"session={thread_id}")
                elif et in ("item.started", "item.updated", "item.completed"):
                    item = ev.get("item") or {}
                    if item.get("type") == "agent_message":
                        item_id = item.get("id")
                        item_id = item_id if isinstance(item_id, str) else ''
                        text = str(item.get("text") or '')
                        phase = item.get("phase")
                        phase = phase.strip() if isinstance(phase, str) else ''
                        if phase:
                            saw_phase = True
                        if et == "item.completed":
                            text = text or partial_messages.get(item_id, '')
                            partial_messages.pop(item_id, None)
                            if text:
                                parts.append(text)
                                if phase == "final_answer":
                                    saw_final_answer = True
                                    final_parts.append(text)
                                elif not phase:
                                    saw_unphased_answer = True
                                if on_delta:
                                    on_delta(text if len(parts) == 1 else "\n" + text)
                        elif item_id and text:
                            partial_messages[item_id] = text
                        if on_partial and text:
                            on_partial("\n".join(parts + list(partial_messages.values())))
                elif et == "error" or et == "turn.failed":
                    failed_turn = True
                    err = str(ev.get("message") or ev.get("error") or ev)
                    outcome = "error"
            exit_deadline = exit_deadline or (time.monotonic() + _EXIT_GRACE_S)
            exited = False
            while not interrupted():
                try:
                    code = proc.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    continue
                exited = True
                exit_code = code
                observe_exit(code)
                stderr_reader.join(timeout=0.25)
                if code not in (0, None):
                    err = err or ("".join(list(stderr_lines)).strip() or f"codex exit {code}")
                    outcome = "error"
                break
            has_final_answer = saw_final_answer if saw_phase else saw_unphased_answer
            confirmed_success = turn_confirmed() and outcome != 'error'
            if has_final_answer:
                exit_diagnostics['final_answer'] = 'yes'
            if should_stop and should_stop():
                stopped = True
                outcome = "stopped"
                confirmed_success = False
                interrupt_process()
            elif not exited:
                if confirmed_success and outcome == 'ok':
                    # Cleanup stays bounded; a confirmed answer is not an uncertain turn.
                    interrupt_process()
                else:
                    outcome = "uncertain"
                    reason = (f"Codex exceeded the {self.timeout:g}s execution budget; completion unconfirmed."
                              if deadline <= exit_deadline else "Codex did not exit after the turn ended or stdout closed.")
                    err = f"{reason} Session kept ({thread_id or 'none'}). Manual Resume only — no auto-retry."
                    interrupt_process()
            elif outcome == 'ok' and saw_phase and not has_final_answer:
                outcome = 'uncertain'
                err = 'Codex finished without a final_answer. Manual Resume only — no auto-retry.'
        except (BrokenPipeError, ConnectionResetError, OSError) as exc:
            if turn_confirmed() and outcome != 'error' and not (should_stop and should_stop()):
                # Pipe failure after a confirmed turn is process completion, not answer loss.
                confirmed_success = True
                outcome = "ok"
                exit_diagnostics['stdout_disconnect'] = 'yes'
                if saw_final_answer or (not saw_phase and saw_unphased_answer):
                    exit_diagnostics['final_answer'] = 'yes'
                interrupt_process()
            else:
                outcome = "disconnect"
                err = (
                    f"Connection broken: {exc}. "
                    f"Session kept ({thread_id or 'none'}). Manual Resume only — no auto-retry."
                )
                if on_event:
                    on_event(CliEvent("error", "disconnect", err, provider=self.name))
                interrupt_process()
        except Exception as exc:  # noqa: BLE001
            outcome = "uncertain"
            err = str(exc)
            interrupt_process()
        finally:
            if interrupted_process:
                try:
                    exit_code = proc.wait(timeout=_EXIT_GRACE_S)
                    observe_exit(exit_code)
                except (OSError, subprocess.TimeoutExpired):
                    unconfirmed_pid = proc.pid
                    if should_stop and should_stop():
                        stopped = True
                        outcome = "stopped"
                    elif not (confirmed_success and outcome == 'ok' and not stopped):
                        outcome = "uncertain"
                        err = f"{err or 'Codex interrupted.'} Process exit unconfirmed."
            with self._lock:
                self._proc = None

        answer_parts = final_parts if saw_phase and final_parts else parts
        text = "\n".join(answer_parts + (list(partial_messages.values()) if outcome != 'ok' else [])).strip()
        elapsed = time.monotonic() - t0
        if stopped:
            outcome = "stopped"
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
            session_id=thread_id,
            raw_events=events,
            stopped=stopped,
            error=err if keep_err else None,
            model=reported or UNKNOWN,
            outcome=outcome,
            exit_code=exit_code,
            unconfirmed_pid=unconfirmed_pid,
            exit_diagnostics=exit_diagnostics.copy(),
        )
