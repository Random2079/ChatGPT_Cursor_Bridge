"""Tk-independent application boundary. Runs the EXISTING ProjectLoopRunner."""
from __future__ import annotations
import hashlib
import json
import re
import threading
import uuid
from dataclasses import asdict
from pathlib import Path

from cli_dispatcher.desktop_events import DesktopEvents
from cli_dispatcher.desktop_lock import InstanceLock
from cli_dispatcher.live_send_auth import is_live_send_armed, require_live_send_armed
from cli_dispatcher.project_catalog import ProjectCatalog
from cli_dispatcher.project_context import prepare_project, verify_preview_unchanged
from cli_dispatcher.project_loop import ProjectLoopRunner, validate_approved_test_cmd
from cli_dispatcher.project_loop_store import ProjectLoopStore
from cli_dispatcher.project_stages import build_stage_rows
from cli_dispatcher.session_store import SessionStore


def task_title(goal: str) -> str:
    if 'hello_dispatcher.txt' in goal and 'GPT_CURSOR_BRIDGE_OK' in goal:
        return 'Проверка связки GPT → Cursor'
    text = re.sub(r'\s+', ' ', goal.strip()).strip('#*` ')
    sentence = re.split(r'(?<=[.!?])\s', text, maxsplit=1)[0]
    if len(sentence) <= 72:
        return sentence or 'Новая задача'
    short = sentence[:69].rsplit(' ', 1)[0] or sentence[:69]
    return short + '…'


class TrackedProvider:
    """Keep the service busy even when runner returns before a provider thread."""
    def __init__(self, provider, cancelled):
        self.provider = provider
        self.condition = threading.Condition()
        self.active = 0
        self.reply_timeout = 600
        self.cancelled = cancelled
        self.sealed = False

    def _call(self, name, *args, **kwargs):
        with self.condition:
            if self.sealed or self.cancelled.is_set():
                from cli_dispatcher.providers.base import TurnResult
                return TurnResult('', stopped=True, outcome='stopped')
            self.active += 1
        try:
            self.provider.reply_timeout = self.reply_timeout
            return getattr(self.provider, name)(*args, **kwargs)
        finally:
            with self.condition:
                self.active -= 1
                self.condition.notify_all()

    def send(self, *args, **kwargs):
        return self._call('send', *args, **kwargs)

    def execute(self, *args, **kwargs):
        return self._call('execute', *args, **kwargs)

    def stop(self):
        self.provider.stop()

    def wait(self):
        with self.condition:
            self.sealed = True
            self.condition.wait_for(lambda: self.active == 0)


class DesktopService:
    def __init__(self, data_dir: Path, projects: list[Path], provider_factory, test_cmd: str,
                 *, prepare=prepare_project, runner_factory=ProjectLoopRunner,
                 chrome_session_id: str | None = None, sandbox_root: Path | None = None,
                 is_fixture: bool = True, allowed_paths: list[str] | None = None,
                 readiness_probe=None, readiness_guard=None, default_goal: str | None = None):
        self.instance = InstanceLock(data_dir)
        try:
            for filename in ('project_catalog.json', 'project_tasks.json', 'sessions.json'):
                path = data_dir / filename
                if path.exists() and not isinstance(json.loads(path.read_text(encoding='utf-8')), dict):
                    raise ValueError(f'Invalid {filename}')
        except Exception:
            self.instance.close()
            raise RuntimeError('Повреждены сохранённые данные. Автоматический сброс запрещён.')
        self.lock = threading.RLock()
        self.prepare = prepare
        self.runner_factory = runner_factory
        self.factory = provider_factory
        self.command = test_cmd
        self.is_fixture = bool(is_fixture)
        self.sandbox_root = sandbox_root.resolve() if sandbox_root is not None else None
        self.chrome_session_id = (chrome_session_id or '').strip() or None
        self.allowed_paths = list(allowed_paths) if allowed_paths else ['result.txt']
        self.readiness_probe = readiness_probe
        self.readiness_guard = readiness_guard or readiness_probe
        self.default_goal = default_goal
        if self.sandbox_root is not None and self.is_fixture:
            raise ValueError('sandbox_root requires is_fixture=False (R2 disposable mode)')
        if not self.is_fixture and not self.chrome_session_id:
            raise ValueError('R2 mode requires chrome_session_id (GPT pin)')
        self.catalog = ProjectCatalog(data_dir / 'project_catalog.json')
        self.store = ProjectLoopStore(data_dir / 'project_tasks.json')
        self.sessions = SessionStore(data_dir / 'sessions.json')
        self.events = DesktopEvents(data_dir / 'desktop_events.jsonl')
        self.projects = {hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:16]: p.resolve()
                         for p in projects}
        for p in self.projects.values():
            self._guard_project_path(p)
            self.catalog.add_extra(str(p))
        if self.catalog.selected not in [str(p) for p in self.projects.values()] and projects:
            self.catalog.set_selected(str(projects[0].resolve()))
        self.busy = False
        self.stopping = False
        self.preview = None
        self.preview_id = None
        self.operation = None
        self.current_task = None
        self.source_draft = None
        self.runner = None
        self.worker = None
        self.cancel = threading.Event()
        self.requests = {}
        self.message = ('Disposable hello sandbox. Live Send DISARMED до явного owner arm.'
                        if not self.is_fixture else
                        'Выберите тестовый проект и опишите цель.')
        self.closed = False

    def _readiness_snapshot(self, *, fresh=False) -> dict:
        """Fixture → fixture status; real → probe (never invent ready)."""
        if self.is_fixture:
            return {
                'status': 'fixture',
                'ready': True,
                'live_send_armed': False,
                'blockers': [],
                'backend_ok': True,
            }
        if self.readiness_probe is None:
            return {
                'status': 'not_ready',
                'ready': False,
                'live_send_armed': is_live_send_armed(),
                'blockers': ['readiness_probe_missing'],
                'backend_ok': True,
            }
        try:
            probe = self.readiness_guard if fresh else self.readiness_probe
            snap = dict(probe() or {})
        except Exception as exc:  # noqa: BLE001
            return {
                'status': 'not_ready',
                'ready': False,
                'live_send_armed': is_live_send_armed(),
                'blockers': ['readiness_probe_error'],
                'error': str(exc),
                'backend_ok': True,
            }
        op = (self.sessions._data.get('chrome_operations') or {}).get(self.chrome_session_id) or {}
        if op.get('state') in ('pending', 'uncertain'):
            snap.update(status='blocked', ready=False)
            snap['blockers'] = list(snap.get('blockers') or []) + ['r2_sessions_blocked']
        snap.setdefault('backend_ok', True)
        snap['live_send_armed'] = is_live_send_armed()
        if not snap.get('live_send_armed'):
            snap['status'] = 'disarmed'
            snap['ready'] = False
            blockers = list(snap.get('blockers') or [])
            if 'live_send_disarmed' not in blockers:
                blockers.append('live_send_disarmed')
            snap['blockers'] = blockers
        return snap

    def _assert_real_launch_allowed(self) -> dict:
        """Refuse real confirm/run while disarmed or not ready (before providers)."""
        require_live_send_armed(action='confirm_start')
        ready = self._readiness_snapshot(fresh=True)
        if not ready.get('ready') or ready.get('status') != 'ready':
            raise RuntimeError(
                f"Live Send отказ: readiness={ready.get('status')} "
                f"blockers={ready.get('blockers')}"
            )
        return ready

    def _guard_project_path(self, path: Path) -> Path:
        p = path.resolve()
        if p.is_symlink() or path.is_symlink() or not p.is_dir():
            raise ValueError('Путь проекта изменился')
        if self.sandbox_root is not None:
            try:
                p.relative_to(self.sandbox_root)
            except ValueError as exc:
                raise ValueError(f'Проект вне disposable sandbox: {p}') from exc
        return p

    def _session_id(self, project_id: str) -> str:
        if self.chrome_session_id:
            return self.chrome_session_id
        return 'fixture-' + project_id

    def _project(self, project_id):
        if project_id not in self.projects:
            raise ValueError('Неизвестный проект')
        p = self.projects[project_id]
        if p.resolve() != p or p.is_symlink() or not p.is_dir():
            raise ValueError('Путь проекта изменился')
        return self._guard_project_path(p)

    def _project_id_for(self, path: Path) -> str:
        return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]

    def _command_for(self, project: Path) -> str:
        binding = self.catalog.binding_for(str(project))
        cmd = (binding.test_cmd or '').strip() or self.command
        error = validate_approved_test_cmd(cmd)
        if error:
            # Fall back to service default if binding still has git-status placeholder.
            if cmd != self.command and validate_approved_test_cmd(self.command) is None:
                return self.command
            raise ValueError(error)
        return cmd

    def _allowed_for(self, project: Path) -> list[str]:
        binding = self.catalog.binding_for(str(project))
        if binding.allowed_paths:
            return list(binding.allowed_paths)
        return list(self.allowed_paths)

    def _ensure_idle(self):
        if self.closed or self.busy:
            raise ValueError('Дождитесь завершения текущей операции')

    def select_project(self, project_id):
        with self.lock:
            self._ensure_idle()
            self.catalog.set_selected(str(self._project(project_id)))
            self.preview = self.preview_id = None
            self.current_task = self.operation = None
            self.message = 'Выберите цель для тестового проекта.'
        return {}

    def add_local_project(self, source_path):
        """R3: register a disposable sandbox copy of a local project (never mutates source)."""
        with self.lock:
            self._ensure_idle()
            if self.is_fixture or self.sandbox_root is None:
                raise ValueError('Добавление проектов доступно только в disposable sandbox (R2/R3)')
            if not isinstance(source_path, str) or not source_path.strip() or len(source_path) > 4000:
                raise ValueError('Укажите путь к локальной папке проекта')
            self.cancel = threading.Event()
            self.busy, self.stopping = True, False
            self.operation = uuid.uuid4().hex
            op = self.operation
            self.preview = self.preview_id = None
            self.message = 'Готовлю disposable-копию проекта. Оригинал не изменяется.'
            self.events.append(op, 'add_project', self.message, source='host')
            source = source_path.strip()

            def work():
                try:
                    from cli_dispatcher.desktop_r3 import (
                        R3_KIND_COPY,
                        ensure_host_check,
                        infer_allowed_paths,
                        materialize_disposable_copy,
                    )
                    copy = materialize_disposable_copy(Path(source), self.sandbox_root)
                    cmd = ensure_host_check(copy)
                    allowed = infer_allowed_paths(copy)
                    if 'bridge_host_check.py' in cmd and 'bridge_host_check.py' not in allowed:
                        allowed = list(allowed) + ['bridge_host_check.py']
                    pid = self._project_id_for(copy)
                    with self.lock:
                        if self.cancel.is_set():
                            # Best-effort cleanup of unused copy if cancelled mid-way.
                            self.message = 'Добавление отменено. Оригинал не менялся.'
                        else:
                            self.projects[pid] = copy
                            self.catalog.add_extra(str(copy))
                            self.catalog.update_binding(
                                str(copy),
                                test_cmd=cmd,
                                title=copy.name,
                                kind=R3_KIND_COPY,
                                source_origin=str(Path(source).resolve()),
                                allowed_paths=allowed,
                                chrome_session_id=self._session_id(pid),
                            )
                            self.catalog.set_selected(str(copy))
                            if self.sandbox_root is not None:
                                from cli_dispatcher.desktop_r3 import persist_projects_index
                                persist_projects_index(self.sandbox_root, self.projects.values())
                            self.message = (
                                f'Добавлена disposable-копия «{copy.name}». '
                                'Работа только с копией; Live Send по-прежнему DISARMED.'
                            )
                        self.events.append(op, 'add_project_result', self.message, source='host',
                                           project_id=pid if not self.cancel.is_set() else None)
                except Exception as exc:
                    self._error(op, exc)
                finally:
                    with self.lock:
                        self.busy = self.stopping = False
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
            return {'operation_id': op}

    def prepare_task(self, project_id, goal, draft_id=None):
        with self.lock:
            self._ensure_idle()
            project = self._project(project_id)
            if not isinstance(goal, str) or not goal.strip() or len(goal) > 10000:
                raise ValueError('Введите цель длиной до 10000 символов')
            if draft_id:
                draft = self.store.get(draft_id)
                if not draft or draft.state != 'draft' or draft.project != str(project) or draft.goal != goal.strip():
                    raise ValueError('Черновик изменился или недоступен')
            self.source_draft = draft_id
            cmd = self._command_for(project)
            allowed = self._allowed_for(project)
            error = validate_approved_test_cmd(cmd)
            if error:
                raise ValueError(error)
            self.catalog.set_selected(str(project))
            session_id = self._session_id(project_id)
            self.catalog.update_binding(str(project), test_cmd=cmd, last_goal=goal.strip(),
                                        chrome_session_id=session_id, allowed_paths=allowed)
            self.preview = self.preview_id = None
            self.cancel = threading.Event()
            self.busy, self.stopping = True, False
            self.operation = uuid.uuid4().hex
            op = self.operation
            self.current_task = None
            self.message = 'Собираю контекст. Отправок нет.'
            self.events.append(op, 'prepare', self.message, source='host')

            def work():
                try:
                    value = self.prepare(project, goal.strip(), session_id,
                                         cmd, allowed_paths=list(allowed))
                    with self.lock:
                        if self.cancel.is_set():
                            self.message = 'Подготовка отменена. Ничего не запущено.'
                        elif value.error or value.secrets_detected:
                            raise ValueError(value.error or 'Контекст содержит секреты')
                        else:
                            self.preview, self.preview_id = value, uuid.uuid4().hex
                            self.message = 'Контекст готов. Нужно подтверждение.'
                        self.events.append(op, 'prepare_result', self.message, source='host')
                except Exception as exc:
                    self._error(op, exc)
                finally:
                    with self.lock:
                        self.busy = self.stopping = False
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
            return {'operation_id': op}

    def confirm_start(self, preview_id, request_id):
        with self.lock:
            if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
                raise ValueError('Invalid request ID')
            if request_id in self.requests:
                previous = self.requests[request_id]
                if previous['preview_id'] != preview_id:
                    raise ValueError('Request ID reused for a different preview')
                return previous
            self._ensure_idle()
            if not self.preview or preview_id != self.preview_id:
                raise ValueError('Подготовьте новый запуск: подтверждение недействительно')
            # Real mode: refuse BEFORE provider construction / runner (preview ≠ live arm).
            if not self.is_fixture:
                self._assert_real_launch_allowed()
            preview = self.preview
            binding = self.catalog.binding_for(preview.project)
            if (binding.last_goal != preview.goal or binding.chrome_session_id != preview.chrome_session_id
                    or binding.test_cmd != preview.test_cmd
                    or self.catalog.selected != preview.project):
                self.preview = self.preview_id = None
                raise ValueError('Настройки изменились. Подготовьте новый запуск')
            drift = verify_preview_unchanged(preview)
            if drift:
                self.preview = self.preview_id = None
                raise ValueError(drift)
            op = self.operation
            self.preview = self.preview_id = None
            self.busy, self.stopping = True, False
            self.cancel = threading.Event()
            stop_event = self.cancel
            result = {'operation_id': op, 'preview_id': preview_id}
            self.requests[request_id] = result
            self.message = 'Запуск подтверждён.'

            def work():
                providers = []
                try:
                    if stop_event.is_set():
                        return
                    if not self.is_fixture:
                        # Recheck immediately before factory/runner (arm can flip off).
                        self._assert_real_launch_allowed()
                    providers = [TrackedProvider(p, stop_event) for p in self.factory(Path(preview.project))]
                    def phase(name, details):
                        task_id = details.get('task_id') or self.store.active_id()
                        rec = self.store.get(task_id) if task_id else None
                        if rec and self.source_draft:
                            draft = self.store.get(self.source_draft)
                            if draft and draft.state == 'draft':
                                rec.title = draft.title or task_title(draft.goal)
                                self.store.update(rec)
                                self.store.delete_task(draft.id, confirm=True)
                            self.source_draft = None
                        display = 'review' if name == 'coordinator' and rec and rec.executor_count else name
                        with self.lock:
                            self.current_task = task_id or self.current_task
                        self.events.append(op, 'phase', display, phase=name, source='runner',
                                           task_id=task_id, details=details)
                    runner = self.runner_factory(self.store, *providers, session_store=self.sessions,
                        should_stop=stop_event.is_set, on_phase=phase,
                        on_event=lambda ev: self.events.append(op, ev.kind, ev.summary,
                                                             source=ev.provider, detail=ev.detail))
                    with self.lock:
                        self.runner = runner
                    if stop_event.is_set():
                        return
                    if not self.is_fixture:
                        self._assert_real_launch_allowed()
                    rec = runner.run(preview, approved=True)
                    with self.lock:
                        self.current_task = rec.id
                        self.message = rec.reason or rec.error or rec.state
                        result['task_id'] = rec.id
                    # Validation can return an unpersisted needs_user record.
                    if self.store.get(rec.id) is None:
                        self.events.append(op, 'error', rec.error or rec.reason or rec.state, source='runner')
                    self.events.append(op, 'result', rec.state, source='runner', task_id=rec.id,
                                       outcome=rec.state, detail=rec.reason or rec.error)
                except Exception as exc:
                    self._error(op, exc)
                    tid = self.store.active_id() or self.current_task
                    rec = self.store.get(tid) if tid else None
                    if rec:
                        rec.state, rec.phase = 'needs_user', 'needs_user'
                        rec.error = 'Worker interrupted; no automatic retry'
                        self.store.update(rec)  # pending evidence is deliberately retained
                finally:
                    for provider in providers:
                        provider.wait()
                    with self.lock:
                        self.runner = None
                        self.busy = self.stopping = False
                        if stop_event.is_set():
                            self.message = 'Остановлено. Автоматического повтора нет.'
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
            return result.copy()

    def _error(self, op, exc):
        with self.lock:
            self.message = str(exc)
        self.events.append(op, 'error', str(exc), source='host')

    def stop_task(self, operation_id):
        with self.lock:
            if operation_id != self.operation:
                raise ValueError('Неизвестная операция')
            self.cancel.set()
            self.preview = self.preview_id = None
            self.stopping = self.busy
            self.message = 'Останавливаю…' if self.busy else 'Подготовка отменена.'
            runner = self.runner
        if runner:
            # stop can wait for process termination; never block the RPC/UI thread.
            threading.Thread(target=runner.stop, daemon=True).start()
        return {}

    def add_task(self, project_id, goal):
        with self.lock:
            self._ensure_idle()
            project = self._project(project_id)
            if not isinstance(goal, str) or not goal.strip() or len(goal) > 10000:
                raise ValueError('Введите задачу длиной до 10000 символов')
            rec = self.store.create(project=str(project), goal=goal.strip(),
                chrome_session_id=self._session_id(project_id), test_cmd=self._command_for(project),
                allowed_paths=list(self._allowed_for(project)))
            rec.state = rec.phase = 'draft'
            rec.title = task_title(goal)
            self.store.update(rec)
            self.catalog.set_selected(str(project))
            self.preview = self.preview_id = None
            self.current_task = rec.id
            self.operation = self.source_draft = None
            self.message = 'Черновик сохранён. Отправок нет.'
            return {'task_id': rec.id}

    def delete_task(self, task_id, confirm=False):
        with self.lock:
            self._ensure_idle()
            rec = self.store.get(task_id)
            if not rec or rec.project not in [str(p) for p in self.projects.values()]:
                raise ValueError('Неизвестная задача')
            if confirm is not True or not self.store.delete_task(task_id, confirm=True):
                raise ValueError('Удаление не подтверждено или задача ещё выполняется')
            if self.current_task == task_id:
                self.current_task = None
            if self.source_draft == task_id:
                self.preview = self.preview_id = None
                self.source_draft = None
            self.message = 'Запись удалена из истории. Файлы проекта сохранены.'
            return {}

    def get_task(self, task_id):
        rec = self.store.get(task_id)
        if not rec:
            raise ValueError('Неизвестная задача')
        public = rec.to_public_dict()
        public['title'] = rec.title or task_title(rec.goal)
        public.pop('artifact_path', None)
        public['stages'] = build_stage_rows(phase=rec.phase, state=rec.state, history=rec.history,
            executor_count=rec.executor_count, last_checks_passed=rec.last_checks_passed,
            reason=rec.reason, error=rec.error)
        artifact = self.store.read_artifact(task_id) or {}
        public['reports'] = artifact.get('reports', [])
        return public

    def get_snapshot(self):
        with self.lock:
            preview = None
            if self.preview:
                preview = self.preview.to_public_dict()
                preview.update(preview_id=self.preview_id, payload=self.preview.payload,
                               omissions=[asdict(o) for o in self.preview.omissions])
            readiness = self._readiness_snapshot()
            armed = False if self.is_fixture else bool(is_live_send_armed())
            project_rows = []
            for k, p in self.projects.items():
                binding = self.catalog.binding_for(str(p))
                project_rows.append(dict(
                    id=k, name=p.name, path=str(p),
                    kind=binding.kind or ('hello' if p.name.startswith('hello_') else ''),
                    source_origin=binding.source_origin or '',
                    test_cmd=binding.test_cmd or self.command,
                    allowed_paths=list(binding.allowed_paths or self.allowed_paths),
                ))
            selected_id = next((k for k, p in self.projects.items() if str(p) == self.catalog.selected), '')
            selected_row = next((row for row in project_rows if row['id'] == selected_id), None)
            gpt_status = 'fixture'
            cursor_status = 'fixture'
            if not self.is_fixture:
                detail = readiness if isinstance(readiness, dict) else {}
                chat = detail.get('chat') or {}
                if detail.get('status') == 'blocked':
                    gpt_status = 'blocked'
                elif chat.get('authorized') is True and detail.get('pin_open'):
                    gpt_status = 'connected'
                elif detail.get('cdp', {}).get('cdp_ok'):
                    gpt_status = 'cdp_ok_pin_pending'
                else:
                    gpt_status = 'disconnected'
                cursor_status = 'available' if detail.get('cursor_available') else 'missing'
            return dict(
                protocol_version=1, fixture=self.is_fixture,
                mode='fixture' if self.is_fixture else 'real',
                sandbox=self.sandbox_root is not None,
                live_send_armed=armed,
                readiness=readiness.get('status'),
                readiness_blockers=list(readiness.get('blockers') or []),
                readiness_detail=readiness,
                gpt_status=gpt_status,
                cursor_status=cursor_status,
                can_add_projects=bool(self.sandbox_root is not None and not self.is_fixture),
                backend_ok=True,
                chrome_session_id=self.chrome_session_id,
                default_goal=(self.default_goal if self.default_goal is not None else
                              ('Записать ready в result.txt и проверить результат'
                               if self.is_fixture else '')),
                busy=self.busy, stopping=self.stopping,
                message=self.message, operation_id=self.operation, task_id=self.current_task,
                selected=selected_id,
                selected_meta=selected_row,
                projects=project_rows,
                preview=preview, tasks=[dict(id=r.id, title=r.title or task_title(r.goal), goal=r.goal, state=r.state, project=r.project)
                                       for r in reversed(self.store.list())])

    def get_events(self, after_seq=0):
        return self.events.read(after_seq)

    def export_text(self, kind, task_id=None):
        """Local text export only. No provider calls, clipboard writes or arbitrary paths."""
        if kind not in ('report', 'logs'):
            raise ValueError('Неизвестный вид экспорта')
        with self.events.lock:
            events = [dict(row) for row in self.events.rows]
        if kind == 'logs':
            return {'text': '\n'.join(json.dumps(row, ensure_ascii=False) for row in events),
                    'event_count': len(events)}
        if not task_id:
            task_id = self.current_task or next((r.id for r in reversed(self.store.list())
                if r.project == self.catalog.selected), None)
        task = self.get_task(task_id) if task_id else None
        state = task['state'] if task else 'задача ещё не запущена'
        lines = ['Bridge R2 — отчёт',
                 'Режим: ' + ('fixture' if self.is_fixture else 'реальные адаптеры'),
                 'Live Send: ' + ('разрешён' if not self.is_fixture and is_live_send_armed() else 'DISARMED'),
                 'Проект: ' + (task['project'] if task else self.catalog.selected or 'не выбран'),
                 'Состояние: ' + state]
        if task:
            lines += ['Задача: ' + task['goal'], 'ID: ' + task['id'],
                      'Этап: ' + task['phase'],
                      'Запусков Cursor: ' + str(task['executor_count']),
                      'Проверки: ' + ('пропущены' if task['last_checks_skipped'] else
                          'PASS' if task['last_checks_passed'] is True else
                          'FAIL' if task['last_checks_passed'] is False else 'не выполнялись'),
                      'Команда проверки: ' + task['test_cmd'],
                      'Итог: ' + (task['reason'] or task['error'] or state)]
            for report in task.get('reports', []):
                lines += ['', '--- ' + report['kind'] + ' ---', report['text']]
            # Match operation IDs too: provider events lack task_id.
            operations = {row.get('operation_id') for row in events if row.get('task_id') == task_id}
            events = [row for row in events if row.get('task_id') == task_id
                      or (row.get('operation_id') and row.get('operation_id') in operations)]
        else:
            if self.preview:
                lines += ['Задача: ' + self.preview.goal, 'Запуск требует отдельного подтверждения.']
            lines += ['Статус: ' + self.message]
            events = [row for row in events if row.get('operation_id') == self.operation] if self.operation else []
        lines += ['', '--- Журнал задачи (' + str(len(events)) + ' событий) ---']
        lines.extend(json.dumps(row, ensure_ascii=False) for row in events)
        return {'text': '\n'.join(lines), 'event_count': len(events)}

    def close(self):
        with self.lock:
            if self.busy:
                raise RuntimeError('Сначала остановите текущую задачу')
            self.closed = True
            self.instance.close()


class DesktopApi:
    """Only this facade is exposed to JavaScript, never service internals."""
    def __init__(self, service, on_ui_ready=None):
        self._service = service
        self._on_ui_ready = on_ui_ready

    def _call(self, method, *args):
        try:
            return {'ok': True, 'data': getattr(self._service, method)(*args)}
        except Exception as exc:
            return {'ok': False, 'error': {'code': 'REQUEST_BLOCKED', 'message': str(exc),
                                          'safe_next_action': 'Проверьте состояние задачи'}}

    def ui_ready(self):
        """Reveal the host window only; never authorizes or starts a task."""
        try:
            if self._on_ui_ready:
                self._on_ui_ready()
            return {'ok': True, 'data': {}}
        except Exception as exc:
            return {'ok': False, 'error': {'code': 'WINDOW_NOT_READY', 'message': str(exc)}}

    def get_snapshot(self):
        return self._call('get_snapshot')

    def select_project(self, project_id):
        return self._call('select_project', project_id)

    def add_local_project(self, source_path):
        return self._call('add_local_project', source_path)

    def prepare_task(self, project_id, goal, draft_id=None):
        return self._call('prepare_task', project_id, goal, draft_id)

    def add_task(self, project_id, goal):
        return self._call('add_task', project_id, goal)

    def delete_task(self, task_id, confirm=False):
        return self._call('delete_task', task_id, confirm)

    def confirm_start(self, preview_id, request_id):
        return self._call('confirm_start', preview_id, request_id)

    def stop_task(self, operation_id):
        return self._call('stop_task', operation_id)

    def get_task(self, task_id):
        return self._call('get_task', task_id)

    def get_events(self, after_seq=0):
        return self._call('get_events', after_seq)

    def export_text(self, kind, task_id=None):
        return self._call('export_text', kind, task_id)
