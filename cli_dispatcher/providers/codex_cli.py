"""OpenAI Codex CLI — subscription auth, no paid API key."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from cli_dispatcher.cli_events import CliEvent, normalize_codex_event, turn_result_event
from cli_dispatcher.model_info import UNKNOWN, extract_model_from_event, read_codex_config_model
from cli_dispatcher.providers.base import OnDelta, OnEvent, OnStatus, TurnResult
from cli_dispatcher.stream_watch import DEFAULT_IDLE_TIMEOUT_S, StreamStall, iter_stdout_lines

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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
        timeout: float = 600.0,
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
                subprocess.run(
                    ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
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
        if session_id:
            cmd = [*exec_opts, "resume", session_id, prompt]
        else:
            cmd = [*exec_opts, prompt]

        if on_status:
            on_status(f"Codex CLI → {'resume ' + session_id if session_id else 'new thread'}")

        events: list[dict] = []
        parts: list[str] = []
        thread_id = session_id
        stopped = False
        err: str | None = None
        outcome = "ok"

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

        try:
            assert proc.stdout is not None
            for line in iter_stdout_lines(
                proc.stdout,
                idle_timeout=idle,
                should_stop=should_stop,
            ):
                if should_stop and should_stop():
                    stopped = True
                    outcome = "stopped"
                    self.stop()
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
                    ne = normalize_codex_event(ev, provider=self.name)
                    if ne:
                        on_event(ne)
                et = ev.get("type")
                if et == "thread.started" and ev.get("thread_id"):
                    thread_id = str(ev["thread_id"])
                    if on_status:
                        on_status(f"session={thread_id}")
                elif et == "item.completed":
                    item = ev.get("item") or {}
                    if item.get("type") == "agent_message" and item.get("text"):
                        text = str(item["text"])
                        parts.append(text)
                        if on_delta:
                            on_delta(text if not parts[:-1] else "\n" + text)
                elif et == "error" or et == "turn.failed":
                    err = str(ev.get("message") or ev.get("error") or ev)
                    outcome = "error"
            if not stopped and should_stop and should_stop():
                stopped = True
                outcome = "stopped"
                self.stop()
            stderr = ""
            if proc.stderr:
                stderr = proc.stderr.read()
            code = proc.wait(timeout=5)
            if code not in (0, None) and not stopped and not parts:
                err = err or (stderr.strip() or f"codex exit {code}")
                outcome = "error"
        except StreamStall as stall:
            outcome = "stalled"
            err = (
                f"Connection stalled: no CLI output for {stall.idle_timeout:.0f}s. "
                f"Session kept ({thread_id or 'none'}). Manual Resume only — no auto-retry."
            )
            if on_event:
                on_event(CliEvent("error", "stalled / disconnect", err, provider=self.name))
            self.stop()
        except (BrokenPipeError, ConnectionResetError, OSError) as exc:
            outcome = "disconnect"
            err = (
                f"Connection broken: {exc}. "
                f"Session kept ({thread_id or 'none'}). Manual Resume only — no auto-retry."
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

        text = "\n".join(parts).strip()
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
        )
