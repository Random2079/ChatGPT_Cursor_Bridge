"""Cursor ACP client. Hidden stdio process; never a model call by itself.

session/load success here only means this process accepted the reply.
It is not proof that the real Cursor CLI restored a chat after restart.
Tool and file permissions are always rejected.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from concurrent.futures import Future
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TERMINALS = {"cmd.exe", "powershell.exe", "pwsh.exe"}


class AcpError(RuntimeError):
    pass


class AcpSessionNotRestored(AcpError):
    pass


_ALLOWED_DECISIONS = {"reject-once", "cancelled"}
_ACTION_UPDATES = {"tool_call", "tool_call_update"}


def protocol_gap(result: dict) -> str:
    """Why this prompt result is not a confirmed turn. Empty means protocol-bound.

    The model echoing an operation ID is not accepted as proof. A missing
    session, request id, stop reason, or an allowed action stays unconfirmed.
    """
    if not isinstance(result, dict) or result.get("bound") is not True:
        return "Ответ не связан с session/request этой операции"
    session_id = result.get("session_id")
    if not isinstance(session_id, str) or not session_id or session_id != result.get("expected_session_id"):
        return "Сессия ACP не совпала с session/new"
    request_id = result.get("prompt_request_id")
    if request_id is None or request_id != result.get("completed_request_id"):
        return "Ответ не совпал с request ID session/prompt"
    if result.get("stopReason") != "end_turn":
        return "ACP не завершил ход end_turn"
    decisions = result.get("permissions") or []
    if not isinstance(decisions, list) or any(
        not isinstance(item, dict) or item.get("decision") not in _ALLOWED_DECISIONS for item in decisions
    ):
        return "Запрос действия не был отклонён"
    actions = result.get("actions") or []
    if actions:
        return "В протоколе есть выполненное или начатое действие"
    text = str(result.get("text") or "")
    if not text.strip():
        return "Пустой ответ ACP"
    if len(text.encode("utf-8")) > 20000:
        return "Слишком большой ответ ACP"
    return ""


def hidden_agent_acp_command() -> list[str]:
    """Real CLI entry, direct node runtime only. Does not start the process."""
    from cli_dispatcher.providers.cursor_cli import find_agent_cmd

    base = find_agent_cmd()
    if not base:
        raise AcpError("Cursor CLI не найден")
    names = {Path(part).name.lower() for part in base[:2]}
    if names & _TERMINALS:
        raise AcpError("ACP не запускается через окно терминала")
    return [*base, "acp"]


class AcpCursorClient:
    resume_verified = False

    def __init__(self, command: list[str], cwd: Path, *, session_path: Path | None = None):
        names = {Path(part).name.lower() for part in list(command)[:2]}
        if names & _TERMINALS:
            raise AcpError("ACP не запускается через окно терминала")
        self.command = list(command)
        self.cwd = Path(cwd)
        self.session_path = Path(session_path) if session_path else None
        self.creationflags = CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc: subprocess.Popen[str] | None = None
        self.session_id: str | None = None
        self.loaded_session_id: str | None = None
        self.permission_decisions: list[dict] = []
        self.chunks: list[str] = []
        self._id = 0
        self._pending: dict[int, Future] = {}
        self._io = threading.Lock()
        self._collecting = False
        self._collect_session: str | None = None
        self._foreign = False
        self._missing_session = False
        self._actions: list[str] = []
        self._reader: threading.Thread | None = None
        self._stderr: threading.Thread | None = None

    def start(self) -> None:
        if self.proc and self.proc.poll() is None:
            return
        self.cwd.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["NO_OPEN_BROWSER"] = "1"
        self.proc = subprocess.Popen(
            self.command,
            cwd=str(self.cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=self.creationflags,
        )
        self._reader = threading.Thread(target=self._read, name="acp-read", daemon=True)
        self._stderr = threading.Thread(target=self._drain_stderr, name="acp-err", daemon=True)
        self._reader.start()
        self._stderr.start()
        self.request("initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "bridge-acp", "version": "0"},
        })
        self.request("authenticate", {"methodId": "cursor_login"})

    def new_session(self) -> str:
        result = self.request("session/new", {"cwd": str(self.cwd), "mcpServers": []})
        session_id = result.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise AcpError("ACP не подтвердил новую сессию")
        self.session_id = session_id
        self.loaded_session_id = None
        self._store()
        return session_id

    def load_session(self, session_id: str) -> dict:
        """Ask the server to resume. A mock acceptance is not real CLI proof."""
        if not isinstance(session_id, str) or not session_id:
            raise AcpSessionNotRestored("Нет сохранённого ID сессии ACP")
        try:
            result = self.request("session/load", {"sessionId": session_id, "cwd": str(self.cwd)})
        except AcpError as exc:
            self.session_id = None
            self.loaded_session_id = None
            raise AcpSessionNotRestored("Сессия ACP не восстановлена. Новая сессия сама не создаётся.") from exc
        if result.get("sessionId") != session_id:
            self.session_id = None
            raise AcpSessionNotRestored("Ответ session/load не подтвердил прежний ID")
        self.session_id = session_id
        self.loaded_session_id = session_id
        return result

    def prompt(self, text: str, *, timeout: float = 30, should_stop=None) -> dict:
        if not self.session_id:
            raise AcpError("Нет сессии ACP")
        self.chunks = []
        self.permission_decisions = []
        self._actions = []
        self._foreign = False
        self._missing_session = False
        self._collect_session = self.session_id
        self._collecting = True
        box: dict = {}

        def run() -> None:
            try:
                request_id, result = self._exchange("session/prompt", {
                    "sessionId": self.session_id,
                    "prompt": [{"type": "text", "text": text}],
                }, timeout=timeout)
                box["request_id"] = request_id
                box["result"] = result
            except Exception as exc:  # noqa: BLE001
                box["error"] = exc

        worker = threading.Thread(target=run, name="acp-prompt", daemon=True)
        worker.start()
        while worker.is_alive():
            if should_stop and should_stop():
                self._collecting = False
                self.cancel_session()
                worker.join(timeout)
                raise AcpError("Остановлено до завершения ответа ACP")
            worker.join(0.05)
        self._collecting = False
        if "error" in box:
            raise box["error"]
        result = box.get("result") or {}
        request_id = box.get("request_id")
        return {
            "text": "".join(self.chunks),
            "stopReason": result.get("stopReason"),
            "permissions": list(self.permission_decisions),
            "actions": list(self._actions),
            "session_id": self.session_id,
            "expected_session_id": self._collect_session,
            "prompt_request_id": request_id,
            "completed_request_id": request_id,
            "bound": bool(
                request_id is not None
                and not self._foreign
                and not self._missing_session
                and self.session_id == self._collect_session
            ),
            "resume_verified": self.resume_verified,
        }

    def cancel_session(self) -> None:
        if not self.session_id or not self.proc or self.proc.poll() is not None:
            return
        try:
            self.request("session/cancel", {"sessionId": self.session_id}, timeout=5)
        except AcpError:
            self.close()

    def request(self, method: str, params: dict, timeout: float = 10) -> dict:
        _request_id, result = self._exchange(method, params, timeout)
        return result

    def _exchange(self, method: str, params: dict, timeout: float = 10) -> tuple[int, dict]:
        with self._io:
            self._id += 1
            message_id = self._id
            future: Future = Future()
            self._pending[message_id] = future
            self._write({"jsonrpc": "2.0", "id": message_id, "method": method, "params": params})
        try:
            message = future.result(timeout=timeout)
        except TimeoutError as exc:
            self._pending.pop(message_id, None)
            raise AcpError(f"ACP не ответил: {method}") from exc
        if message.get("error"):
            detail = message["error"]
            text = detail.get("message") if isinstance(detail, dict) else str(detail)
            raise AcpError(text or "Ошибка ACP")
        result = message.get("result")
        return message_id, result if isinstance(result, dict) else {}

    def close(self) -> None:
        proc = self.proc
        self.proc = None
        if proc and proc.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    check=False,
                )
            else:
                proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._fail_pending("ACP процесс закрыт")

    def _store(self) -> None:
        if self.session_path is None or not self.session_id:
            return
        write_state(self.session_path, json.dumps({
            "session_id": self.session_id,
            "resume_verified": False,
        }, ensure_ascii=False))

    def _write(self, payload: dict) -> None:
        proc = self.proc
        if proc is None or proc.stdin is None:
            raise AcpError("ACP процесс не запущен")
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def _respond(self, message_id: int, result: dict) -> None:
        with self._io:
            self._write({"jsonrpc": "2.0", "id": message_id, "result": result})

    def _read(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                self._on_line(line)
        finally:
            self._fail_pending("ACP процесс закрыт")

    def _drain_stderr(self) -> None:
        proc = self.proc
        if proc is None or proc.stderr is None:
            return
        try:
            for _line in proc.stderr:
                pass
        except Exception:
            return

    def _on_line(self, line: str) -> None:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            return
        if not isinstance(message, dict):
            return
        method = message.get("method")
        if message.get("id") is not None and method:
            self._on_server_request(message)
            return
        message_id = message.get("id")
        if message_id is not None:
            future = self._pending.pop(message_id, None)
            if future and not future.done():
                future.set_result(message)
            return
        if method == "session/update":
            params = message.get("params") or {}
            update = params.get("update") or {}
            kind = update.get("sessionUpdate")
            session_id = params.get("sessionId") or update.get("sessionId")
            if not self._collecting or (session_id and session_id != self._collect_session):
                self._foreign = True
                return
            if not session_id:
                self._missing_session = True
            if kind in _ACTION_UPDATES:
                self._actions.append(str(kind))
                return
            if kind == "agent_message_chunk":
                text = (update.get("content") or {}).get("text") or ""
                if text:
                    self.chunks.append(str(text))

    def _on_server_request(self, message: dict) -> None:
        method = message.get("method")
        session_id = (message.get("params") or {}).get("sessionId")
        if self._collecting and session_id and session_id != self._collect_session:
            self._foreign = True
        if method == "session/request_permission":
            decision = "reject-once"
            self.permission_decisions.append({"method": method, "decision": decision})
            self._respond(message["id"], {"outcome": {"outcome": "selected", "optionId": decision}})
            return
        if method in ("cursor/ask_question", "cursor/create_plan"):
            self.permission_decisions.append({"method": method, "decision": "cancelled"})
            self._respond(message["id"], {"outcome": {"outcome": "cancelled"}})
            return
        self.permission_decisions.append({"method": method, "decision": "cancelled"})
        self._respond(message["id"], {"outcome": {"outcome": "cancelled"}})

    def _fail_pending(self, text: str) -> None:
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(AcpError(text))
        self._pending.clear()
