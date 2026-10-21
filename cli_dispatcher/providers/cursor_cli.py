"""Cursor Agent CLI — subscription auth via `agent` / `cursor-agent`."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from cli_dispatcher.cli_events import CliEvent, normalize_cursor_event, turn_result_event
from cli_dispatcher.providers.base import OnDelta, OnEvent, OnStatus, TurnResult

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_agent_cmd() -> list[str] | None:
    env = os.environ.get("CURSOR_AGENT_PATH")
    if env and Path(env).is_file():
        return [env] if env.lower().endswith(".exe") else ["cmd.exe", "/c", env]

    which = shutil.which("agent") or shutil.which("cursor-agent")
    if which:
        if which.lower().endswith(".cmd") or which.lower().endswith(".bat"):
            return ["cmd.exe", "/c", which]
        return [which]

    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for rel in (
        local / "cursor-agent" / "agent.cmd",
        local / "Programs" / "cursor" / "resources" / "app" / "bin" / "cursor-agent.cmd",
    ):
        if rel.is_file():
            return ["cmd.exe", "/c", str(rel)]
    return None


class CursorCliProvider:
    name = "Cursor"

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
        on_event: OnEvent | None = None,
        should_stop: Callable[[], bool] | None = None,
        workspace: Path | None = None,
        mode: str = "ask",
        force: bool = True,
    ) -> TurnResult:
        base = find_agent_cmd()
        if base is None:
            err = "Cursor agent CLI not found (agent / cursor-agent)"
            if on_event:
                on_event(turn_result_event(provider=self.name, text="", error=err, stopped=False, elapsed_s=0.0))
            return TurnResult(text="", error=err)

        cwd = workspace or self.workspace
        cwd.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        if on_event:
            on_event(CliEvent("stage", f"CLI started · mode={mode}", provider=self.name))
        use_mode = mode if mode in ("ask", "plan") else "ask"
        cmd = [
            *base,
            "-p",
            "--trust",
            "--mode",
            use_mode,
            "--output-format",
            "stream-json",
            "--workspace",
            str(cwd),
        ]
        # Safe task passes force=False — never yolo / auto-approve tools.
        if force:
            cmd.insert(len(base) + 1, "--force")
        else:
            cmd.extend(["--sandbox", "enabled"])
        if session_id:
            cmd.extend(["--resume", session_id])
        cmd.append(prompt)

        if on_status:
            on_status(
                f"Cursor agent → {use_mode}"
                f"{' force' if force else ' no-force'}"
                f" · {'resume ' + session_id if session_id else 'new chat'}"
            )

        events: list[dict] = []
        chunks: list[str] = []
        chat_id = session_id
        stopped = False
        err: str | None = None
        result_text = ""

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
                if on_event:
                    ne = normalize_cursor_event(ev, provider=self.name)
                    if ne:
                        on_event(ne)
                et = ev.get("type")
                if et == "system" and ev.get("subtype") == "init":
                    if ev.get("session_id"):
                        chat_id = str(ev["session_id"])
                        if on_status:
                            on_status(f"session={chat_id}")
                elif et == "assistant":
                    msg = ev.get("message") or {}
                    for part in msg.get("content") or []:
                        if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                            t = str(part["text"])
                            # stream-json often re-sends full text; prefer deltas when present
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
                    if ev.get("session_id"):
                        chat_id = str(ev["session_id"])
                    if ev.get("result"):
                        result_text = str(ev["result"])
                    if ev.get("is_error"):
                        err = str(ev.get("result") or "cursor agent error")
            stderr = ""
            if proc.stderr:
                stderr = proc.stderr.read()
            code = proc.wait(timeout=5)
            if code not in (0, None) and not stopped and not result_text and not chunks:
                err = err or (stderr.strip() or f"agent exit {code}")
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            self.stop()
        finally:
            with self._lock:
                self._proc = None

        text = (result_text or "".join(chunks)).strip()
        elapsed = time.monotonic() - t0
        if on_event:
            on_event(
                turn_result_event(
                    provider=self.name,
                    text=text,
                    error=err if not text else None,
                    stopped=stopped,
                    elapsed_s=elapsed,
                )
            )
        return TurnResult(
            text=text,
            session_id=chat_id,
            raw_events=events,
            stopped=stopped,
            error=err if not text else None,
        )
