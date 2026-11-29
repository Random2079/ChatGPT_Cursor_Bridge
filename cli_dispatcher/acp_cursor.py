"""Cursor ACP client. Hidden stdio process; never a model call by itself.

session/load success here only means this process accepted the reply.
It is not proof that the real Cursor CLI restored a chat after restart.
Tools are rejected by default. Explicit development turns can ask the owner.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from concurrent.futures import Future
from contextlib import contextmanager, nullcontext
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


def protocol_gap(result: dict, *, read_only=True) -> str:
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
    if read_only and (not isinstance(decisions, list) or any(
        not isinstance(item, dict) or item.get("decision") not in _ALLOWED_DECISIONS for item in decisions
    )):
        return "Запрос действия не был отклонён"
    actions = result.get("actions") or []
    if read_only and actions:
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


class AcpActiveClock:
    """Monotonic active time, with overlapping owner waits charged only once."""

    def __init__(self, now=time.monotonic):
        self._now = now
        self._lock = threading.Lock()
        self._waiting = 0
        self._started = 0.0
        self._paused = 0.0

    def active_time(self):
        with self._lock:
            return (self._started if self._waiting else self._now()) - self._paused

    @contextmanager
    def wait_for_owner(self):
        with self._lock:
            if not self._waiting:
                self._started = self._now()
            self._waiting += 1
        try:
            yield
        finally:
            with self._lock:
                self._waiting -= 1
                if not self._waiting:
                    self._paused += self._now() - self._started


class AcpPermissionRequests:
    """Process-local, one response per owner-visible request."""

    def __init__(self, notify=None):
        self._lock = threading.Lock()
        self._waiting = {}
        self._notify = notify

    def wait(self, task_id, workspace, tool, should_stop, *, clock=None):
        request_id = uuid.uuid4().hex
        display = json.dumps(tool, ensure_ascii=True, indent=2)
        # Refuse an oversize or opaque tool request rather than approving a truncated one.
        if len(display) > 12000 or not any(tool.get(k) for k in ('rawInput', 'content', 'locations')):
            return False
        if not self._within_workspace(workspace, tool):
            return False
        event, choice = threading.Event(), []
        if should_stop():
            return None
        with clock.wait_for_owner() if clock else nullcontext():
            with self._lock:
                self._waiting[request_id] = (dict(id=request_id, task_id=task_id,
                    workspace=str(workspace), details=display), event, choice, should_stop)
            try:
                if self._notify:
                    try:
                        self._notify(lambda: not event.is_set() and not should_stop())
                    except (OSError, RuntimeError):
                        pass
                while not should_stop():
                    if event.wait(0.1):
                        return choice[0]
                return None
            finally:
                with self._lock:
                    self._waiting.pop(request_id, None)

    @staticmethod
    def _within_workspace(workspace, tool):
        locations = tool.get('locations') or []
        if not isinstance(locations, list) or any(not isinstance(row, dict) for row in locations):
            return False
        paths = [entry.get('path') for entry in locations]
        raw = tool.get('rawInput')
        if isinstance(raw, dict):
            paths.extend(raw[key] for key in ('path', 'file_path', 'target_file', 'cwd', 'workdir')
                         if key in raw)
        try:
            root = Path(workspace).resolve()
            return all(isinstance(path, str) and path and (root / path).resolve().is_relative_to(root)
                       for path in paths)
        except (OSError, ValueError):
            return False

    def view(self):
        # Check STOP after releasing this lock. Resolution can run under the host lock.
        with self._lock:
            pending = list(self._waiting.values())
        return [data for data, event, _, stopped in pending if not event.is_set() and not stopped()]

    def answer(self, request_id, allow):
        with self._lock:
            pending = self._waiting.get(request_id)
            if pending is None or pending[1].is_set():
                raise ValueError('Запрос разрешения уже закрыт')
            _, event, choice, _ = pending
            choice.append(allow)
            event.set()


class AcpCursorClient:
    resume_verified = False

    def __init__(self, command: list[str], cwd: Path, *, session_path: Path | None = None,
                 permission_handler=None, stop_check=None, action_guard=None, active_clock=None):
        names = {Path(part).name.lower() for part in list(command)[:2]}
        if names & _TERMINALS:
            raise AcpError("ACP не запускается через окно терминала")
        self.command = list(command)
        self.cwd = Path(cwd)
        self.session_path = Path(session_path) if session_path else None
        self.permission_handler = permission_handler
        self.stop_check = stop_check
        self.action_guard = action_guard
        self.active_clock = active_clock
        self._tool_details = {}
        self._permission_ids = set()
        self.session_setup = {}
        self.load_supported = False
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

    def start(self, *, launch=None, timeout=10) -> None:
        if self.proc and self.proc.poll() is None:
            return
        self.cwd.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["NO_OPEN_BROWSER"] = "1"
        if self.permission_handler:
            env = {key: value for key, value in env.items()
                   if key.upper() not in ('CURSOR_API_KEY', 'CURSOR_AUTH_TOKEN')}
        with launch or nullcontext():
            if self.stop_check and self.stop_check():
                raise AcpError('CursorCLI остановлен до запуска')
            self.proc = subprocess.Popen(
                self.command, cwd=str(self.cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                env=env, creationflags=self.creationflags,
            )
        self.proc.stdin.reconfigure(newline='\n')
        self._reader = threading.Thread(target=self._read, name="acp-read", daemon=True)
        self._stderr = threading.Thread(target=self._drain_stderr, name="acp-err", daemon=True)
        self._reader.start()
        self._stderr.start()
        hello = self.request("initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "bridge-acp", "version": "0"},
        }, timeout=timeout)
        self.load_supported = (hello.get('agentCapabilities') or {}).get('loadSession') is True
        self.request("authenticate", {"methodId": "cursor_login"}, timeout=timeout)

    def new_session(self) -> str:
        result = self.request("session/new", {"cwd": str(self.cwd), "mcpServers": []})
        session_id = result.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise AcpError("ACP не подтвердил новую сессию")
        self.session_id = session_id
        self.loaded_session_id = None
        self.session_setup = result
        self._store()
        return session_id

    def load_session(self, session_id: str, *, development=False) -> dict:
        """Ask the server to resume. A mock acceptance is not real CLI proof."""
        if not isinstance(session_id, str) or not session_id:
            raise AcpSessionNotRestored("Нет сохранённого ID сессии ACP")
        try:
            params = {"sessionId": session_id, "cwd": str(self.cwd)}
            if development:
                if not self.load_supported:
                    raise AcpError('CLI не поддерживает session/load')
                params["mcpServers"] = []
            result = self.request("session/load", params)
        except AcpError as exc:
            self.session_id = None
            self.loaded_session_id = None
            raise AcpSessionNotRestored(f"Сессия ACP не восстановлена: {exc}") from exc
        standard_reply = development and "sessionId" not in result and isinstance(result.get('modes'), dict)
        if result.get("sessionId") != session_id and not standard_reply:
            self.session_id = None
            raise AcpSessionNotRestored("Ответ session/load не подтвердил прежний ID")
        self.session_id = session_id
        self.loaded_session_id = session_id
        return result

    def enter_agent_mode(self, session):
        modes = session.get('modes') or {}
        if modes.get('currentModeId') == 'agent':
            return
        if not any(isinstance(mode, dict) and mode.get('id') == 'agent'
                   for mode in (modes.get('availableModes') or [])):
            raise AcpError('ACP не подтвердил доступность Agent mode')
        self.request('session/set_mode', {'sessionId': self.session_id, 'modeId': 'agent'})

    def select_model(self, session, requested):
        models = session.get('models') or {}
        options = session.get('configOptions') or []
        config = next((item for item in options if item.get('category') == 'model'), {})
        current = config.get('currentValue') or models.get('currentModelId') or ''
        if not requested:
            return 'auto' if current == 'default[]' else current
        choices = {item.get('modelId') for item in models.get('availableModels', [])
                   if isinstance(item, dict) and isinstance(item.get('modelId'), str)}
        choices.update(item['value'] for item in config.get('options', [])
                       if isinstance(item, dict) and isinstance(item.get('value'), str))
        if current:
            choices.add(current)
        wanted = 'default[]' if requested == 'auto' and 'default[]' in choices else requested
        matches = {wanted} if wanted in choices else {item for item in choices if item.partition('[')[0] == wanted}
        if len(matches) != 1:
            raise AcpError('Модель ACP не найдена или неоднозначна: ' + requested)
        chosen = matches.pop()
        if current != chosen:
            if not config.get('id'):
                raise AcpError('ACP не поддерживает выбор модели в этой сессии')
            result = self.request('session/set_config_option', {
                'sessionId': self.session_id, 'configId': config['id'], 'value': chosen})
            if not any(item.get('id') == config['id'] and item.get('currentValue') == chosen
                       for item in result.get('configOptions', [])):
                raise AcpError('ACP не подтвердил выбранную модель ' + requested)
        return 'auto' if chosen == 'default[]' else chosen

    def prompt(self, text: str, *, timeout: float = 30, should_stop=None) -> dict:
        if not self.session_id:
            raise AcpError("Нет сессии ACP")
        self.chunks = []
        self.permission_decisions = []
        self._actions = []
        self._tool_details.clear()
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
                worker.join(5)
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
        guard = (self.action_guard() if self.action_guard and method.startswith('session/')
                 and method != 'session/cancel' else nullcontext(True))
        with guard as allowed, self._io:
            if not allowed:
                raise AcpError('CursorCLI остановлен до передачи задания')
            self._id += 1
            message_id = self._id
            future: Future = Future()
            self._pending[message_id] = future
            self._write({"jsonrpc": "2.0", "id": message_id, "method": method, "params": params})
        try:
            clock = self.active_clock if method == 'session/prompt' else None
            if (self.stop_check or clock) and method != 'session/cancel':
                now = clock.active_time if clock else time.monotonic
                deadline = now() + timeout
                while not self.stop_check or not self.stop_check():
                    remaining = deadline - now()
                    if remaining <= 0:
                        raise TimeoutError
                    try:
                        message = future.result(timeout=min(remaining, 0.1))
                        break
                    except TimeoutError:
                        if future.done():
                            raise
                else:
                    self._pending.pop(message_id, None)
                    raise AcpError('CursorCLI остановлен')
            else:
                message = future.result(timeout=timeout)
        except TimeoutError as exc:
            self._pending.pop(message_id, None)
            raise AcpError(f"ACP не ответил: {method}") from exc
        if message.get("error"):
            detail = message["error"]
            text = detail.get("message") if isinstance(detail, dict) else str(detail)
            if method == 'session/load' and isinstance(detail, dict):
                data = detail.get('data')
                if isinstance(data, dict) and isinstance(data.get('message'), str):
                    text = f"{text or 'ACP'}: {data['message']}"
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
                tool_id = update.get('toolCallId')
                if self.permission_handler and isinstance(tool_id, str):
                    self._tool_details[tool_id] = {**self._tool_details.get(tool_id, {}), **update}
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
            if self.permission_handler:
                if not isinstance(message["id"], (int, str)) or message["id"] in self._permission_ids:
                    return
                self._permission_ids.add(message["id"])
                if not self._collecting or session_id != self._collect_session:
                    self._respond(message["id"], {"outcome": {"outcome": "cancelled"}})
                    return
                params = message.get('params') or {}
                call = params.get('toolCall') or {}
                if not isinstance(call, dict):
                    self._respond(message["id"], {"outcome": {"outcome": "cancelled"}})
                    return
                tool_id = call.get('toolCallId')
                earlier = self._tool_details.get(tool_id, {}) if isinstance(tool_id, str) else {}
                threading.Thread(target=self._request_owner_permission,
                                 args=(message["id"], params.get('options'), {**earlier, **call}),
                                 name='acp-permission', daemon=True).start()
                return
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

    def _request_owner_permission(self, message_id, options, call):
        one_shot = {}
        for option in options if isinstance(options, list) else ():
            if not isinstance(option, dict) or not isinstance(option.get('optionId'), str):
                continue
            kind = option.get('kind')
            if kind in ('allow_once', 'reject_once'):
                one_shot[kind] = option['optionId']
        tool = {key: call[key] for key in ('kind', 'title', 'locations', 'content', 'rawInput') if key in call}
        try:
            decision = self.permission_handler(tool) if 'allow_once' in one_shot else False
        except Exception:  # Fail closed if the owner channel disappears.
            decision = None
        guard = self.action_guard() if self.action_guard else nullcontext(True)
        try:
            with guard as allowed:
                option = (one_shot.get('allow_once' if decision else 'reject_once')
                          if allowed and self._collecting and not self._foreign and decision is not None else None)
                outcome = dict(outcome='selected', optionId=option) if option else dict(outcome='cancelled')
                self.permission_decisions.append(dict(method='session/request_permission',
                    decision='allow-once' if option and decision else 'reject-once' if option else 'cancelled'))
                self._respond(message_id, {'outcome': outcome})
        except (AcpError, OSError, ValueError):
            pass

    def _fail_pending(self, text: str) -> None:
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(AcpError(text))
        self._pending.clear()
