"""OpenAI Codex CLI — subscription auth, no paid API key."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable

from cli_dispatcher.providers.base import OnDelta, OnStatus, TurnResult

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

    def __init__(self, workspace: Path, *, timeout: float = 600.0) -> None:
        self.workspace = workspace
        self.timeout = timeout
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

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
        should_stop: Callable[[], bool] | None = None,
    ) -> TurnResult:
        exe = find_codex_exe()
        if exe is None:
            return TurnResult(text="", error="codex.exe not found (OpenAI Codex CLI)")

        self.workspace.mkdir(parents=True, exist_ok=True)
        if session_id:
            cmd = [
                str(exe),
                "exec",
                "resume",
                session_id,
                "--json",
                "--color",
                "never",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "-C",
                str(self.workspace),
                prompt,
            ]
        else:
            cmd = [
                str(exe),
                "exec",
                "--json",
                "--color",
                "never",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "-C",
                str(self.workspace),
                prompt,
            ]

        if on_status:
            on_status(f"Codex CLI → {'resume ' + session_id if session_id else 'new thread'}")

        events: list[dict] = []
        parts: list[str] = []
        thread_id = session_id
        stopped = False
        err: str | None = None

        proc = subprocess.Popen(
            cmd,
            cwd=str(self.workspace),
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
            for line in proc.stdout:
                if should_stop and should_stop():
                    stopped = True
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
            stderr = ""
            if proc.stderr:
                stderr = proc.stderr.read()
            code = proc.wait(timeout=5)
            if code not in (0, None) and not stopped and not parts:
                err = err or (stderr.strip() or f"codex exit {code}")
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            self.stop()
        finally:
            with self._lock:
                self._proc = None

        text = "\n".join(parts).strip()
        return TurnResult(
            text=text,
            session_id=thread_id,
            raw_events=events,
            stopped=stopped,
            error=err if not text else None,
        )
