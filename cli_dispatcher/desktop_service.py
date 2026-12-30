"""Tk-independent application boundary. Runs the EXISTING ProjectLoopRunner."""
from __future__ import annotations
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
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
from cli_dispatcher.result_launch import ResultApps
from cli_dispatcher.task_authorization import TaskAuthorization, scoped_readiness, infrastructure_ready
from cli_dispatcher.task_plan import host_plan_verdict, scope_key, validate_plan
from cli_dispatcher.connection_metrics import connection_trace, measured_lock, stage, public_trace
from cli_dispatcher.context_lifecycle import UsageObservations, acp_usage


def _agent_log(hypothesis_id, location, message, data):
    # #region agent log
    try:
        line = json.dumps({
            'sessionId': '06e71f', 'runId': 'pre', 'hypothesisId': hypothesis_id,
            'location': location, 'message': message, 'data': data,
            'timestamp': int(time.time() * 1000),
        }, ensure_ascii=False)
        with Path(r'c:\Dev\DS\ChatGPT_Cursor_Bridge\.cursor\debug-06e71f.log').open('a', encoding='utf-8') as handle:
            handle.write(line + '\n')
    except Exception:
        pass
    # #endregion


def task_title(goal: str) -> str:
    if 'hello_dispatcher.txt' in goal and 'GPT_CURSOR_BRIDGE_OK' in goal:
        return 'Проверка связки GPT → Cursor'
    text = re.sub(r'\s+', ' ', goal.strip()).strip('#*` ')
    sentence = re.split(r'(?<=[.!?])\s', text, maxsplit=1)[0]
    if len(sentence) <= 72:
        return sentence or 'Новая задача'
    short = sentence[:69].rsplit(' ', 1)[0] or sentence[:69]
    return short + '…'


def user_problem(detail, phase=""):
    text = str(detail or "")
    low = text.lower()
    stage = {"coordinator":"получение плана GPT", "executor":"выполнение Cursor", "host_tests":"проверка результата", "review":"оценка GPT"}.get(phase, "связь с ChatGPT")
    if any(x in low for x in ("attach", "filechooser", "вложени")):
        return ("Не удалось подтвердить прикрепление файла к ChatGPT. "
                "Задача остановлена, чтобы избежать повторной отправки. "
                "Этап: прикрепление контекста. Проверьте вложение в выбранном чате и журнал.")
    if any(x in low for x in ("uncertain", "resend", "pending")):
        return ("Не удалось подтвердить доставку сообщения в ChatGPT. "
                "Задача остановлена без повтора. Этап: отправка и подтверждение. "
                "Проверьте выбранный чат и журнал перед дальнейшими действиями.")
    if "pin" in low:
        return "Выбранный чат ChatGPT изменился. Этап: проверка чата. Верните закреплённый чат и проверьте подключение."
    if "stream" in low:
        return "ChatGPT ещё отвечает. Этап: ожидание ответа. Дождитесь завершения ответа или остановите задачу."
    if any(x in low for x in ("timeout", "timed out", "connect", "cdp", "chrome")):
        return f"Не удалось завершить связь с ChatGPT. Этап: {stage}. Проверьте подключение и журнал; отправка могла остаться неподтверждённой."
    if phase in ("executor", "host_tests"):
        return f"Не удалось завершить проверку задачи. Этап: {stage}. Изменения сохранены; откройте журнал и результаты проверок."
    return text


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


def _read_gpt_status(gpt, timeout):
    """Status poll may bound the focus wait. A send still calls read() with the default."""
    if timeout is None:
        return gpt.read()
    return gpt.read(timeout=timeout)


class DesktopService:
    production = False
    def __init__(self, data_dir: Path, projects: list[Path], provider_factory, test_cmd: str,
                 *, prepare=prepare_project, runner_factory=ProjectLoopRunner,
                 chrome_session_id: str | None = None, sandbox_root: Path | None = None,
                 is_fixture: bool = True, allowed_paths: list[str] | None = None,
                 readiness_probe=None, readiness_guard=None, default_goal: str | None = None,
                 supports_task_permissions=False, analysis_offline_provider=None, analysis_probe=None,
                 extension_config_dir: Path | None = None):
        self.data_dir = data_dir
        self._context_usage = UsageObservations()
        self._context_acp_root = Path.home() / '.cursor' / 'acp-sessions'
        self._context_projects_root = Path.home() / '.cursor' / 'projects'
        self.analysis = None
        self.auto_transfer_live = None
        self.acp_live = None
        self.acp_pair = None
        self._acp_journal = None
        self._acp_client_factory = None
        self._acp_gpt_factory = None
        self.auto_chat_catalog = None
        self.auto_transfer_binding = None
        self.auto_unsent_close = None
        self.analysis_preview = None
        self.analysis_operation = None
        self.analysis_authorization = None
        self.analysis_error = ''
        self.analysis_offline_provider = analysis_offline_provider
        self.analysis_probe = analysis_probe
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
        self.extension_config_dir = (Path(extension_config_dir).resolve()
                                     if extension_config_dir is not None else None)
        self.chrome_session_id = (chrome_session_id or '').strip() or None
        self.allowed_paths = list(allowed_paths) if allowed_paths else ['result.txt']
        self.readiness_probe = readiness_probe
        self.readiness_guard = readiness_guard or readiness_probe
        self.default_goal = default_goal
        self.supports_task_permissions = bool(supports_task_permissions and not is_fixture)
        self.user_projects_only = False
        self.task_authorization = None
        self.authorized_preview = None
        self.execution_plan = None
        self.approved_files = set()
        self.plan_event = threading.Event()
        if self.sandbox_root is not None and self.is_fixture:
            raise ValueError('sandbox_root requires is_fixture=False (R2 disposable mode)')
        if not self.is_fixture and not self.chrome_session_id:
            raise ValueError('R2 mode requires chrome_session_id (GPT pin)')
        self.catalog = ProjectCatalog(data_dir / 'project_catalog.json')
        self.store = ProjectLoopStore(data_dir / 'project_tasks.json')
        self.sessions = SessionStore(data_dir / 'sessions.json')
        self.events = DesktopEvents(data_dir / 'desktop_events.jsonl')
        from cli_dispatcher.delivery_notify import NotificationDispatcher
        self._notifications = None if self.is_fixture else NotificationDispatcher(
            data_dir, report=lambda event, task_id, result: self.events.append(
                task_id, 'notifications', event, **result))
        self.result_apps = ResultApps(data_dir)
        from cli_dispatcher.result_promotion import ResultPromotion
        self.result_promotion = ResultPromotion(data_dir)
        self.projects = {hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:16]: p.resolve()
                         for p in projects}
        for p in self.projects.values():
            self._guard_project_path(p)
            self.catalog.add_extra(str(p), select=False)
        if self.catalog.selected not in [str(p) for p in self.projects.values()] and projects:
            self.catalog.set_selected(str(projects[0].resolve()))
        self.busy = False
        self.stopping = False
        self._gpt_channel_view_id = None
        self.preview = None
        self.preview_id = None
        self.operation = None
        self.current_task = next((r.id for r in reversed(self.store.list())
            if self._same_project(r.project, self.catalog.selected) and not r.archived
            and self.catalog.binding_for(r.project).last_task_id == r.id), None)
        self.source_draft = None
        self.runner = None
        self.worker = None
        self.cancel = threading.Event()
        self.requests = {}
        self.message = ('Выберите проект и опишите задачу. Отправка только после вашего разрешения.'
                        if not self.is_fixture else
                        'Выберите тестовый проект и опишите цель.')
        self.closed = False
        self.connection = None
        from cli_dispatcher.codex_rate_limits import CodexRateLimits
        from cli_dispatcher.cursor_rate_limits import CursorRateLimits
        self.codex_rate_limits = None if self.is_fixture else CodexRateLimits()
        self.cursor_rate_limits = None if self.is_fixture else CursorRateLimits()

    def refresh_codex_rate_limits(self):
        if self.codex_rate_limits is not None:
            self.codex_rate_limits.start()
            self.codex_rate_limits.refresh()
        return {}

    def refresh_cursor_rate_limits(self):
        if self.cursor_rate_limits is not None:
            self.cursor_rate_limits.start()
            self.cursor_rate_limits.refresh()
        return {}

    def ensure_connection(self):
        with self.lock:
            self._ensure_idle()
            if self.closed or self.connection is None:
                raise RuntimeError('Фоновое подключение недоступно')
            return self.connection.start()

    def open_gpt_login(self):
        with self.lock:
            self._ensure_idle()
            if self.connection is None:
                raise ValueError('Подключение ещё не подготовлено')
            return self.connection.show_login()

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
            # Keep the stronger journal block visible even when permission is absent.
            if snap.get('status') != 'blocked':
                snap['status'] = 'disarmed'
            snap['ready'] = False
            blockers = list(snap.get('blockers') or [])
            if 'live_send_disarmed' not in blockers:
                blockers.append('live_send_disarmed')
            snap['blockers'] = blockers
        if self.task_authorization is not None:
            try:
                snap = scoped_readiness(snap, self.task_authorization,
                                        project=self.catalog.selected, pin=self.chrome_session_id)
            except RuntimeError:
                pass  # Revoked permission never becomes READY.
        return snap

    def _assert_real_launch_allowed(self) -> dict:
        """Refuse real confirm/run while disarmed or not ready (before providers)."""
        if self.task_authorization is not None:
            self.task_authorization.require('factory', project=self.catalog.selected, pin=self.chrome_session_id)
        else:
            require_live_send_armed(action='confirm_start')
        ready = self._readiness_snapshot(fresh=True)
        if not ready.get('ready') or ready.get('status') != 'ready':
            raise RuntimeError(
                f"Live Send отказ: readiness={ready.get('status')} "
                f"blockers={ready.get('blockers')}"
            )
        return ready

    def _clear_permission(self):
        if self.task_authorization is not None:
            self.task_authorization.revoke()
        self.task_authorization = None
        self.authorized_preview = None
        self.execution_plan = None
        self.approved_files = set()
        self.plan_event.set()

    def _validate_binding(self, preview):
        binding = self.catalog.binding_for(preview.project)
        if (binding.last_goal != preview.goal or binding.chrome_session_id != preview.chrome_session_id
                or binding.test_cmd != preview.test_cmd or self.catalog.selected != preview.project):
            raise ValueError('Проект или условия изменились. Подготовьте новый контекст.')
        self._project(self._project_id_for(Path(preview.project)))

    def request_plan(self, preview_id, request_id, consent=False):
        """Explicit UI consent for ONE coordinator planning send, never global ARM."""
        with self.lock:
            if not self.supports_task_permissions or consent is not True:
                raise ValueError('Нужно явно разрешить GPT составить план')
            if not isinstance(request_id,str) or not 1<=len(request_id)<=128:
                raise ValueError('Invalid request ID')
            if request_id in self.requests:
                previous = self.requests[request_id]
                if previous['preview_id'] != preview_id:
                    raise ValueError('Подтверждение относится к другому контексту')
                return previous.copy()
            self._ensure_idle()
            if not self.preview or self.preview_id != preview_id:
                raise ValueError('Подготовьте новый контекст')
            preview = self.preview
            self._validate_binding(preview)
            drift = verify_preview_unchanged(preview)
            if drift:
                raise ValueError(drift)
            binding = self.catalog.binding_for(preview.project)
            origin = binding.source_origin or ''
            if origin and str(Path(origin).resolve()) == str(Path(preview.project).resolve()):
                raise ValueError('Разрешение нельзя выдать на оригинальный проект')
            self._clear_permission()
            self.task_authorization = TaskAuthorization(
                preview, preview_id, source_origin=origin, binding_paths=scope_key(binding.allowed_paths))
            from bridge.host_send_gate import register_live_grant
            register_live_grant(self.task_authorization)
            self.authorized_preview = preview
            self.plan_event = threading.Event()
            try:
                return self.confirm_start(preview_id, request_id)
            except Exception:
                self._clear_permission()
                raise

    def _assert_grant_scope(self, auth, rec=None):
        """The grant stays bound to the project, goal, pin, copy, and paths."""
        if auth is None or auth.revoked:
            raise ValueError('Разрешение задачи отозвано')
        preview = self.authorized_preview
        if preview is None:
            raise ValueError('Контекст разрешения отсутствует')
        self._validate_binding(preview)
        if (preview.goal != auth.goal or preview.test_cmd != auth.test_cmd
                or preview.content_hash != auth.content_hash
                or tuple(preview.allowed_paths) != tuple(auth.allowed_paths)
                or str(Path(preview.project).resolve()) != auth.work_copy):
            raise ValueError('Цель, копия или область разрешения изменились. Нужно новое разрешение.')
        binding = self.catalog.binding_for(preview.project)
        origin = str(Path(binding.source_origin).resolve()) if binding.source_origin else ''
        if origin != auth.source_origin or scope_key(binding.allowed_paths) != auth.binding_paths:
            raise ValueError('Область работы изменилась. Нужно новое разрешение.')
        if auth.source_origin and auth.source_origin == auth.work_copy:
            raise ValueError('Оригинальный проект менять нельзя')
        if rec is not None:
            try:
                auth.bind_task(rec.id)
                auth.require('status', project=rec.project, pin=rec.chrome_session_id,
                             task_id=rec.id, goal=rec.goal, test_cmd=rec.test_cmd)
            except RuntimeError as exc:
                raise ValueError(str(exc)) from exc

    def _accept_plan(self, auth, rec, plan, *, event):
        if auth.stage != 'execution':
            if auth.stage == 'planning':
                auth.pause_for_plan()
            auth.approve_execution()
        self.approved_files.update(plan['files'])
        rec.allowed_paths = sorted(self.approved_files)
        if rec.state == 'awaiting_plan':
            rec.state = 'running'
        rec.history.append(dict(event=event, files=list(plan['files'])))
        self.store.update(rec)
        self.store.add_report(rec.id, 'Plan', json.dumps(dict(plan, host=event), ensure_ascii=False))
        self.execution_plan = None
        self.plan_event.set()

    def _wait_for_plan(self, rec, decision):
        with self.lock:
            auth = self.task_authorization
            if auth is None:
                raise RuntimeError('Разрешение задачи отсутствует')
            if self.cancel.is_set() or self.stopping:
                return False
            self._assert_grant_scope(auth, rec)
            plan = validate_plan(decision.plan, allowed_paths=auth.allowed_paths,
                                 dirty_paths=self.authorized_preview.dirty_paths)
            # The model flag is intentionally not an input to this decision.
            verdict = host_plan_verdict(
                decision.plan or {}, approved_files=self.approved_files,
                files=plan['files'], change_size=plan['change_size'],
                allowed_paths=auth.allowed_paths, dirty_paths=self.authorized_preview.dirty_paths,
                work_copy=auth.work_copy, source_origin=auth.source_origin, grant_project=auth.project)
            if verdict is None:
                if self.cancel.is_set() or auth.revoked:
                    return False
                self._accept_plan(auth, rec, plan, event='plan_host_allowed')
                self.message = 'План внутри разрешения. Cursor выполняет задачу.'
                self.events.append(self.operation, 'phase', 'execution', source='host', task_id=rec.id)
                return True
            auth.pause_for_plan()
            self.plan_event.clear()
            self.execution_plan = dict(plan, id=uuid.uuid4().hex, project=rec.project,
                                       task_id=rec.id, operation_id=self.operation, test_cmd=rec.test_cmd,
                                       instruction=decision.instruction, owner_reason=verdict)
            self.message = verdict
            rec.phase = 'awaiting_plan'
            rec.state = 'awaiting_plan'
            self.store.update(rec)
            self.store.add_report(rec.id, 'Plan', json.dumps(self.execution_plan, ensure_ascii=False))
            self.events.append(self.operation, 'phase', 'awaiting_plan', source='host', task_id=rec.id)
        while not self.plan_event.wait(.1):
            if self.cancel.is_set() or time.monotonic() >= auth.deadline:
                return False
        return not self.cancel.is_set() and not auth.revoked and auth.stage == 'execution'

    def approve_plan(self, plan_id, operation_id, consent=False):
        with self.lock:
            if consent is not True or not self.busy or self.stopping or self.cancel.is_set():
                raise ValueError('Задача остановлена или одобрение не дано')
            plan = self.execution_plan
            if not plan or plan['id'] != plan_id or self.operation != operation_id:
                raise ValueError('План устарел или относится к другой задаче')
            auth = self.task_authorization
            if auth is None:
                raise ValueError('Разрешение задачи отозвано')
            rec = self.store.get(plan['task_id'])
            if rec is None:
                raise ValueError('Задача не найдена')
            self._assert_grant_scope(auth, rec)
            if rec.executor_count == 0:
                drift = verify_preview_unchanged(self.authorized_preview)
                if drift:
                    raise ValueError(drift)
            validate_plan(
                dict(summary=plan['summary'], steps=plan['steps'], files=plan['files'],
                     change_size=plan['change_size'], requires_approval=bool(plan.get('requires_approval'))),
                allowed_paths=auth.allowed_paths,
                dirty_paths=self.authorized_preview.dirty_paths,
            )
            self._accept_plan(auth, rec, plan, event='plan_approved')
            self.message = 'План одобрен. Cursor выполняет задачу.'
            return {}

    def _guard_project_path(self, path: Path) -> Path:
        p = path.resolve()
        if p.is_symlink() or path.is_symlink() or not p.is_dir():
            raise ValueError('Путь проекта изменился')
        sandbox = getattr(self, 'sandbox_root', None)
        if sandbox is not None:
            try:
                p.relative_to(sandbox)
            except ValueError as exc:
                raise ValueError(f'Проект вне disposable sandbox: {p}') from exc
        return p

    def _session_id(self, project_id: str) -> str:
        if self.chrome_session_id:
            return self.chrome_session_id
        return 'fixture-' + project_id

    def _project(self, project_id):
        projects = getattr(self, 'projects', {})
        if project_id not in projects:
            matches = [(k,p) for k,p in projects.items()
                       if self._logical_id(k,p) == project_id]
            if matches:
                project_id = next((k for k,p in matches if str(p)==self.catalog.selected), matches[0][0])
        if project_id not in projects:
            raise ValueError('Неизвестный проект')
        p = projects[project_id]
        binding = self.catalog.binding_for(str(p))
        if binding.archived:
            raise ValueError('Сначала восстановите проект из архива')
        if self.user_projects_only and (binding.kind == 'hello' or p.name.startswith('hello_')):
            raise ValueError('Это демонстрационный тест. Добавьте или выберите свой проект.')
        if p.resolve() != p or p.is_symlink() or not p.is_dir():
            raise ValueError('Путь проекта изменился')
        return self._guard_project_path(p)

    def _logical_id(self, copy_id, path):
        if not self.catalog.binding_for(str(path)).source_origin:
            return copy_id
        return hashlib.sha256(self._origin(path).encode()).hexdigest()[:16]

    def _origin(self, path):
        """Stable logical identity, never derived from names or remotes."""
        seen = set()
        while path:
            key = str(Path(path).resolve()).casefold()
            if key in seen:
                return min(seen)
            seen.add(key)
            origin = self.catalog.binding_for(str(path)).source_origin
            if not origin:
                return key
            path = origin
        return ""

    def _same_project(self, a, b):
        return bool(a and b and self._origin(a) == self._origin(b))

    def _remember_task(self):
        if self.current_task:
            rec = self.store.get(self.current_task)
            if rec:
                for path in self.projects.values():
                    if self._same_project(path, rec.project):
                        self.catalog.update_binding(str(path), last_task_id=rec.id)

    def finish_checked_send(self, digest, confirm=False):
        """Retire a manually inspected uncertain attempt; NEVER replay or mark delivered."""
        with self.lock:
            self._ensure_idle()
            if confirm is not True or not self.chrome_session_id:
                raise ValueError('Подтвердите, что лично проверили выбранный чат')
            op = (self.sessions._data.get('chrome_operations') or {}).get(self.chrome_session_id) or {}
            if op.get('state') != 'uncertain' or not digest or op.get('digest') != digest:
                raise ValueError('Состояние отправки изменилось. Обновите проверку.')
            self.sessions.chrome_checked(self.chrome_session_id)
            self.events.append(self.operation or '', 'manual_send_review',
                               'Пользователь проверил чат. Старая попытка завершена без повтора и без подтверждения доставки.',
                               source='host', digest=digest)
            self.message = 'Старая попытка завершена после проверки чата. Повтор старого сообщения запрещён. Проверьте условия нового запуска.'
        return {}

    def _record_completed_version(self, rec):
        if rec.state == 'complete' and rec.ready_to_promote and self.sandbox_root is not None:
            from cli_dispatcher.project_versions import workspace_manifest, manifest_digest
            self.store.merge_artifact(rec.id, {
                'result_manifest': manifest_digest(workspace_manifest(Path(rec.project))),
                'accepted_parent_revision': self.catalog.binding_for(rec.project).profile.get('accepted_base_revision','')})

    def accept_task_result(self, task_id, confirm=False):
        """Keep an accepted internal version. Never promote to the original."""
        with self.lock:
            self._ensure_idle()
            if confirm is not True or self.sandbox_root is None:
                raise ValueError('Нужно явно принять результат для следующих задач')
            if self.preview is not None:
                raise ValueError('Сначала отмените подготовку другой задачи')
            rec = self.store.get(task_id)
            if (not rec or rec.archived or rec.state != 'complete' or not rec.ready_to_promote
                or not rec.scope_valid or not self._same_project(rec.project, self.catalog.selected)):
                raise ValueError('Принять можно только проверенный завершённый результат выбранного проекта')
            self._guard_project_path(Path(rec.project))
            from cli_dispatcher.project_versions import workspace_manifest, manifest_digest
            artifact = self.store.read_artifact(rec.id) or {}
            identity = self._origin(rec.project)
            current = self.catalog.accepted_for(identity)
            manifest = manifest_digest(workspace_manifest(Path(rec.project)))
            if artifact.get('result_manifest') and artifact['result_manifest'] != manifest:
                raise ValueError('Файлы изменились после завершения задачи. Непроверенные изменения не принимаю.')
            if current.get('task_id') == task_id and current.get('manifest_digest') == manifest:
                return {'accepted': current}
            parent = artifact.get('accepted_parent_revision', '')
            if parent != current.get('revision', ''):
                raise ValueError('Результат основан на прежней версии проекта. Принятую работу не перезаписываю.')
            self.cancel = threading.Event()
            self.busy, self.stopping = True, False
            self.operation = uuid.uuid4().hex
            op = self.operation
            self.message = 'Проверяю и сохраняю результат для следующих задач. Оригинал не меняется.'

            def work():
                try:
                    from cli_dispatcher.project_versions import snapshot_workspace
                    from cli_dispatcher.check_baseline import build_failure_set, classify_failures
                    candidate, initial = snapshot_workspace(Path(rec.project), self.sandbox_root)
                    checker = ProjectLoopRunner(self.store, None, None,
                        should_stop=self.cancel.is_set, provider_timeout_s=120)
                    with self.lock:
                        self.runner = checker
                    checked = checker._run_host_check_raw(rec.test_cmd, candidate)
                    failures = build_failure_set(checked.stdout, checked.stderr, checked.exit_code)
                    classification = classify_failures((artifact.get('check_baseline') or {}).get('keys', []), failures)
                    if checked.stopped or checked.skipped or not classification.task_related_passed:
                        raise ValueError('Повторная проверка результата не пройдена. Прежняя принятая версия сохранена.')
                    if manifest_digest(workspace_manifest(candidate)) != initial['manifest_digest']:
                        raise ValueError('Проверка изменила файлы результата. Принятая версия сохранена.')
                    if manifest_digest(workspace_manifest(Path(rec.project))) != manifest:
                        raise ValueError('Рабочие файлы изменились во время проверки. Принятая версия сохранена.')
                    _, version = snapshot_workspace(candidate, self.sandbox_root, accepted=True)
                    version.update(task_id=rec.id, parent_revision=parent, source_origin=identity)
                    with self.lock:
                        if self.cancel.is_set():
                            self.message = 'Принятие отменено. Прежняя версия сохранена.'
                            return
                        if self.catalog.accepted_for(identity).get('revision', '') != parent:
                            raise ValueError('Принятая версия изменилась во время проверки')
                        self.catalog.accept_version(identity, version)
                        self.store.add_report(rec.id, 'Принято для следующих задач',
                            'Сохранена внутренняя версия ' + version['revision'] + '. Оригинал не менялся.')
                        self.message = 'Результат принят для следующих задач. Оригинал не изменён.'
                        self.events.append(op, 'accepted_version', self.message, source='host', task_id=rec.id,
                                           revision=version['revision'])
                except Exception as exc:
                    self._error(op, exc)
                finally:
                    with self.lock:
                        self.runner = None
                        self.busy = self.stopping = False
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
            return {'operation_id': op}



    def focus_task(self, task_id):
        with self.lock:
            self._ensure_idle()
            rec = self.store.get(task_id)
            if not rec or not self._same_project(rec.project, self.catalog.selected):
                raise ValueError('Задача другого проекта')
            self.current_task = task_id
            self._remember_task()
        return {}

    def _project_id_for(self, path: Path) -> str:
        return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]

    def _command_for(self, project: Path) -> str:
        binding = self.catalog.binding_for(str(project))
        if self.user_projects_only and binding.kind == 'disposable_copy':
            from cli_dispatcher.desktop_r3 import ensure_host_check
            return ensure_host_check(project)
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
        if self.user_projects_only and binding.kind == 'disposable_copy':
            from cli_dispatcher.desktop_r3 import infer_allowed_paths
            return infer_allowed_paths(project)
        if binding.allowed_paths:
            return list(binding.allowed_paths)
        return list(self.allowed_paths)

    def _ensure_idle(self):
        if self.closed or self.busy:
            raise ValueError('Дождитесь завершения текущей операции')

    def select_project(self, project_id):
        with self.lock:
            self._ensure_idle()
            self._clear_permission()
            self._remember_task()
            selected=str(self._project(project_id))
            if self.acp_pair and selected!=self.catalog.selected:
                self.acp_pair.cancel_next_cursor_task('project_changed')
            self.catalog.set_selected(selected)
            self.preview = self.preview_id = None
            self.current_task = next((r.id for r in reversed(self.store.list())
                if self._same_project(r.project, self.catalog.selected)
                and self.catalog.binding_for(r.project).last_task_id == r.id and not r.archived), None)
            self.operation = None
            self.message = 'Проект выбран. Опишите новую задачу или откройте его историю.'
        return {}

    def archive_project(self, project_id, archived=True):
        with self.lock:
            self._ensure_idle()
            if not isinstance(archived, bool):
                raise ValueError('Неизвестный проект или действие')
            # Restore also accepts archived projects (the normal _project guard does not).
            paths = [p for k,p in self.projects.items() if k==project_id or self._logical_id(k,p)==project_id]
            if not paths:
                raise ValueError('Неизвестный проект или действие')
            path = str(paths[0])
            for candidate in self.projects.values():
                if self._same_project(candidate, path):
                    self.catalog.update_binding(str(candidate), archived=archived)
            if archived and self._same_project(self.catalog.selected, path):
                self._clear_permission()
                self.catalog.set_selected('')
                self.preview = self.preview_id = self.current_task = self.operation = None
            self.message = 'Проект в архиве. Файлы и история сохранены.' if archived else 'Проект восстановлен.'
        return {}

    def archive_task(self, task_id, archived=True):
        with self.lock:
            self._ensure_idle()
            rec = self.store.get(task_id)
            if not isinstance(archived, bool) or not rec or rec.project not in map(str,self.projects.values()):
                raise ValueError('Неизвестная задача')
            if rec.state not in ('draft','complete','done','needs_user','stopped','failed','error'):
                raise ValueError('Сначала остановите задачу')
            if self.source_draft == task_id:
                self._clear_permission()
                self.preview = self.preview_id = self.source_draft = None
            rec.archived = archived
            self.store.update(rec)
            if self.current_task == task_id:
                self.current_task = None
        return {}

    def begin_task(self, project_id):
        """A clean editor inside an explicitly selected project, no provider calls."""
        with self.lock:
            self._ensure_idle()
            project = self._project(project_id)
            if not self._same_project(project, self.catalog.selected):
                raise ValueError('Сначала выберите проект')
            self._clear_permission()
            self.preview = self.preview_id = self.current_task = self.operation = self.source_draft = None
            self.message = 'Новая задача. Опишите, что нужно изменить в выбранном проекте.'
        return {}

    def add_local_project(self, source_path):
        """R3: register a disposable sandbox copy of a local project (never mutates source)."""
        with self.lock:
            self._ensure_idle()
            self._clear_permission()
            if self.is_fixture or self.sandbox_root is None:
                raise ValueError('Добавление проектов доступно только в disposable sandbox (R2/R3)')
            if not isinstance(source_path, str) or not source_path.strip() or len(source_path) > 4000:
                raise ValueError('Укажите путь к локальной папке проекта')
            for pid, existing in self.projects.items():
                if self._same_project(existing, source_path.strip()):
                    self.select_project(pid)
                    self.message = 'Этот проект уже добавлен. Выбрана существующая запись.'
                    return {'project_id': pid, 'existing': True}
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
                        inspect_project,
                    )
                    copy = materialize_disposable_copy(Path(source), self.sandbox_root)
                    cmd = ensure_host_check(copy)
                    allowed = infer_allowed_paths(copy)
                    profile = inspect_project(copy, source=Path(source))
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
                                title=Path(source).name,
                                kind=R3_KIND_COPY,
                                source_origin=str(Path(source).resolve()),
                                allowed_paths=allowed,
                                chrome_session_id=self._session_id(pid),
                                profile=profile,
                            )
                            self.catalog.set_selected(str(copy))
                            if self.sandbox_root is not None:
                                from cli_dispatcher.desktop_r3 import persist_projects_index
                                persist_projects_index(self.sandbox_root, self.projects.values())
                            self.message = (
                                f'Подключён проект «{Path(source).name}». '
                                'Изменения будут в рабочей копии. Оригинал сохранён.'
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
            self._clear_permission()
            project = self._project(project_id)
            if self.user_projects_only and not self._same_project(project, self.catalog.selected):
                raise ValueError('Сначала выберите этот проект в списке')
            if not isinstance(goal, str) or not goal.strip() or len(goal) > 10000:
                raise ValueError('Введите цель длиной до 10000 символов')
            if draft_id:
                draft = self.store.get(draft_id)
                if not draft or draft.archived or draft.state != 'draft' or not self._same_project(draft.project, project) or draft.goal != goal.strip():
                    raise ValueError('Черновик изменился или недоступен')
            if draft_id:
                project = self._project(self._project_id_for(Path(draft.project)))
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
                    work_project = project
                    cmd_use = cmd
                    allowed_use = list(allowed)
                    session_use = session_id
                    prep_note = ''
                    if self.sandbox_root is not None:
                        from cli_dispatcher.desktop_r3 import (
                            NeedsUserWorkingCopy,
                            ensure_host_check,
                            infer_allowed_paths,
                            inspect_project,
                            persist_projects_index,
                            resolve_safe_working_copy,
                            R3_KIND_COPY,
                        )
                        binding = self.catalog.binding_for(str(project))
                        try:
                            accepted = self.catalog.accepted_for(self._origin(project))
                            if accepted:
                                from cli_dispatcher.project_versions import fork_accepted
                                work_project = fork_accepted(accepted, self.sandbox_root)
                                copy_meta = dict(rematerialized=True, dirty_paths=[],
                                    accepted_base_revision=accepted['revision'])
                            else:
                                work_project, copy_meta = resolve_safe_working_copy(
                                    project,
                                    source_origin=binding.source_origin,
                                    sandbox_root=self.sandbox_root,
                                )
                        except NeedsUserWorkingCopy as exc:
                            raise ValueError(str(exc)) from exc
                        if copy_meta.get('rematerialized'):
                            # Register the fresh copy; keep the dirty tree on disk untouched.
                            cmd_use = ensure_host_check(work_project)
                            allowed_use = infer_allowed_paths(work_project)
                            profile = inspect_project(
                                work_project,
                                source=Path(binding.source_origin) if binding.source_origin else None,
                            )
                            profile['accepted_base_revision'] = copy_meta.get('accepted_base_revision', '')
                            pid = self._project_id_for(work_project)
                            with self.lock:
                                self.projects[pid] = work_project
                                self.catalog.add_extra(str(work_project))
                                self.catalog.update_binding(
                                    str(work_project),
                                    test_cmd=cmd_use,
                                    title=binding.title or Path(binding.source_origin or work_project).name,
                                    kind=R3_KIND_COPY,
                                    source_origin=binding.source_origin,
                                    allowed_paths=allowed_use,
                                    chrome_session_id=self._session_id(pid),
                                    profile=profile,
                                    last_goal=goal.strip(),
                                )
                                self.catalog.set_selected(str(work_project))
                                persist_projects_index(self.sandbox_root, self.projects.values())
                            session_use = self._session_id(pid)
                            prep_note = (
                                'Обнаружены незакоммиченные файлы в прежней копии '
                                f"({', '.join(copy_meta.get('dirty_paths') or [])}). "
                                'Создана новая чистая рабочая копия; старые файлы не перезаписаны. '
                            )
                    if self.sandbox_root is not None and copy_meta.get('accepted_base_revision'):
                        prep_note = 'Продолжаю принятую версию проекта в новой рабочей копии. '
                    value = self.prepare(work_project, goal.strip(), session_use,
                                         cmd_use, allowed_paths=list(allowed_use))
                    with self.lock:
                        if self.cancel.is_set():
                            self.message = 'Подготовка отменена. Ничего не запущено.'
                        elif value.error or value.secrets_detected:
                            raise ValueError(value.error or 'Контекст содержит секреты')
                        else:
                            self.preview, self.preview_id = value, uuid.uuid4().hex
                            self.message = prep_note + (
                                'Контекст готов. Нужно подтверждение.'
                                if self.is_fixture or is_live_send_armed() else
                                'Контекст готов. Отправка агентам ещё не разрешена.'
                            )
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
            if self.task_authorization is not None and self.task_authorization.preview_id != preview_id:
                raise ValueError('Разрешение относится к другому контексту')
            # Real mode: refuse BEFORE provider construction / runner (preview ≠ live arm).
            if not self.is_fixture:
                self._assert_real_launch_allowed()
            preview = self.preview
            authorization = self.task_authorization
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
                    pair = (self.factory(Path(preview.project), authorization=authorization)
                            if authorization is not None else self.factory(Path(preview.project)))
                    providers = [TrackedProvider(p, stop_event) for p in pair]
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
                    plan_options = {'execution_gate':self._wait_for_plan} if authorization is not None else {}
                    runner = self.runner_factory(self.store, *providers, session_store=self.sessions,
                        should_stop=stop_event.is_set, on_phase=phase,
                        on_event=lambda ev: self.events.append(op, ev.kind, ev.summary,
                                                             source=ev.provider, detail=ev.detail), **plan_options)
                    with self.lock:
                        self.runner = runner
                    if stop_event.is_set():
                        return
                    if not self.is_fixture:
                        self._assert_real_launch_allowed()
                    rec = runner.run(preview, approved=True)
                    self._record_completed_version(rec)
                    with self.lock:
                        self.current_task = rec.id
                        self._remember_task()
                        self.message = user_problem(rec.error or rec.reason or rec.state, rec.phase)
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
                    if authorization is not None:
                        authorization.revoke()
                    for provider in providers:
                        provider.wait()
                    with self.lock:
                        self.runner = None
                        if self.task_authorization is authorization:
                            self._clear_permission()
                        self.busy = self.stopping = False
                        if stop_event.is_set():
                            self.message = 'Остановлено. Автоматического повтора нет.'
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
            return result.copy()

    def _error(self, op, exc):
        with self.lock:
            self.message = user_problem(str(exc))
        self.events.append(op, 'error', str(exc), source='host')

    def stop_task(self, operation_id):
        if (self.acp_pair and self.acp_pair.engine
                and operation_id == self.acp_pair.engine.data.get('operation_id')):
            return self.stop_acp_pair_live(operation_id)
        if (self.auto_transfer_live and self.auto_transfer_live.engine
                and operation_id == self.auto_transfer_live.engine.data.get('operation_id')):
            return self.stop_auto_transfer_live(operation_id)
        if self.analysis_operation and operation_id == self.analysis_operation:
            return self.stop_analysis(operation_id)
        with self.lock:
            if operation_id != self.operation:
                raise ValueError('Неизвестная операция')
            self.cancel.set()
            self._clear_permission()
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
            if self.user_projects_only and not self._same_project(project, self.catalog.selected):
                raise ValueError('Сначала выберите этот проект в списке')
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
            self._remember_task()
            self.operation = self.source_draft = None
            self.message = 'Черновик сохранён. Отправок нет.'
            return {'task_id': rec.id}

    def _get_analysis(self):
        if self.analysis is None:
            from cli_dispatcher.analysis_bridge import BridgeAnalysis
            inputs = self.data_dir / 'analysis_inputs'
            inputs.mkdir(parents=True, exist_ok=True)
            self.analysis = BridgeAnalysis(self.data_dir, inputs, sessions=self.sessions,
                port=getattr(self.connection, 'port', 9222), offline_provider=self.analysis_offline_provider,
                probe=self.analysis_probe)
        return self.analysis

    def prepare_analysis(self, input_file, selected_pin):
        from cli_dispatcher.gpt_analysis import load_synthetic_snapshot
        with self.lock:
            self._ensure_idle()
            if self.preview:
                raise ValueError('Сначала отмените подготовленный запуск проектной задачи')
            source = Path(input_file).absolute()
            shot = load_synthetic_snapshot(source, source.parent)
            analysis = self._get_analysis()
            path = analysis.snapshots / (shot['sha256'] + '.json')
            # Import only validated synthetic bytes; never modify the selected source.
            if not path.exists():
                path.write_bytes(shot['raw'].encode('utf-8'))
            preview = analysis.prepare(path, selected_pin)
            operation = preview['operation_id']
            analysis.sources[operation] = str(source)
            self.analysis_preview = operation
            analysis.readiness(selected_pin, refresh=True, preview_id=operation)
            return self.get_analysis_state()

    def get_analysis_state(self, refresh=False):
        with self.lock:
            analysis = self._get_analysis()
            preview = analysis.previews.get(self.analysis_preview)
            pin = preview['pin'] if preview else self.chrome_session_id
            status = analysis.readiness(pin, refresh=refresh, preview_id=self.analysis_preview)
            state = analysis.get_state()
            public_preview = deepcopy(preview) if preview else None
            if public_preview:
                public_preview['source_file'] = analysis.sources.get(public_preview['operation_id'], '')
            return dict(mode='GPT Analysis', transport=analysis.transport, requires_preview_consent=True,
                readiness=status, busy=bool(self.analysis_operation and self.busy),
                project_busy=bool(self.busy and not self.analysis_operation), operation_id=self.analysis_operation,
                preview=public_preview,
                error=self.analysis_error,
                archive=list(reversed(list(state['requests'].values()))),
                default_pin=self.chrome_session_id)

    def request_analysis(self, preview_id, request_id, selected_pin, consent=False):
        from cli_dispatcher.analysis_authorization import AnalysisAuthorization
        from cli_dispatcher.gpt_analysis import load_synthetic_snapshot
        from bridge.host_send_gate import register_analysis_grant
        with self.lock:
            key = 'analysis:' + str(request_id)
            if key in self.requests:
                prior = self.requests[key]
                if prior['operation_id'] != preview_id or prior['pin'] != selected_pin:
                    raise ValueError('ID запроса уже относится к другому анализу')
                return dict(prior)
            self._ensure_idle()
            analysis = self._get_analysis()
            if consent is not True or preview_id != self.analysis_preview or preview_id not in analysis.previews:
                raise ValueError('Нужно подтвердить точный preview анализа')
            preview = analysis.previews[preview_id]
            if selected_pin != preview['pin']:
                raise ValueError('Выбранный GPT pin изменился')
            if self.preview:
                raise ValueError('Подготовлена проектная задача; сначала отмените её')
            if not isinstance(request_id, str) or not request_id:
                raise ValueError('Нужен ID подтверждения анализа')
            source = Path(analysis.sources[preview_id])
            original = load_synthetic_snapshot(source, source.parent)
            imported = load_synthetic_snapshot(Path(preview['path']), analysis.snapshots)
            if original['sha256'] != preview['sha256'] or imported['sha256'] != preview['sha256']:
                raise ValueError('Содержимое снимка изменилось. Подготовьте новый preview.')
            analysis._guard(selected_pin, preview['payload_sha256'])
            if not analysis.readiness(selected_pin, refresh=True, preview_id=preview_id)['can_confirm']:
                raise ValueError('GPT Analysis не готов: проверьте pin, Chrome и журнал')
            auth = AnalysisAuthorization(preview, transport=analysis.transport)
            register_analysis_grant(auth)
            self.analysis_authorization = auth
            self.analysis_error = ''
            self.analysis_operation = preview_id
            self.busy = True
            result = dict(operation_id=preview_id, pin=selected_pin, transport=analysis.transport)
            self.requests[key] = result
            def work():
                try:
                    analysis.run_authorized(preview_id, auth, selected_pin)
                except Exception as exc:
                    self.analysis_error = str(exc)
                finally:
                    auth.revoke()
                    with self.lock:
                        self.analysis_authorization = None
                        self.analysis_operation = None
                        self.busy = self.stopping = False
                        self.analysis_preview = None
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
            return dict(result)

    def stop_analysis(self, operation_id):
        with self.lock:
            analysis = self._get_analysis()
            if self.analysis_authorization:
                if operation_id != self.analysis_operation:
                    raise ValueError('Неверная операция Stop')
                self.analysis_authorization.revoke()
            analysis.stop(operation_id)
            if self.analysis_preview == operation_id:
                self.analysis_preview = None
            return {}

    def get_analysis_result(self, operation_id):
        with self.lock:
            return self._get_analysis().get_result(operation_id)

    def _get_auto_transfer_live(self):
        raise ValueError('Старый маршрут автопередачи удалён.')
        if self.closed or self.is_fixture:
            raise ValueError('Настоящая автопередача доступна только в основном Bridge')
        if self.auto_transfer_live is None:
            from cli_dispatcher.auto_transfer_cdp import CdpAutoTransfer
            from cli_dispatcher.desktop_r2 import LEGACY_SESSIONS, inspect_legacy_chrome_guard
            def check(pin):
                for path in (self.sessions.path, LEGACY_SESSIONS):
                    result = inspect_legacy_chrome_guard(pin, sessions_path=path)
                    if not result['ok'] or result['blocked']:
                        return False
                return True
            self.auto_transfer_live = CdpAutoTransfer(self.data_dir / 'auto_transfer_cdp', legacy_check=check)
        return self.auto_transfer_live

    def _get_auto_chat_catalog(self):
        if self.closed:
            raise ValueError('Bridge закрыт')
        if self.auto_chat_catalog is None:
            from cli_dispatcher.auto_transfer_chats import AutoChatCatalog
            from cli_dispatcher.desktop_r2 import LEGACY_SESSIONS
            self.auto_chat_catalog=AutoChatCatalog(self.data_dir / 'auto_transfer_chats.json',
                sessions_paths=(self.sessions.path,LEGACY_SESSIONS))
        return self.auto_chat_catalog

    def restore_selected_chrome(self, fallback_pin, port=9222, *, cancelled=lambda: False):
        """Project Chrome only. Auto-transfer does not choose this tab."""
        from cli_dispatcher.chrome_connection import connect_chrome_readonly
        return connect_chrome_readonly(fallback_pin, port, cancelled=cancelled)

    def list_auto_transfer_chats(self, refresh=False):
        """Saved labels only. Auto-transfer does not attach to service Chrome."""
        with self.lock:
            return self._get_auto_chat_catalog().view()

    def auto_connect_auto_transfer_chats(self, gpt_key='', cursor_key=''):
        raise ValueError('Чат GPT для автопередачи выбирается расширением в обычном Chrome.')

    def add_auto_transfer_chat(self, url, title=''):
        with self.lock:
            self._ensure_idle()
            catalog=self._get_auto_chat_catalog()
            pin=catalog.remember(url,title)
            view=catalog.view()
            matches=[c for c in view['gpt'] if c['pin']==pin]
            return dict(view,added_key=matches[0]['key'] if len(matches)==1 else '')

    def select_auto_transfer_chats(self, gpt_key, cursor_key):
        # Legacy RPC shares the same pre-navigation pending/uncertain/busy guards.
        return self.auto_connect_auto_transfer_chats(gpt_key,cursor_key)

    def _refuse_unresolved_rebind(self):
        path=self.data_dir/'auto_transfer_cdp'/'state.json'
        if path.is_file():
            try:
                saved=json.loads(path.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):
                saved={}
            if saved.get('state') not in (None, 'idle', 'complete', 'stopped'):
                raise ValueError('Незавершённая передача не переносится в новый чат')
        from bridge.send_journal import SendJournal
        if SendJournal(self._send_journal_path()).find_blocking_operation():
            raise ValueError('Незавершённая операция не переносится в новый чат')

    def _halt_auto_send_for_rebind(self):
        pair=self.acp_pair
        if pair and ((pair.worker and pair.worker.is_alive()) or (pair.auth and not pair.auth.revoked)
                     or (pair.engine and pair.engine.grant)):
            pair.cancel.set()
            if pair.auth:
                pair.auth.revoke()
            operation=pair.engine.data.get('operation_id') if pair.engine else None
            if operation:
                try:
                    pair.stop(operation)
                except Exception:
                    pass
        lane=self.auto_transfer_live
        if lane and ((lane.worker and lane.worker.is_alive()) or (lane.auth and not lane.auth.revoked)
                     or (lane.engine and lane.engine.grant)):
            lane.cancel.set()
            if lane.auth:
                lane.auth.revoke()
            operation=lane.engine.data.get('operation_id') if lane.engine else None
            if operation:
                try:
                    lane.stop(operation)
                except Exception:
                    pass

    def _close_transfer_after_rebind(self):
        if self.acp_pair:
            try:
                self.acp_pair.close()
            finally:
                self.acp_pair=None
        if self.auto_transfer_live:
            try:
                self.auto_transfer_live.close()
            finally:
                self.auto_transfer_live=None

    def discover_auto_transfer(self):
        return self.list_auto_transfer_chats(False)

    def connect_auto_transfer_live(self, gpt_key, cursor_key):
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()=='acp':
                return self.auto_connect_auto_transfer_chats(gpt_key,'')
            if self.preview or self.analysis_preview:
                raise ValueError('Сначала отмените preview другого режима')
            return self._get_auto_transfer_live().connect(gpt_key, cursor_key)

    def _transfer_source(self):
        from cli_dispatcher.transfer_source import read_source
        return read_source(self.data_dir / 'transfer_source.json')

    def _extension_config(self):
        """Native-host ``config.json`` for this environment.

        Default is the Sandbox install directory. A Production instance sets
        ``extension_config_dir`` explicitly, so the two environments never read
        or write each other's pin, inbox or binding.
        """
        if self.extension_config_dir is not None:
            return Path(self.extension_config_dir) / 'config.json'
        return (Path(__file__).resolve().parents[1] / 'work'
                / 'chrome-handoff-install' / 'config.json')

    def _send_journal_path(self):
        from bridge.send_journal import get_journal_path
        return self.data_dir / 'send_journal.sqlite3' if self.production else get_journal_path()

    def _native_epoch(self, config=None):
        from cli_dispatcher.native_channel import read_config, runtime_epoch

        path = self._extension_config()
        return runtime_epoch(path, read_config(path) if config is None else config, required=True)

    def _check_production_task(self, task):
        from cli_dispatcher.native_channel import screen_capture

        if self.closed:
            return 'service_closed'
        if task.manual_permit is not None:
            return ''
        try:
            if self._gpt_channel_registry_isolated() and task.gpt_binding:
                # Isolated: each chat owns its own binding and epoch. Compare the
                # task stamp with that channel, not with the single config binding.
                from cli_dispatcher.gpt_channels import screen_channel_stamp

                verdict = screen_channel_stamp(
                    self._isolated_root(), binding_id=task.gpt_binding,
                    binding_epoch=task.binding_epoch, pin=task.chat_id or None)
            else:
                verdict = screen_capture(dict(binding_id=task.gpt_binding,
                                              binding_epoch=task.binding_epoch), self._native_epoch())
        except (OSError, ValueError, TypeError):
            return 'native_channel_epoch_unverified'
        return '' if verdict['allowed'] else verdict['reason']

    def _extension_poll(self):
        from cli_dispatcher.transfer_source import extension_poll, inbox_view
        if self.production:
            try:
                self._native_epoch()
            except (OSError, ValueError, TypeError):
                return extension_poll({})
        self._recover_extension_pending_if_due()
        return extension_poll(inbox_view(self._extension_config()))

    def _recover_extension_pending_if_due(self):
        if self.is_fixture or self.closed or time.monotonic() < getattr(self, '_next_inbox_recovery', 0):
            return
        self._next_inbox_recovery = time.monotonic() + 2
        try:
            self._recover_extension_pending()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.events.append('', 'inbox_recovery', type(exc).__name__)

    def _gpt_channel_registry_isolated(self):
        try:
            config = json.loads(self._extension_config().read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return False
        return config.get('gpt_channel_registry') == 'isolated'

    def _isolated_return_origin_restorable(self, binding_id, binding_epoch):
        """Restore a saved result by its original channel, even if the document is gone."""
        from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry

        if not binding_id or type(binding_epoch) is not int:
            return False
        root = Path(self._extension_config()).resolve().parent
        try:
            channel = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root).get(binding_id)
        except (ChannelRegistryError, OSError, ValueError, TypeError):
            return False
        return (channel.get('state') != 'disconnected'
                and channel.get('binding_epoch') == binding_epoch)

    def _isolated_binding_current(self, pin, binding_id, binding_epoch):
        from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry

        if not pin or not binding_id or type(binding_epoch) is not int:
            return False
        root = Path(self._extension_config()).resolve().parent
        try:
            channel = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root).get(binding_id)
        except (ChannelRegistryError, OSError, ValueError, TypeError):
            return False
        document = channel.get('document') or {}
        return (channel.get('pin') == pin and channel.get('binding_epoch') == binding_epoch
                and bool(document.get('document_id')))

    def _isolated_task_origin_current(self, task):
        return self._isolated_binding_current(
            self._isolated_pin_for_binding(task.gpt_binding), task.gpt_binding, task.binding_epoch)

    def _isolated_pin_for_binding(self, binding_id):
        from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry

        root = Path(self._extension_config()).resolve().parent
        try:
            return GptChannelRegistry(root / 'gpt-channels.json', generation_root=root).get(binding_id).get('pin')
        except (ChannelRegistryError, OSError, ValueError, TypeError):
            return ''

    def _isolated_event_origin_current(self, store, event_id, root):
        from experiments.chrome_handoff.bridge_gate import _isolated_capture_current

        with store.connect() as db:
            row = db.execute('SELECT pin, envelope FROM events WHERE id=?', (event_id,)).fetchone()
        if not row:
            return False
        try:
            event = json.loads(row['envelope'] or '{}')
        except (TypeError, ValueError):
            return False
        return _isolated_capture_current(root, event, row['pin'])

    def _extension_inbox_store(self):
        from cli_dispatcher.extension_gpt_bind import read_config
        from experiments.chrome_handoff.native_store import NativeStore

        config = read_config(self._extension_config())
        if self.production:
            self._native_epoch(config)
        pin, inbox = config.get('pin'), config.get('inbox')
        if isinstance(pin, str) and isinstance(inbox, str) and Path(inbox).is_file():
            return NativeStore(inbox, pin)
        return None

    def _recover_extension_pending(self):
        from cli_dispatcher.inbox_recovery import recover_pending

        store = self._extension_inbox_store()
        if store is not None:
            hub = self._multi_agent()
            for event_id in recover_pending(store, hub, self.data_dir / 'delivery_seen.json',
                                            queued=hub.inbox_tasks() if self.production else ()):
                self.events.append('', 'inbox_recovery', 'reconciled', event_id=event_id)

    def select_transfer_source(self, source):
        """The only source is the extension. The argument is ignored."""
        from cli_dispatcher.transfer_source import write_source
        with self.lock:
            write_source(self.data_dir / 'transfer_source.json', 'extension')
            return self._extension_poll()

    def _multi_agent(self):
        hub = getattr(self, '_multi_agent_hub', None)
        if hub is not None:
            return hub
        with self.lock:
            hub = getattr(self, '_multi_agent_hub', None)
            return hub if hub is not None else self._create_multi_agent()

    def _create_multi_agent(self):
        from cli_dispatcher.automatic_cursor import open_cursor_chat
        from cli_dispatcher.multi_agent import MultiAgentHub
        from cli_dispatcher.codex_executor import CodexAutomaticExecutor
        from cli_dispatcher.inbox_recovery import admit_queued_capture, legacy_pending_tasks, live_executor_tasks
        from cli_dispatcher.worker_executor import WorkerAutomaticExecutor

        codex = CodexAutomaticExecutor(self.data_dir / 'multi_agent' / 'codex_sessions.json')
        self._codex_auto_executor = codex
        worker = WorkerAutomaticExecutor(self.data_dir / 'multi_agent' / 'worker_journal')
        self._worker_auto_executor = worker

        def list_chats():
            return self._automatic().refresh_list()

        def deliver(task):
            if self.production:
                reason = self._check_production_task(task)
                if reason:
                    return dict(status='refused', detail=reason)
            if task.gpt_binding:
                from cli_dispatcher.extension_gpt_bind import read_config
                config = read_config(self._extension_config())
                if config.get('gpt_channel_registry') == 'isolated':
                    if not self._isolated_task_origin_current(task):
                        return dict(status='refused', detail='gpt_binding_changed')
                elif config.get('binding_id') != task.gpt_binding:
                    return dict(status='refused', detail='gpt_binding_changed')
            executor = getattr(task, 'executor', 'cursor')
            if executor == 'cursor_cli':
                return self._deliver_cursor_cli_task(task)
            if executor == 'codex':
                return self._deliver_codex_task(task)
            if executor in ('worker', 'worker_ai'):
                return self._deliver_worker_task(task)
            return self._deliver_multi_agent_task(task)

        def probe_executor(agent):
            if agent.executor == 'cursor_cli':
                return self._probe_cursor_cli_task(agent)
            if getattr(agent, 'executor', '') in ('worker', 'worker_ai'):
                return worker.probe(agent)
            return codex.probe(agent)

        try:
            legacy_pending = legacy_pending_tasks(self._extension_config())
        except (OSError, sqlite3.Error) as exc:
            legacy_pending = None
            self.events.append('', 'activity_recovery', type(exc).__name__)

        def admission(task):
            if legacy_pending is None:
                if task.gpt_binding:
                    return 'inbox_owner_unverified'
            elif task.task_id in legacy_pending:
                return 'inbox_owner_unverified'
            if not self.production:
                return ''
            reason = self._check_production_task(task)
            if reason or task.inbox_event_id is None:
                return reason
            store = self._extension_inbox_store()
            if store is None:
                return 'inbox_capture_unavailable'
            return admit_queued_capture(store, self._extension_config(),
                                        self.data_dir / 'delivery_seen.json', task)

        hub = MultiAgentHub(
            self.data_dir / 'multi_agent',
            list_chats=list_chats,
            deliver=deliver,
            open_chat=lambda row: open_cursor_chat(row, open_client=self._automatic().open_client),
            probe_executor=probe_executor,
            admission=admission,
        )
        try:
            hub.activity.recover_interrupted(live_task_ids=live_executor_tasks(self._extension_config()))
        except (OSError, sqlite3.Error) as exc:
            self.events.append('', 'activity_recovery', type(exc).__name__)

        def _on_lane_done(reports):
            try:
                if self._notifications is not None:
                    for report in reports:
                        try:
                            self._notifications.task(report)
                        except Exception:
                            pass  # The notification is independent of inbox reconciliation and GPT delivery.
                reports = [report for report in reports if not (report.get('task') or {}).get('manual')]
                if not reports:
                    return
                config_path = self._extension_config()
                if config_path.is_file():
                    import json as _json
                    config = _json.loads(config_path.read_text(encoding='utf-8'))
                    inbox = config.get('inbox')
                    pin = config.get('pin')
                    if isinstance(inbox, str) and isinstance(pin, str) and Path(inbox).is_file():
                        from experiments.chrome_handoff.native_store import NativeStore
                        self._reconcile_multi_agent_pending(NativeStore(inbox, pin), reports)
                self._note_gpt_return_expects(reports)
            except Exception:
                pass
            finally:
                if not self.closed and not self.busy:
                    hub.process_ready(wait=False, manual_only=True)

        hub.on_completion(_on_lane_done)
        self._multi_agent_hub = hub
        return hub

    def _probe_cursor_cli_task(self, task):
        from cli_dispatcher.cursor_cli_sessions import list_cli_sessions
        from cli_dispatcher.providers.cursor_cli import find_agent_cmd

        if getattr(task, 'cursor_acp', False):
            try:
                agent = self._multi_agent().registry.get(task.alias)
            except KeyError:
                return dict(available=False, detail='cursor_cli_binding_changed')
            if not agent.cursor_acp or (agent.chat_id, agent.repo) != (task.chat_id, task.repo):
                return dict(available=False, detail='cursor_cli_binding_changed')
            if not Path(agent.repo).is_dir():
                return dict(available=False, detail='cursor_cli_workspace_unavailable')
            available = bool(find_agent_cmd())
            return dict(available=available, detail='cursor_cli_ready' if available else 'cursor_cli_missing')
        store = self._cursor_cli_store()
        if (not store.cwd or store.session_id != task.chat_id
                or Path(store.cwd).resolve() != Path(task.repo)):
            return dict(available=False, detail='cursor_cli_binding_changed')
        rows = store.catalog(list_cli_sessions(session_id_filter=task.chat_id), session_id=task.chat_id)
        if (len(rows) != 1 or rows[0].get('selectable') is not True or not rows[0].get('cwd')
                or Path(rows[0]['cwd']).resolve() != Path(task.repo) or not Path(task.repo).is_dir()):
            return dict(available=False, detail='cursor_cli_session_unavailable')
        available = bool(find_agent_cmd())
        return dict(available=available, detail='cursor_cli_ready' if available else 'cursor_cli_missing')

    def _deliver_cursor_cli_task(self, task):
        from bridge import host_send_gate
        from cli_dispatcher.automatic_send_auth import automatic_revision, stopped
        from cli_dispatcher.model_prefs import ModelPrefs, cursor_model_catalog
        from cli_dispatcher.providers.cursor_cli import CursorCliProvider

        if self.closed or self.is_fixture:
            return dict(status='refused', detail='live_bridge_required')
        hub = self._multi_agent()
        lane = hub._lanes.get(task.alias)
        revision = automatic_revision()
        if self._gpt_channel_registry_isolated() and task.gpt_binding and task.manual_permit is None:
            permit, kind = self._isolated_task_send(task)
            if permit is None:
                return dict(status='stopped' if kind == 'stopped' else 'disarmed',
                            detail=kind)

        from cli_dispatcher import gpt_channel_auth

        def should_stop():
            return (self.closed or stopped() or automatic_revision() != revision or hub.global_stop.is_set()
                    or lane is None or lane.stop.is_set()
                    or (self._gpt_channel_registry_isolated() and task.gpt_binding
                        and gpt_channel_auth.channel_stopped(self._isolated_root(), task.gpt_binding)))

        probe = self._probe_cursor_cli_task(task)
        if not probe['available']:
            return dict(status='unavailable', detail=probe['detail'])
        workspace = Path(task.repo)
        model = getattr(task, 'model', None)
        if getattr(task, 'cursor_acp', False):
            try:
                agent = hub.registry.get(task.alias)
            except KeyError:
                return dict(status='unavailable', detail='cursor_cli_binding_changed')
            if (not agent.cursor_acp or (agent.chat_id, agent.repo) != (task.chat_id, task.repo)
                    or agent.project_id != task.project_id
                    or (task.acp_session and task.acp_session != agent.acp_session_id)):
                return dict(status='refused', detail='cursor_acp_session_not_known_for_binding')
            # Baseline is measured after the effective session is known, not before.
            target = self._acp_session_target(task, standalone=agent)
            compaction_base = self._compaction_snapshot(target['session_id'],
                                                        new_session=target['new_session'])
            return self._develop_with_cursor_acp(task, workspace, revision, should_stop, standalone=agent,
                                                 compaction_base=compaction_base)
        if getattr(task, 'cursor_mode', 'ask') != 'ask':
            session_id = getattr(task, 'acp_session', None)
            if session_id and not hub.results.knows_acp_session(
                    project_id=task.project_id, chat_id=task.chat_id, session_id=session_id):
                return dict(status='refused', detail='cursor_acp_session_not_known_for_binding')
            preferred = ''
            if not model and task.cursor_mode == 'agent':
                preferred = hub.results.last_acp_model(
                    project_id=task.project_id, chat_id=task.chat_id, session_id=session_id or task.chat_id)
            if task.manual_permit is None and not (model or preferred):
                return dict(status='refused', detail='cursor_cli_model_required')
            target = self._acp_session_target(task)
            compaction_base = self._compaction_snapshot(target['session_id'],
                                                        new_session=target['new_session'])
            return self._develop_with_cursor_acp(task, workspace, revision, should_stop, preferred_model=preferred,
                                                 compaction_base=compaction_base)
        # Ask without an explicit session: the prompt runs in task.chat_id, so the
        # baseline must be taken for that same id instead of an empty one.
        target = self._acp_session_target(task)
        compaction_base = self._compaction_snapshot(target['session_id'],
                                                    new_session=target['new_session'])
        if task.manual_permit is None and not model:
            return dict(status='refused', detail='cursor_cli_model_required')
        if model and model != 'auto':
            try:
                if model not in cursor_model_catalog(self.data_dir / 'cursor_models_cache.txt'):
                    return dict(status='refused', detail='model_unavailable')
            except ValueError:
                return dict(status='unavailable', detail='model_catalog_unavailable')
        model = model or ModelPrefs().effective('Cursor') or 'auto'
        if should_stop():
            return dict(status='stopped', detail='stopped')
        provider = CursorCliProvider(workspace, model=model, timeout=getattr(task, 'budget_s', 0))

        def on_event(ev):
            try:
                hub.activity.record_cli(task.task_id, task.alias, ev)
            except Exception:
                pass

        try:
            with host_send_gate.bound_automatic_cursor_cli(
                    task.body, workspace, task.chat_id, manual_permit=task.manual_permit):
                result = provider.send(task.body, session_id=task.chat_id, force=False,
                                       should_stop=should_stop, on_event=on_event)
        except host_send_gate.HostSendDenied:
            return dict(status='stopped' if should_stop() else 'disarmed',
                        detail='stopped' if should_stop() else 'disarmed')
        selected_model = getattr(result, 'model', None) or ''
        if getattr(result, 'unconfirmed_pid', None):
            return dict(status='uncertain', detail=result.error, text=result.text,
                        model=selected_model, unconfirmed_pid=result.unconfirmed_pid)
        if result.stopped or should_stop():
            return dict(status='stopped', detail='stopped', model=selected_model)
        if result.outcome == 'ok' and result.session_id == task.chat_id and result.text:
            return dict(status='sent', text=result.text, model=selected_model)
        return dict(status='error' if result.outcome == 'error' else 'uncertain',
                    detail=result.error or 'cursor_cli_result_unconfirmed', model=selected_model, text=result.text)

    def _develop_with_cursor_acp(self, task, workspace, revision, should_stop, *, preferred_model='', standalone=None,
                                 compaction_base=None):
        from contextlib import ExitStack, contextmanager
        from bridge import host_send_gate
        from cli_dispatcher.acp_cursor import (
            DEFAULT_ACP_BUDGET_S, AcpActiveClock, AcpBudgetExhausted, AcpCursorClient,
            AcpError, acp_assistant_error, hidden_agent_acp_command, isolated_acp_model, protocol_gap,
        )
        from cli_dispatcher.automatic_send_auth import ManualPermit, cursor_cli_action
        origin = getattr(task, 'gpt_binding', None)
        selected = standalone.acp_session_id if standalone is not None else getattr(task, 'acp_session', None)
        read_only = standalone is not None and task.cursor_mode == 'ask'
        if task.cursor_mode == 'agent' and not selected:
            return dict(status='refused', detail='cursor_acp_session_required')
        if standalone is not None and task.cursor_mode == 'agent' and selected != task.acp_session:
            return dict(status='refused', detail='cursor_acp_session_not_known_for_binding')
        if standalone is not None and task.cursor_mode == 'agent_new' and selected:
            return dict(status='refused', detail='cursor_acp_session_not_known_for_binding')
        if not isinstance(task.manual_permit, ManualPermit):
            if (not origin or task.manual_permit is not None or task.cursor_mode == 'agent_new'
                    or (standalone is None and (task.cursor_mode != 'agent' or not selected))):
                return dict(status='refused', detail='cursor_development_requires_exact_binding')
            from cli_dispatcher.extension_gpt_bind import read_config
            check_stop = should_stop

            def should_stop():
                return check_stop() or read_config(self._extension_config()).get('binding_id') != origin

        done = threading.Event()
        active_clock = AcpActiveClock()
        session_id = selected or task.chat_id
        new_session = task.cursor_mode == 'agent_new' or (read_only and not selected)
        budget_s = getattr(task, 'budget_s', DEFAULT_ACP_BUDGET_S)
        model = getattr(task, 'model', None)
        wanted_model = model or preferred_model
        actual_model = ''
        assignment = None
        outcome = {}
        context_usage = None
        usage_seen = dict(updates=0, numeric=0, used=0, size=0)

        def report(status, **fields):
            outcome.update(status=status, **fields)
            return outcome

        @contextmanager
        def action_guard():
            with self.lock, cursor_cli_action(revision) as allowed:
                yield allowed and not done.is_set() and not should_stop()

        try:
            command = hidden_agent_acp_command()
            def authorize_tool(_tool):
                # Cursor CLI owns approvalMode. Bridge only answers residual ACP
                # permission requests and rejects Ask-mode / STOP.
                if read_only:
                    return False
                if done.is_set() or should_stop():
                    return None
                return True

            def on_activity(update):
                nonlocal context_usage
                if update.get('sessionUpdate') == 'usage_update':
                    # Passive telemetry only: presence of fields, never their text.
                    usage_seen['updates'] += 1
                    if 'used' in update:
                        usage_seen['used'] += 1
                    if 'size' in update:
                        usage_seen['size'] += 1
                    if (values := acp_usage(update)) is not None:
                        usage_seen['numeric'] += 1
                        context_usage = (update['sessionId'], time.time(), values)
                    return
                try:
                    self._multi_agent().activity.record_acp(
                        task.task_id, task.alias, update, provider='CursorACP')
                except Exception:
                    pass

            client = AcpCursorClient(command, workspace, action_guard=action_guard, active_clock=active_clock,
                stop_check=lambda: done.is_set() or should_stop(),
                 permission_handler=authorize_tool, on_activity=on_activity)
        except AcpError as exc:
            return dict(status='unavailable', detail=str(exc))
        prompted = False
        resources = ExitStack()
        try:
            config_dir = None
            if wanted_model:
                seed = 'default[]' if wanted_model == 'auto' else wanted_model
                try:
                    seed = client.resolve_model(wanted_model, self.cursor_acp_model_catalog()['models'])
                except (ValueError, AcpError):  # Confirm against the fresh catalogue at session setup.
                    pass
                config_dir = resources.enter_context(isolated_acp_model(seed))
            with host_send_gate.bound_automatic_cursor_cli(
                    task.body, workspace, session_id, manual_permit=task.manual_permit):
                launch = host_send_gate.cursor_process_launch(task.body, workspace, session_id)
                client.start(launch=launch, timeout=20, config_dir=config_dir)
            if new_session:
                client.new_session()
                session = client.session_setup
            else:
                session = client.load_session(session_id, development=True)
            actual_model, _, catalog = client.model_catalog(session)
            self._record_cursor_acp_model_catalog(actual_model, catalog)
            if read_only:
                client.enter_mode(session, 'ask')
            else:
                client.enter_agent_mode(session)
            if wanted_model:
                assignment = client.assign_model(session, wanted_model)
                actual_model = assignment['confirmed']
            else:
                actual_model = client.select_model(session, wanted_model)
            if should_stop():
                return report('stopped')
            if standalone is not None and new_session:
                with action_guard() as allowed:
                    if not allowed:
                        return report('stopped')
                    self._multi_agent().bind_cursor_acp_session(task.alias, task.chat_id, client.session_id)
            prompted = True
            result = client.prompt(task.body, timeout=budget_s, should_stop=should_stop)
            if should_stop():
                return report('stopped')
            gap = protocol_gap(result, read_only=False)
            if gap:
                try:
                    self._multi_agent().activity.record(
                        task_id=task.task_id, alias=task.alias, kind='error',
                        summary='protocol gap', detail=str(gap), provider='CursorACP')
                except Exception:
                    pass
                return report('uncertain', detail=gap,
                              text=str(result.get('text') or '') or client.partial_text())
            self._record_context_usage(task, 'cursor_acp', client.session_id, context_usage)
            error = acp_assistant_error(result.get('text'))
            if error:
                return report('error', detail=error, text=result['text'])
            return report('sent', text=result['text'])
        except host_send_gate.HostSendDenied:
            return report('stopped' if should_stop() else 'disarmed')
        except AcpBudgetExhausted as exc:
            if should_stop():
                return report('stopped')
            try:
                self._multi_agent().activity.record(
                    task_id=task.task_id, alias=task.alias, kind='error',
                    summary='budget exhausted', detail=str(exc), provider='CursorACP')
            except Exception:
                pass
            return report('budget_exhausted', detail=str(exc), text=client.partial_text())
        except (AcpError, OSError, ValueError) as exc:
            if should_stop():
                return report('stopped')
            try:
                self._multi_agent().activity.record(
                    task_id=task.task_id, alias=task.alias, kind='error',
                    summary='acp error', detail=str(exc), provider='CursorACP')
            except Exception:
                pass
            return report('uncertain' if prompted else 'unavailable', detail=str(exc),
                          text=client.partial_text() if prompted else '')
        finally:
            done.set()
            client.close()
            cleanup_error = None
            try:
                resources.close()
            except OSError as exc:
                cleanup_error = type(exc).__name__
            if outcome:
                if client.session_id:
                    outcome['session_id'] = client.session_id
                if actual_model:
                    outcome['model'] = actual_model
                outcome['compactions'] = self._task_compactions(
                    compaction_base, client.session_id or '', new_session=new_session,
                    interrupted=outcome.get('status') not in ('sent', 'error'))
                outcome['acp_diagnostics'] = dict(
                    budget_s=budget_s, requested_model=model, expected_model=wanted_model or None,
                    selected_model=actual_model or None,
                    assignment_method=(assignment or {}).get('method') or None,
                    assignment_confirmed=(assignment or {}).get('confirmed') or None,
                    # Passive usage telemetry: counts and presence flags only.
                    usage=dict(usage_seen, baseline_session=(compaction_base or {}).get('session_id') or '',
                               baseline_available=bool((compaction_base or {}).get('record')),
                               new_session=bool(new_session),
                               compactions_reason=(outcome.get('compactions') or {}).get('reason') or ''),
                    prompt=dict(client.prompt_trace), process=dict(client.process_exit))
                if cleanup_error:
                    outcome['acp_diagnostics']['profile_cleanup_error'] = cleanup_error
                if client.process_exit and not client.process_exit['exit_confirmed']:
                    outcome['unconfirmed_pid'] = client.process_exit['pid']

    def _record_cursor_acp_model_catalog(self, current, models):
        from cli_dispatcher.atomic_state import write_state
        if models:
            try:
                write_state(self.data_dir / 'cursor_acp_models.json', json.dumps(
                    dict(models=models, current=current, observed_at_ms=int(time.time() * 1000)),
                    ensure_ascii=False))
            except OSError:
                pass

    def cursor_acp_model_catalog(self):
        try:
            data = json.loads((self.data_dir / 'cursor_acp_models.json').read_text(encoding='utf-8'))
            if isinstance(data, dict) and data.get('models'):
                return data
        except (OSError, ValueError):
            pass
        raise ValueError('Каталог ACP появится после первой загрузки или создания сессии ACP в Bridge')

    def _acp_session_target(self, task, standalone=None):
        """Effective ACP session of a task, identical for measurement and execution.

        Ask without an explicit session used to be measured against an empty id
        while the prompt ran in the saved session, so the baseline was missing.
        One resolver now feeds both paths.
        """
        selected = standalone.acp_session_id if standalone is not None else getattr(task, 'acp_session', None)
        read_only = standalone is not None and task.cursor_mode == 'ask'
        new_session = task.cursor_mode == 'agent_new' or (read_only and not selected)
        return dict(session_id=selected or '', new_session=bool(new_session),
                    read_only=read_only)

    def _compaction_snapshot(self, session_id, *, new_session=False):
        """Local compaction record before a task. Never raises, never blocks the task."""
        if new_session or not session_id:
            return dict(session_id='', record=None, reason='baseline_missing', new_session=True)
        try:
            record = self._context_compacted_record(session_id, include_summary=False)
        except Exception:
            record = None
        return dict(session_id=session_id, record=record if isinstance(record, dict) else None,
                    reason='', new_session=False)

    def _task_compactions(self, before, session_id='', *, new_session=False, interrupted=False):
        """Counters for the BRIDGE_RESULT header. A metrics failure is not a task failure."""
        from cli_dispatcher.cursor_acp_store import compaction_metrics

        session_id = session_id or (before or {}).get('session_id') or ''
        try:
            after = self._context_compacted_record(session_id, include_summary=False)
        except Exception:
            after = None
        base_session = (before or {}).get('session_id') or ''
        replaced = bool(base_session and session_id and session_id != base_session)
        try:
            metrics = compaction_metrics((before or {}).get('record'), after,
                                         same_session=bool(session_id) and session_id == base_session,
                                         session_replaced=replaced)
        except Exception:
            return dict(total=None, during_task=None, reason='store_unavailable',
                        total_state='unknown', during_state='unknown')
        if metrics.get('during_task') is not None and not metrics.get('reason') and interrupted:
            # The turn did not complete: a zero delta does not prove that the
            # store was flushed, so the per-task number stays unknown.
            metrics['during_task'] = None
            metrics['during_state'] = 'unknown'
            metrics['reason'] = 'run_interrupted'
        if metrics.get('during_task') is None and not metrics.get('reason'):
            metrics['reason'] = (before or {}).get('reason') or 'baseline_missing'
        return metrics

    def _isolated_task_send(self, task):
        """Claim a channel send ticket. Single-channel tasks keep process gates."""
        from cli_dispatcher.automatic_send_auth import claim, redeem, status, stopped
        if task.manual_permit is not None:
            return task.manual_permit, 'manual'
        if self._gpt_channel_registry_isolated() and task.gpt_binding:
            from cli_dispatcher import gpt_channel_auth
            root = self._isolated_root()
            if gpt_channel_auth.channel_stopped(root, task.gpt_binding) or not gpt_channel_auth.send_ready(
                    root, task.gpt_binding):
                return None, 'stopped'
            ticket = gpt_channel_auth.claim_send(root, task.gpt_binding)
            if ticket is None or not gpt_channel_auth.redeem_send(root, task.gpt_binding, ticket):
                return None, 'disarmed'
            return ticket, 'channel'
        if stopped() or status().get('mode') not in ('once', 'on'):
            return None, 'stopped'
        permit = claim()
        if permit is None or not redeem(permit):
            return None, 'disarmed'
        return permit, 'global'

    def _deliver_codex_task(self, task):
        """Run one targeted task through the official Codex CLI and ChatGPT login."""
        from cli_dispatcher.automatic_send_auth import automatic_revision, stopped
        revision = automatic_revision()
        permit, kind = self._isolated_task_send(task)
        if permit is None:
            return dict(status='stopped' if kind == 'stopped' else 'disarmed', text='')
        hub = self._multi_agent()
        lane = hub._lanes.get(task.alias)
        from cli_dispatcher import gpt_channel_auth
        should_stop = lambda: (
            stopped() or automatic_revision() != revision or hub.global_stop.is_set() or lane is None or lane.stop.is_set()
            or (self._gpt_channel_registry_isolated() and task.gpt_binding
                and gpt_channel_auth.channel_stopped(self._isolated_root(), task.gpt_binding))
            or (self.production and bool(self._check_production_task(task))))
        executor = getattr(self, '_codex_auto_executor', None)
        if executor is None:
            return dict(status='error', text='', detail='codex_executor_missing')
        checkpoints = {}
        context_usage = None
        if task.gpt_binding and task.manual_permit is None:
            from cli_dispatcher.inbox_recovery import record_pending_execution

            store = self._extension_inbox_store()
            if store is None:
                return dict(status='refused', detail='no_inbox')
            def checkpoint(**fields):
                record_pending_execution(store, task.task_id, **fields)

            def save_partial(text):
                hub.results.store(project_id=task.project_id, chat_id=task.chat_id,
                                  task_id=task.task_id, alias=task.alias, status='running',
                                  text=text, request_text=task.body)

            checkpoints.update(checkpoint=checkpoint, save_partial=save_partial)
        def on_event(ev):
            nonlocal context_usage
            if context_usage is None and (values := getattr(ev, 'context_usage', None)):
                context_usage = (None, time.time(), values)
            try:
                hub.activity.record_cli(task.task_id, task.alias, ev)
            except Exception:
                pass

        try:
            result = executor.run(task, should_stop=should_stop, on_event=on_event, **checkpoints)
            if result.get('status') == 'sent':
                self._record_context_usage(task, 'codex', result.get('session_id'), context_usage)
            return result
        finally:
            self.refresh_codex_rate_limits()
            self.refresh_cursor_rate_limits()

    def _deliver_worker_task(self, task):
        """Run one targeted task through local Direct Worker or Ollama Worker AI."""
        from cli_dispatcher.automatic_send_auth import stopped
        permit, kind = self._isolated_task_send(task)
        if permit is None:
            return dict(status='stopped' if kind == 'stopped' else 'disarmed', text='')
        hub = self._multi_agent()
        lane = hub._lanes.get(task.alias)
        should_stop = lambda: (
            stopped() or hub.global_stop.is_set() or lane is None or lane.stop.is_set()
            or (self.production and bool(self._check_production_task(task))))
        executor = getattr(self, '_worker_auto_executor', None)
        if executor is None:
            return dict(status='error', text='', detail='worker_executor_missing')
        return executor.run(task, should_stop=should_stop)

    def _deliver_multi_agent_task(self, task):
        """Send to the routed chat_id only. Does not replace the default AutomaticCursor pin."""
        from cli_dispatcher.automatic_cursor import AutomaticCursor
        from cli_dispatcher.automatic_send_auth import authorize_internal, claim, redeem, status, stopped
        if self._gpt_channel_registry_isolated() and task.gpt_binding and task.manual_permit is None:
            permit, kind = self._isolated_task_send(task)
            if permit is None:
                return 'stopped' if kind == 'stopped' else 'disarmed'
            permit = authorize_internal()
        else:
            if stopped() or (task.manual_permit is None and status().get('mode') not in ('once', 'on')):
                return 'stopped'
            permit = task.manual_permit or claim()
            if permit is None:
                return 'disarmed'
        cursor = self._automatic()
        scratch = AutomaticCursor(
            self.data_dir / 'multi_agent' / '.deliver_scratch.json',
            list_chats=cursor.list_chats,
            open_client=cursor.open_client,
            settle=cursor.settle,
        )
        try:
            rows = scratch.refresh_list()
        except Exception:
            redeem(permit)
            return 'unavailable'
        matches = [row for row in rows if row.get('pin') == task.chat_id and row.get('available') is True and row.get('ws_url')]
        if len(matches) != 1:
            redeem(permit)
            return 'refused'
        if matches[0]['pin'] != task.chat_id:
            redeem(permit)
            return 'refused'
        scratch.pin = task.chat_id
        scratch.target_id = matches[0]['target_id']
        scratch.title = matches[0].get('title') or task.alias
        scratch.available = True
        scratch.reason = 'same_chat'
        scratch.checked = True
        scratch.deliver_auto(task.body, permit=permit, trace_id=task.source_id)
        return scratch.last_result if scratch.last_result else 'uncertain'

    def _reconcile_multi_agent_pending(self, store, reports):
        from cli_dispatcher.process_identity import process_creation

        if not reports:
            return
        owner_pid = os.getpid()
        owner_created = process_creation(owner_pid)
        if owner_created is None:
            return
        by_task = {
            item['task']['task_id']: item
            for item in reports
            if isinstance(item.get('task'), dict) and item['task'].get('task_id')
        }
        if not by_task:
            return
        with store.connect() as db:
            rows = db.execute("SELECT id, result FROM events WHERE state='pending'").fetchall()
            for row in rows:
                try:
                    meta = json.loads(row['result'] or '{}')
                except (TypeError, ValueError):
                    continue
                if (meta.get('owner_pid'), meta.get('owner_created')) != (owner_pid, owner_created):
                    continue
                task_id = meta.get('route_task_id')
                item = by_task.get(task_id)
                if not item:
                    continue
                outcome = item.get('result') if item.get('result') in (
                    'sent', 'refused', 'stopped', 'unavailable', 'error', 'duplicate') else 'uncertain'
                execution = {key: item['task'][key] for key in ('session_id', 'unconfirmed_pid')
                             if item['task'].get(key)}
                db.execute(
                    'UPDATE events SET state=?, result=? WHERE id=?',
                    (outcome, json.dumps(dict(meta, result=outcome,
                         delivery_returned_at_ms=int(time.time() * 1000),
                         reason=str((item.get('task') or {}).get('detail') or item.get('reason') or ''), **execution),
                     ensure_ascii=False), row['id']))

    def _dispatch_extension_inbox(self):
        """Deliver each still-fresh captured command while auto-send is armed."""
        from cli_dispatcher.automatic_send_auth import status
        from cli_dispatcher.extension_gpt_bind import read_config
        self._recover_extension_pending_if_due()
        config_path = self._extension_config()
        isolated_ready = False
        try:
            isolated_ready = read_config(config_path).get(
                'gpt_channel_registry') == 'isolated'
        except (OSError, ValueError, TypeError, AttributeError):
            isolated_ready = False
        if isolated_ready:
            from cli_dispatcher import gpt_channel_auth
            from cli_dispatcher.automatic_send_auth import stopped as send_stopped
            if self.closed or send_stopped():
                return 'stopped' if not self.closed else 'disarmed'
            if not gpt_channel_auth.any_send_ready(Path(config_path).resolve().parent):
                return 'disarmed'
        elif self.closed or status().get('mode') not in ('once', 'on'):
            return 'disarmed'
        if not config_path.is_file():
            return 'no_inbox'
        import json
        config = json.loads(config_path.read_text(encoding='utf-8'))
        try:
            channel = self._native_epoch(config) if self.production else None
        except (OSError, ValueError, TypeError):
            return 'native_channel_epoch_unverified'
        pin, inbox = config.get('pin'), config.get('inbox')
        if not isinstance(pin, str) or not isinstance(inbox, str) or not Path(inbox).is_file():
            return 'no_inbox'
        from bridge.send_journal import SendJournal
        from experiments.chrome_handoff.bridge_gate import dispatch_once
        from experiments.chrome_handoff.native_store import NativeStore
        isolated = config.get('gpt_channel_registry') == 'isolated'
        isolated_root = Path(config_path).resolve().parent if isolated else None
        store = NativeStore(inbox, pin)
        with store.connect() as db:
            if isolated:
                ids = [row['id'] for row in db.execute(
                    "SELECT id FROM events WHERE state='captured' ORDER BY id")]
            else:
                ids = [row['id'] for row in db.execute(
                    "SELECT id FROM events WHERE pin=? AND state='captured' ORDER BY id", (pin,))]
        cursor = self._automatic()
        journal = SendJournal(self._send_journal_path())
        ledger = self.data_dir / 'delivery_seen.json'
        hub = self._multi_agent()
        result = 'idle'
        for event_id in ids:
            if self.closed:
                break
            if not isolated and status().get('mode') not in ('once', 'on'):
                break
            origin_pin, origin_binding, origin_epoch = pin, config.get('binding_id', ''), config.get('binding_epoch')
            if isolated:
                with store.connect() as db:
                    row = db.execute('SELECT pin, envelope FROM events WHERE id=?', (event_id,)).fetchone()
                if not row:
                    continue
                event = json.loads(row['envelope'] or '{}')
                origin_pin = row['pin']
                origin_binding = event.get('binding_id') or ''
                origin_epoch = event.get('binding_epoch')
                from cli_dispatcher import gpt_channel_auth
                if not gpt_channel_auth.send_ready(isolated_root, origin_binding):
                    continue
            def on_cursor_sent(task):
                self._note_gpt_return_expects([dict(result='sent', task=task)])

            result = dispatch_once(
                store, event_id, cursor, journal=journal, ledger=ledger,
                owner_live_go=True, approved_event_id=event_id, multi_agent=hub,
                on_cursor_sent=on_cursor_sent, gpt_binding=origin_binding,
                binding_current=(lambda root=isolated_root, event_id=event_id, store=store:
                                 self._isolated_event_origin_current(store, event_id, root))
                if isolated else (lambda: read_config(config_path) == config),
                channel=None if isolated else channel,
                isolated_root=isolated_root,
                on_agent_control=lambda command, response_id, revision, origin_pin=origin_pin,
                origin_binding=origin_binding, origin_epoch=origin_epoch: self._run_gpt_agent_command(
                    command, response_id, revision, origin_pin, origin_binding,
                    binding_epoch=origin_epoch))
        # Drain ready lanes without HOL-blocking other executors on a slow CLI/CDP turn.
        if isolated:
            from cli_dispatcher import gpt_channel_auth
        drain = (not self.closed and (
            gpt_channel_auth.any_send_ready(isolated_root) if isolated else
            status().get('mode') in ('once', 'on')))
        if drain:
            reports = hub.process_ready(wait=False)
            # Also collect turns that finished since the previous poll.
            reports = list(reports) + hub.drain_completions()
            self._reconcile_multi_agent_pending(store, reports)
            self._note_gpt_return_expects(reports)
            # Async bridge_gate starts return pending; prefer a settled lane report when present.
            for report in reversed(reports):
                outcome = report.get('result')
                if outcome in ('sent', 'refused', 'stopped', 'unavailable', 'error', 'duplicate', 'uncertain'):
                    result = outcome
                    break
        return result

    def _run_gpt_agent_command(self, command, response_id, revision, pin, binding_id, *, binding_epoch=None):
        from cli_dispatcher import gpt_agent_commands
        from cli_dispatcher.automatic_send_auth import automatic_revision, stopped
        from cli_dispatcher.extension_gpt_bind import read_config

        hub = self._multi_agent()

        def guard():
            config = read_config(self._extension_config())
            isolated = config.get('gpt_channel_registry') == 'isolated'
            if isolated:
                from cli_dispatcher import gpt_channel_auth
                if (self.closed or hub.global_stop.is_set()
                        or gpt_channel_auth.channel_stopped(self._isolated_root(), binding_id)
                        or gpt_channel_auth.send_revision(self._isolated_root(), binding_id) != revision):
                    raise PermissionError('stopped')
                if not self._isolated_binding_current(pin, binding_id, binding_epoch):
                    raise PermissionError('gpt_binding_changed')
            elif self.closed or stopped() or hub.global_stop.is_set() or automatic_revision() != revision:
                raise PermissionError('stopped')
            elif not binding_id or (config.get('pin'), config.get('binding_id')) != (pin, binding_id):
                raise PermissionError('gpt_binding_changed')
            elif self.production and self._native_epoch(config)['epoch'] != binding_epoch:
                raise PermissionError('gpt_binding_changed')

        try:
            try:
                # Some handlers (transfer/rollback) already carry their own `ok`.
                outcome = dict(gpt_agent_commands.execute(self, command, guard))
                outcome.setdefault('ok', True)
            except ValueError as exc:
                outcome = dict(ok=False, error=str(exc))
            except PermissionError:
                raise
            except Exception as exc:  # noqa: BLE001 - a control command must never vanish
                # Any other failure is an unexpected control error, not 'uncertain'.
                # The reason keeps only the type and the stage, never payload or secrets.
                outcome = dict(ok=False, error='control_failed:' + type(exc).__name__,
                               stage=str(getattr(command, 'action', '') or 'control'))
            with self.lock:
                guard()
                body = dict(outcome)
                body.setdefault('action', command.action)
                text = gpt_agent_commands.format_result(body)
                task_id = 'bridge-control-' + hashlib.sha256((pin+'\0'+response_id).encode()).hexdigest()[:32]
                task = hub.results.store(project_id='bridge', chat_id='bridge-local', task_id=task_id,
                                         alias='bridge', title='GPT · '+command.action,
                                         status='sent', text=text, detail='', gpt_binding=binding_id,
                                         binding_epoch=binding_epoch)
                self._note_gpt_return_expects([dict(result='sent', task=dict(
                    task, gpt_binding=binding_id, binding_epoch=binding_epoch))])
            return 'sent', 'bridge_agent_control' if outcome.get('ok') else 'bridge_agent_control_refused'
        except PermissionError as exc:
            return 'stopped' if str(exc) == 'stopped' else 'refused', str(exc)

    def _apply_gpt_session_command(self, command, project, guard):
        from cli_dispatcher.codex_catalog import create_session

        repo = project['cwd']
        if command.provider == 'CursorCLI':
            if command.action == 'create':
                return self.create_cursor_cli_session(command.project, _guard=guard, _expected_repo=repo)
            else:
                return self.select_cursor_cli_session(command.session, _guard=guard, _expected_repo=repo)

        hub = self._multi_agent()
        alias = project['target']
        with self.lock, hub._lock:
            guard()
            agent = self._gpt_codex_binding(hub, alias, repo, project['registered'])
        session_id = create_session(repo, project['title']) if command.action == 'create' else command.session
        selected = self._codex_auto_executor.check_session(repo, session_id)
        with self.lock, hub._lock:
            guard()
            if self._gpt_codex_binding(hub, alias, repo, project['registered']) != agent:
                raise ValueError('Привязка исполнителя изменилась')
            self._codex_auto_executor._persist_selection(alias, repo, selected)
            if agent is None:
                hub.register(alias=alias, repo=repo, title=project['title'], executor='codex')
        return selected

    def _gpt_codex_binding(self, hub, alias, repo, registered):
        from cli_dispatcher.codex_catalog import path_key

        self._require_idle_cli_lane(hub, alias)
        try:
            agent = hub.registry.get(alias)
        except KeyError:
            agent = None
        if (registered != (agent is not None) or (agent is not None and
                (agent.executor != 'codex' or path_key(agent.repo) != path_key(repo)))):
            raise ValueError('Привязка Codex изменилась. Обновите каталог')
        if not registered and not any(path_key(path) == path_key(repo) for path in self._cursor_cli_projects().values()):
            raise ValueError('Проект больше не доступен')
        return agent

    def _require_idle_cli_lane(self, hub, alias):
        lane = hub._lanes.get(alias)
        if self.busy or (lane and (lane.busy or lane.queue)):
            raise ValueError('Дождитесь завершения текущей задачи')
        if lane and lane.stop.is_set():
            raise ValueError('Исполнитель остановлен')

    def get_auto_transfer_live_state(self, *, status_timeout=None):
        with self.lock:
            busy = bool(self.busy)
            state = self._extension_poll()
        state['project_busy'] = busy
        state['dispatch'] = 'project_busy' if busy else self._dispatch_extension_inbox()
        hub = getattr(self, '_multi_agent_hub', None)
        if hub is not None and not busy and not self.closed:
            hub.process_ready(wait=False, manual_only=True)
        # After command delivery: one completed-answer check. Does not arm send or touch inbox.
        state.update(self._poll_answer_auto_copy(busy=busy))
        state.update(self._poll_gpt_return(busy=busy))
        # RELEASE.2: keep one response shape across transports. The ACP path does not
        # build a CDP lane, so live send is never armed here — state it explicitly
        # instead of omitting the keys, which callers read unconditionally.
        state.setdefault('acp_live_armed', False)
        state.setdefault('acp_resume_verified', False)
        state.setdefault('acp_live', self._acp_live_view())
        return self._restore_terminal_transfer_state(state)

    def _answer_copy(self):
        watcher = getattr(self, '_answer_auto_copy', None)
        if watcher is None:
            from cli_dispatcher.cursor_answer_copy import CursorAnswerCopy
            watcher = CursorAnswerCopy(self.data_dir / 'answer_auto_copy.json')
            self._answer_auto_copy = watcher
        return watcher

    def _gpt_return(self):
        from cli_dispatcher.gpt_return import GptReturnService

        def on_answered(item):
            try:
                hub = self._multi_agent()
                project_id = item.get('project_id') or ''
                task_id = item.get('task_id') or ''
                existing = hub.results.get(project_id, task_id) or {}
                status = existing.get('status')
                if status not in ('error', 'uncertain', 'stopped', 'unavailable', 'refused',
                                  'budget_exhausted'):
                    status = 'answered'
                hub.results.store(
                    project_id=project_id,
                    chat_id=item.get('chat_id') or existing.get('chat_id') or '',
                    task_id=task_id,
                    alias=item.get('alias') or existing.get('alias') or '',
                    status=status,
                    text=item.get('text') or existing.get('text') or '',
                    detail=('gpt_return_queued' if status == 'answered'
                            else str(existing.get('detail') or status)),
                )
            except Exception:
                pass

        with self.lock:
            service = getattr(self, '_gpt_return_service', None)
            if service is None:
                service = GptReturnService(
                    self.data_dir / 'gpt_return',
                    read_answer=self._read_cursor_answer_for_return,
                    on_answered=on_answered,
                    extension_config=None if getattr(self, 'is_fixture', True) else self._extension_config(),
                    require_binding_epoch=self.production,
                    allow_extension_return=lambda: not self.closed and not self.busy,
                    on_relay_event=lambda event, **info: self.events.append(
                        'gpt-return-relay', 'relay_lifecycle', event, **info),
                    on_delivery=self._notifications.delivery if self._notifications is not None else None,
                )
                self._gpt_return_service = service
            return service

    def _read_cursor_answer_for_return(self, chat_id: str) -> dict:
        from cli_dispatcher.gpt_return import read_cursor_answer_js
        cursor = self._automatic()
        rows = list(cursor.refresh_list() if hasattr(cursor, 'refresh_list') else [])
        row = next((item for item in rows
                    if item.get('pin') == chat_id and item.get('available') is True and item.get('ws_url')), None)
        if row is None:
            return dict(ok=False, reason='panel_not_found')
        open_client = cursor.open_client
        from bridge.cdp.background import background_page
        client = open_client(row)
        try:
            with background_page(client):
                return client.evaluate(read_cursor_answer_js(chat_id), await_promise=False, timeout=4)
        finally:
            closer = getattr(client, 'close', None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass

    def _poll_answer_auto_copy(self, *, busy=False):
        watcher = self._answer_copy()
        if busy:
            return watcher.view()
        # Only observe an already-bound Cursor chat. Never create/open CDP here —
        # that would disturb disarmed polls and the command-delivery path.
        cursor = getattr(self, '_automatic_cursor', None)
        try:
            return watcher.poll(cursor)
        except Exception:
            return watcher.view()

    def _poll_gpt_return(self, *, busy=False):
        service = self._gpt_return()
        if busy or self.closed:
            return service.view()
        try:
            return service.poll()
        except Exception as exc:
            view = service.view()
            view['gpt_return'] = dict(view.get('gpt_return') or {}, last_error=str(exc)[:200])
            return view

    def _note_gpt_return_expects(self, reports, *, gpt_binding=''):
        if not reports or self.closed:
            return
        for report in reports:
            task = report.get('task') if isinstance(report, dict) else None
            if not isinstance(task, dict) or task.get('manual'):
                continue
            status = report.get('result') or task.get('status')
            if status not in ('sent', 'error') and task.get('status') not in ('sent', 'error'):
                continue
            answer = str(report.get('answer') or task.get('text') or '').strip()
            origin_binding = task.get('gpt_binding', gpt_binding or None)
            if origin_binding is None or not task.get('task_id'):
                continue
            self._publish_gpt_return(task, answer, origin_binding)

    def _recover_saved_returns(self):
        for task in self._multi_agent().results.pending_returns():
            self._publish_gpt_return(task, task.get('text') or '', task.get('gpt_binding'))

    def _publish_gpt_return(self, task, answer, origin_binding):
        if self.closed or not task.get('task_id'):
            return
        intent_ns = task.get('return_intent_ns')
        project_id = task.get('project_id') or ''
        task_id = task['task_id']
        identity = dict(project_id=project_id, task_id=task_id,
                        chat_id=task.get('chat_id') or ('codex-' + str(task.get('alias') or 'executor')),
                        alias=task.get('alias') or '', gpt_binding=origin_binding)
        if task.get('binding_epoch') is not None:
            identity['binding_epoch'] = task['binding_epoch']
        isolated = self._gpt_channel_registry_isolated()
        if 'return_intent_ns' in task:
            if (type(intent_ns) is not int or intent_ns <= 0
                    or task.get('status') not in ('sent', 'answered', 'error')):
                return
            if isolated:
                if not self._isolated_return_origin_restorable(origin_binding, task.get('binding_epoch')):
                    self._multi_agent().results.finish_return_intent(project_id, task_id, intent_ns)
                    return
            elif not self.production:
                return
            else:
                from cli_dispatcher.native_channel import screen_return

                try:
                    allowed = screen_return(identity, self._native_epoch())['allowed']
                except (OSError, ValueError, TypeError):
                    return
                if not allowed:
                    self._multi_agent().results.finish_return_intent(project_id, task_id, intent_ns)
                    return
        elif isolated and not self._isolated_return_origin_restorable(
                origin_binding, task.get('binding_epoch')):
            return
        # Outgoing markers come from the answer, never from the task's incoming images.
        attachments = []
        try:
            from cli_dispatcher import return_attachments
            answer, declared = return_attachments.split_outgoing(answer)
            if declared:
                attachments, _refusal = return_attachments.collect_attachments(declared)
        except Exception:
            attachments = []
        service = self._gpt_return()
        if answer or attachments:
            if intent_ns is not None:
                identity['return_intent_ns'] = intent_ns
            # Compaction counters belong to CursorCLI results only. Other executors
            # keep the envelope exactly as before.
            if task.get('executor') == 'cursor_cli':
                identity['compactions'] = task.get('compactions') or dict(
                    total=None, during_task=None, reason='baseline_missing')
            item = service.note_completed_answer(**identity, text=answer, attachments=attachments)
            if item and intent_ns is not None:
                self._multi_agent().results.finish_return_intent(project_id, task_id, intent_ns)
        elif intent_ns is None:
            service.expect(**identity)

    def set_answer_auto_copy(self, enabled):
        """Toggle auto-copy of completed Cursor answers. Does not change auto-send."""
        watcher = self._answer_copy()
        view = watcher.set_enabled(bool(enabled))
        view.update(self.automatic_cursor_view())
        return view

    def _transfer_mode_prefs_path(self):
        return self.data_dir / 'transfer_mode_prefs.json'

    def _restore_transfer_mode_prefs(self):
        """Re-arm process toggles from disk once per process. Gates stay fail-closed."""
        if getattr(self, '_transfer_modes_restored', False):
            return
        self._transfer_modes_restored = True
        if self.busy:
            return
        if self._gpt_channel_registry_isolated():
            from cli_dispatcher import gpt_channel_auth
            try:
                gpt_channel_auth.load_from_registry(self._isolated_root())
            except Exception:
                pass
            return
        from cli_dispatcher import transfer_mode_prefs as mode_prefs
        from cli_dispatcher.automatic_send_auth import arm_on as arm_send
        from cli_dispatcher.gpt_return_auth import arm_on as arm_return

        def safe_send():
            try:
                arm_send()
            except Exception:
                pass

        def safe_return():
            try:
                arm_return()
            except Exception:
                pass

        mode_prefs.apply_on_startup(
            self._transfer_mode_prefs_path(), arm_send=safe_send, arm_return=safe_return)

    def _isolated_root(self):
        return Path(self._extension_config()).resolve().parent

    def _gpt_channel_running(self, binding_id):
        hub = getattr(self, '_multi_agent_hub', None)
        if hub is None or not binding_id:
            return False
        with hub._lock:
            lanes = list(hub._lanes.values())
        for lane in lanes:
            with lane.lock:
                current = lane.current
                if current is not None and getattr(current, 'gpt_binding', None) == binding_id:
                    return True
                if any(getattr(item, 'gpt_binding', None) == binding_id for item in lane.queue):
                    return True
        return False

    def _gpt_channel_row(self, channel):
        binding_id = channel.get('binding_id')
        stopped = bool(channel.get('channel_stopped'))
        running = self._gpt_channel_running(binding_id)
        execution = 'stopped' if stopped else ('running' if running else 'idle')
        send = channel.get('auto_send')
        ret = channel.get('auto_return')
        return dict(
            binding_id=binding_id,
            pin=channel.get('pin'),
            state=channel.get('state'),
            execution=execution,
            auto_send='on' if send in (True, 'on') else 'disarmed',
            auto_return='on' if ret in (True, 'on') else 'disarmed',
            channel_stopped=stopped,
            label=str(channel.get('label') or ''),
        )

    def gpt_channels_view(self):
        """Public isolated channel list for the mini pult. Single-channel stays empty."""
        if not self._gpt_channel_registry_isolated():
            return dict(isolated=False, channels=[], selected_binding_id='')
        from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
        try:
            listed = GptChannelRegistry(
                self._isolated_root() / 'gpt-channels.json',
                generation_root=self._isolated_root()).list_channels()
        except (ChannelRegistryError, OSError, ValueError, TypeError):
            return dict(isolated=True, channels=[], selected_binding_id='')
        channels = [self._gpt_channel_row(row) for row in listed
                    if row.get('state') != 'disconnected']
        ids = [row['binding_id'] for row in channels]
        selected = self._gpt_channel_view_id if self._gpt_channel_view_id in ids else ''
        if not selected and ids:
            connected = next((row['binding_id'] for row in channels
                              if row.get('state') == 'connected'), ids[0])
            selected = connected
            self._gpt_channel_view_id = selected
        return dict(isolated=True, channels=channels, selected_binding_id=selected)

    def select_gpt_channel_view(self, binding_id):
        """Change the displayed isolated channel. Peers and their prefs stay as they are."""
        if not self._gpt_channel_registry_isolated():
            raise ValueError('gpt_channels_require_isolated_registry')
        if not isinstance(binding_id, str) or not binding_id:
            raise ValueError('gpt_channel_view_missing')
        view = self.gpt_channels_view()
        match = next((row for row in view['channels'] if row['binding_id'] == binding_id), None)
        if match is None:
            raise ValueError('gpt_channel_view_missing')
        self._gpt_channel_view_id = binding_id
        return self.gpt_channels_view()

    def rename_gpt_channel(self, binding_id, title):
        """Persist a display name. Binding, pin, history and delivery stay."""
        if not self._gpt_channel_registry_isolated():
            raise ValueError('gpt_channels_require_isolated_registry')
        from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
        try:
            GptChannelRegistry(
                self._isolated_root() / 'gpt-channels.json',
                generation_root=self._isolated_root()).rename(binding_id, title)
        except ChannelRegistryError as exc:
            raise ValueError(str(exc)) from exc
        return self.gpt_channels_view()

    def disconnect_gpt_channel(self, binding_id):
        """Drop one channel from the live list. History and pending returns stay on it."""
        if not self._gpt_channel_registry_isolated():
            raise ValueError('gpt_channels_require_isolated_registry')
        from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
        try:
            GptChannelRegistry(
                self._isolated_root() / 'gpt-channels.json',
                generation_root=self._isolated_root()).disconnect(binding_id)
        except ChannelRegistryError as exc:
            raise ValueError(str(exc)) from exc
        try:
            from cli_dispatcher import gpt_channel_auth
            gpt_channel_auth.stop_channel(self._isolated_root(), binding_id)
            self._multi_agent().stop_binding(binding_id)
        except Exception:
            pass
        if self._gpt_channel_view_id == binding_id:
            self._gpt_channel_view_id = ''
        return self.gpt_channels_view()

    def arm_channel_automatic_send(self, binding_id, mode='on'):
        if not self._gpt_channel_registry_isolated():
            raise ValueError('channel_automation_requires_isolated_registry')
        from cli_dispatcher import gpt_channel_auth
        gpt_channel_auth.arm_send(self._isolated_root(), binding_id, mode=mode)
        try:
            hub = self._multi_agent()
            hub.clear_binding_stop(binding_id)
            hub.clear_global_stop()
        except Exception:
            pass
        return dict(ok=True, binding_id=binding_id, auto_send=mode)

    def disarm_channel_automatic_send(self, binding_id):
        if not self._gpt_channel_registry_isolated():
            raise ValueError('channel_automation_requires_isolated_registry')
        from cli_dispatcher import gpt_channel_auth
        gpt_channel_auth.disarm_send(self._isolated_root(), binding_id)
        return dict(ok=True, binding_id=binding_id, auto_send='disarmed')

    def arm_channel_gpt_return(self, binding_id):
        if not self._gpt_channel_registry_isolated():
            raise ValueError('channel_automation_requires_isolated_registry')
        from cli_dispatcher import gpt_channel_auth
        gpt_channel_auth.arm_return(self._isolated_root(), binding_id)
        try:
            self._multi_agent().clear_binding_stop(binding_id)
        except Exception:
            pass
        self._gpt_return().poll()
        return dict(ok=True, binding_id=binding_id, auto_return='on')

    def disarm_channel_gpt_return(self, binding_id):
        if not self._gpt_channel_registry_isolated():
            raise ValueError('channel_automation_requires_isolated_registry')
        from cli_dispatcher import gpt_channel_auth
        gpt_channel_auth.disarm_return(self._isolated_root(), binding_id)
        return dict(ok=True, binding_id=binding_id, auto_return='disarmed')

    def stop_gpt_channel(self, binding_id):
        if not self._gpt_channel_registry_isolated():
            raise ValueError('channel_automation_requires_isolated_registry')
        from cli_dispatcher import gpt_channel_auth
        gpt_channel_auth.stop_channel(self._isolated_root(), binding_id)
        try:
            self._multi_agent().stop_binding(binding_id)
        except Exception:
            pass
        return dict(ok=True, binding_id=binding_id, stopped=True)

    def resume_gpt_channel(self, binding_id):
        """Explicit channel resume. Does not restore auto permits or run old commands."""
        if not self._gpt_channel_registry_isolated():
            raise ValueError('channel_automation_requires_isolated_registry')
        from cli_dispatcher import gpt_channel_auth
        gpt_channel_auth.resume_channel(self._isolated_root(), binding_id)
        try:
            self._multi_agent().clear_binding_stop(binding_id)
        except Exception:
            pass
        return dict(ok=True, binding_id=binding_id, stopped=False)

    def arm_gpt_return(self):
        """Turn auto-return on until Stop. Preference survives ordinary restarts; gates do not weaken."""
        if self.busy:
            raise ValueError('Разрешение запрещено, пока Bridge занят')
        view = self._gpt_return().arm()
        from cli_dispatcher import transfer_mode_prefs as mode_prefs
        mode_prefs.save(self._transfer_mode_prefs_path(), auto_return=True)
        view.update(self.automatic_cursor_view(refresh=False))
        return view

    def stop_gpt_return(self):
        """User Stop for automatic GPT returns. Also clears pending return queue expects."""
        from cli_dispatcher import transfer_mode_prefs as mode_prefs
        from cli_dispatcher.gpt_return_auth import stop
        stop()
        try:
            view = self._gpt_return().stop()
        finally:
            mode_prefs.save(self._transfer_mode_prefs_path(), auto_return=False)
        view.update(self.automatic_cursor_view(refresh=False))
        return view

    def get_capture_route(self, selector=''):
        from cli_dispatcher.capture_route import capture_route
        return capture_route(self._extension_config(), self.data_dir, selector)

    def copy_auto_transfer_diagnostics(self, ui_build=''):
        state = self._extension_poll()
        ext = state.get('extension') or {}
        recording = bool(ext.get('recording') and ext.get('pin_match'))
        answer = self._answer_copy().view().get('answer_auto_copy') or {}
        gpt_return = self._gpt_return()
        return_state = gpt_return.view()['gpt_return']
        lines_out = [
            'Автопередача: расширение Chrome',
            'Запись: ' + ('да' if recording else 'нет'),
            'Захвачено: ' + str(ext.get('captured') or 0),
            'Ожидает: ' + str(ext.get('pending') or 0),
            'Не подтверждено: ' + str(ext.get('uncertain') or 0),
            'Команды читает обычный Chrome. Служебный Chrome для автопередачи не используется.',
            'Автоотправка включается переключателем и после перезапуска снова выключена.',
            'Автокопирование ответа: ' + ('ВКЛ' if answer.get('enabled', True) else 'ВЫКЛ'),
            'Автовозврат в GPT: ' + ('ВКЛ' if return_state['armed'] else 'ВЫКЛ'),
            'Возвраты GPT: ' + ', '.join(f'{key}={return_state[key]}'
                                        for key in ('pending', 'sending', 'sent', 'uncertain')),
            'Сборка пульта: ' + str(ui_build or ''),
            '',
            'Последние возвраты GPT (время UTC в миллисекундах):',
        ]
        build_check = ext.get('build_check')
        if build_check:
            lines_out.insert(-2, 'Проверка сборки расширения: ' + json.dumps(build_check, ensure_ascii=False))
        now_ms = int(time.time() * 1000)
        for item in reversed(gpt_return.queue.snapshot()['items'][-20:]):
            timings = item.get('extension_timing_ms') or {}
            diagnostics = item.get('extension_diagnostics') or {}
            created_ms = int(item['created_at'] * 1000)
            updated_ms = int(item['updated_at'] * 1000)
            poll = timings.get('first_poll') or timings.get('poll')
            waiting = item['status'] in ('pending', 'held_busy', 'held_draft', 'held_pin', 'held_streaming')
            lines_out.append(json.dumps(dict(
                task_id=item['task_id'], item_id=item['item_id'], status=item['status'], reason=item.get('detail', ''),
                wait_ms=max(0, (poll or (now_ms if waiting else updated_ms)) - created_ms),
                elapsed_ms=max(0, (now_ms if waiting or item['status'] == 'sending' else updated_ms) - created_ms),
                queued_at_ms=created_ms, updated_at_ms=updated_ms, stages_ms=timings,
                extension_build=diagnostics.get('build') or None, document_events=diagnostics.get('events') or {},
                return_probes=diagnostics.get('probes') or [],
            ), ensure_ascii=False))
        try:
            lines_out.append('')
            lines_out.append(self._multi_agent().roster_text())
        except Exception as exc:
            lines_out.append('BRIDGE_AGENTS: error ' + type(exc).__name__)
        return {'text': '\n'.join(lines_out)}

    def copy_multi_agent_roster(self):
        """Clipboard paste for GPT. Does not send to Cursor and does not arm auto-send."""
        from cli_dispatcher.gpt_agent_commands import CONTROL_HELP

        text = self._multi_agent().roster_text()
        text += '\n\nКоманды Bridge (по одной в блоке <<<CURSOR_TASK>>>…<<<END_CURSOR_TASK>>>):\n'
        text += '\n'.join(CONTROL_HELP)
        text += '\nДля задания CLI: target: <alias>, затем необязательная строка model: <id>, затем текст.'
        return {'text': text, 'multi_agents': self._multi_agent().snapshot()}

    def _diagnostic_memory(self):
        raise ValueError('Старый маршрут автопередачи удалён.')
        binding={key: value for key, value in dict(self.auto_transfer_binding or {}).items()
                 if key in ('confirmed_gpt_pin','selected_gpt_pin','opened_gpt_target_id','selected_gpt_key')}
        live=self._acp_live_view()
        safe_live=dict(state=live.get('state') or '', operation_id=live.get('operation_id') or '',
                       matched=bool(live.get('matched')), error=str(live.get('error') or '')[:160])
        order=anchor=None
        error=''
        pair=self.acp_pair
        lane=self.auto_transfer_live
        if self._cursor_transport()=='acp' and pair is not None:
            order=getattr(pair, 'ordering_status', None)
            if hasattr(pair,'observer_ready'):
                if order in ('idle','ready'):order='ready' if pair.observer_ready() else 'not_observed'
                elif order=='unproven':order='ordering_unproven'
                elif order=='watching_required':order='baseline_required'
            anchor=getattr(pair, 'anchor', None)
            error=str(getattr(pair, 'error', '') or '')
        elif lane is not None:
            anchor=getattr(lane, 'anchor', None)
            note=getattr(lane, 'observation_note', None) or {}
            code=note.get('code') if isinstance(note, dict) else ''
            if code=='ordering_unproven':
                order='ordering_unproven'
            elif code=='anchor_offscreen':
                order='idle_offscreen'
            elif getattr(lane, 'observing', False) and anchor and not getattr(lane, 'baseline_required', False):
                order='ready'
            elif getattr(lane, 'baseline_required', False):
                order='baseline_required'
            error=str(getattr(lane, 'error', '') or '')
        engine=getattr(pair,'engine',None)
        history=engine.data.get('history',[]) if engine else None
        from cli_dispatcher.auto_transfer_diagnostics import build_automatic_path
        return dict(binding=binding, ordering_status=order, anchor=anchor, error=error, acp_live=safe_live,
                    consent_rpc=getattr(self,'_last_acp_consent_rpc',None),
                    consent_operation_ids=([h.get('operation_id') for h in history
                        if h.get('event')=='owner_consent'] if history is not None else None),
                    network=pair.network_diagnostics() if pair is not None and hasattr(pair, 'network_diagnostics') else None,
                    automatic_path=build_automatic_path(self._automatic_path_raw(pair)))

    def _automatic_path_raw(self, pair):
        """Read live objects only. Does not verify Cursor, arm a send, or open a socket."""
        raw = {}
        if pair is None or not hasattr(pair, 'generation_listener'):
            raw['listener_active'] = None
            raw['server_ok_at'] = None
            raw['server_error'] = None
        else:
            listener = pair.generation_listener
            if listener is None:
                raw['listener_active'] = False
                raw['server_ok_at'] = None
                raw['server_error'] = None
            else:
                listening = getattr(listener, 'listening', None)
                ok_at = getattr(listener, '_server_ok_at', None)
                error = getattr(listener, '_server_error', None)
                raw['listener_active'] = listening if isinstance(listening, bool) else None
                raw['server_ok_at'] = ok_at if isinstance(ok_at, str) else None
                raw['server_error'] = error if isinstance(error, str) else None
        if pair is None or not hasattr(pair, '_network_feed'):
            raw['listener_ready'] = None
        else:
            feed = pair._network_feed
            if feed is None:
                raw['listener_ready'] = False
            else:
                ready = getattr(feed, 'ready', None)
                err = getattr(feed, 'error', '')
                if isinstance(ready, bool) and isinstance(err, str):
                    raw['listener_ready'] = bool(ready and not err)
                else:
                    raw['listener_ready'] = None
        raw['listener_error'] = self._listener_error(pair)
        if pair is None or not hasattr(pair, '_conversation_floor'):
            raw['floor'] = None
        else:
            floor = pair._conversation_floor
            ids = getattr(floor, 'ids', None) if floor is not None else None
            raw['floor'] = isinstance(ids, set) and len(ids) > 0
        raw['delivery_stage'] = self._seen_text(pair, '_network_dispatch_result')
        raw['delivery_result'] = self._seen_text(pair, '_network_delivery_result')
        raw['refusal_reason'] = self._seen_text(pair, '_network_refusal_reason')
        cursor = getattr(self, '_automatic_cursor', None)
        raw['cursor_present'] = cursor is not None
        if cursor is None:
            raw['cursor_reason'] = raw['cursor_available'] = raw['cursor_pin'] = None
        else:
            raw['cursor_reason'] = getattr(cursor, 'reason', None)
            raw['cursor_available'] = getattr(cursor, 'available', None)
            raw['cursor_pin'] = getattr(cursor, 'pin', None)
        try:
            from cli_dispatcher.automatic_send_auth import status
            raw['send_mode'] = status().get('mode')
        except Exception:
            raw['send_mode'] = None
        return raw

    @staticmethod
    def _listener_error(pair):
        if pair is None or (not hasattr(pair, '_network_feed') and not hasattr(pair, '_network_error_type')):
            return None
        chosen = ''
        known = False
        if hasattr(pair, '_network_feed'):
            feed = pair._network_feed
            if feed is None:
                known = True
            else:
                err = getattr(feed, 'error', None)
                if isinstance(err, str):
                    known = True
                    if err.isidentifier():
                        chosen = err
        if hasattr(pair, '_network_error_type'):
            net = getattr(pair, '_network_error_type')
            if isinstance(net, str):
                known = True
                if not chosen and net.isidentifier():
                    chosen = net
        return chosen if known else None

    @staticmethod
    def _seen_text(pair, name):
        if pair is None or not hasattr(pair, name):
            return None
        value = getattr(pair, name)
        return value if isinstance(value, str) else None

    def _diagnostic_targets(self):
        raise ValueError('Служебный Chrome не используется автопередачей.')
        from bridge.cdp.discover import list_chatgpt_chats
        return list_chatgpt_chats(9222)

    def _diagnostic_agent(self):
        from cli_dispatcher.providers.cursor_cli import find_agent_cmd
        return bool(find_agent_cmd())

    def _transfer_chrome_visibility(self):
        if not hasattr(self,'_transfer_chrome_windows'):
            from bridge.cdp.window_visibility import BridgeChromeVisibility
            self._transfer_chrome_windows=BridgeChromeVisibility()
        return self._transfer_chrome_windows

    def ensure_transfer_chrome_background(self, state):
        raise ValueError('Служебный Chrome не используется автопередачей.')
        if self.is_fixture:return dict(status='fixture',error='')
        windows=self._transfer_chrome_visibility()
        pin,target=state.get('confirmed_gpt_pin'),state.get('opened_gpt_target_id')
        if not pin or not target or state.get('error') or self.busy:
            return dict(windows.status)
        from cli_dispatcher.acp_readiness import probe_gpt
        return windows.ensure_hidden(pin,target,lambda:probe_gpt(pin,target))

    def show_transfer_chrome(self):
        raise ValueError('Служебный Chrome не используется автопередачей.')
        return self._transfer_chrome_visibility().show()

    def hide_transfer_chrome(self):
        raise ValueError('Служебный Chrome не используется автопередачей.')
        windows=self._transfer_chrome_visibility();windows.allow_background()
        state=self._get_acp_source_state()
        return self.ensure_transfer_chrome_background(state)

    def _acp_source_guard(self):
        raise ValueError('Старый маршрут автопередачи удалён.')
        lane=self.auto_transfer_live
        if lane and ((lane.worker and lane.worker.is_alive()) or (lane.auth and not lane.auth.revoked)
                     or (lane.engine and (lane.engine.grant or lane.engine.data.get('state') not in ('idle','complete','stopped')))):
            raise ValueError('Сначала Stop текущей передачи')
        pair=self.acp_pair
        if pair and ((pair.worker and pair.worker.is_alive()) or (pair.auth and not pair.auth.revoked)
                     or (pair.engine and (pair.engine.grant or pair.engine.data.get('state') not in ('idle','complete','stopped')))):
            raise ValueError('Сначала Stop текущей ACP-пары')
        from cli_dispatcher.acp_readiness import source_state
        from bridge.send_journal import get_journal_path
        state=source_state(self.data_dir/'auto_transfer_cdp',get_journal_path(),None,None,
                           legacy_check=lambda _:False,probe=lambda *_:None)
        if state.get('error'):raise ValueError(state['error'])

    def _resolve_acp_project(self, directory=None):
        """Pinned Cursor cwd for ACP pair: selected disposable/hello, else pair workspace."""
        from pathlib import Path as P
        directory = P(directory or (self.data_dir / 'auto_transfer_cdp'))
        cwd = (directory / 'acp_pair_workspace').resolve()
        selected = (self.catalog.selected or '').strip()
        if selected and self.sandbox_root is not None:
            sel = P(selected).resolve()
            projects = (self.sandbox_root / 'projects').resolve()
            try:
                sel.relative_to(projects)
            except ValueError:
                sel = None
            if sel is not None and sel.is_dir():
                binding = self.catalog.binding_for(str(sel))
                if not binding.archived and binding.kind in ('disposable_copy', 'hello'):
                    return str(sel)
        return str(cwd)

    def _default_acp_client_factory(self):
        """ACP cwd = selected disposable/hello under sandbox/projects; else text-only workspace."""
        def factory(directory):
            from pathlib import Path as P
            from cli_dispatcher.acp_cursor import AcpCursorClient, hidden_agent_acp_command
            directory = P(directory)
            cwd = P(self._resolve_acp_project(directory))
            prefer_agent_p = False
            selected = (self.catalog.selected or '').strip()
            if selected and self.sandbox_root is not None:
                sel = P(selected).resolve()
                projects = (self.sandbox_root / 'projects').resolve()
                try:
                    sel.relative_to(projects)
                except ValueError:
                    sel = None
                if sel is not None and sel.is_dir():
                    binding = self.catalog.binding_for(str(sel))
                    if not binding.archived and binding.kind in ('disposable_copy', 'hello'):
                        prefer_agent_p = True
            client = AcpCursorClient(
                hidden_agent_acp_command(),
                cwd,
                session_path=directory / 'acp_pair_session.json',
            )
            client.prefer_agent_p = prefer_agent_p
            return client
        return factory

    def _automatic(self):
        cursor = getattr(self, '_automatic_cursor', None)
        if cursor is None:
            from cli_dispatcher.automatic_cursor import AutomaticCursor
            cursor = AutomaticCursor(self.data_dir / 'automatic_cursor.json')
            self._automatic_cursor = cursor
        cursor.timing_sink = lambda stage, **fields: self.events.append(
            '', 'automatic_timing', stage, **fields)
        return cursor

    def _bind_automatic_cursor(self, cursor):
        pair = getattr(self, 'acp_pair', None)
        if pair is None:
            return
        bind = getattr(cursor, 'bind', None)
        if callable(bind):
            bind(getattr(pair, 'cancel', None))
        choose = getattr(pair, 'select_automatic_cursor', None)
        if callable(choose):
            choose(cursor if cursor.available else None)

    def automatic_cursor_view(self, *, refresh=True):
        """Read the current Cursor identity independently of the GPT observer.

        ``refresh=False`` returns the choice and the auto-send switch already in
        memory. A poll that spent its time in CDP must use that, or it publishes
        the switch and the pin from before the user's click.
        """
        try:
            self._restore_transfer_mode_prefs()
        except Exception:
            pass
        cursor = self._automatic()
        if refresh and cursor.pin and not self.busy and not cursor._busy:
            try:
                cursor.verify()
            except Exception as exc:
                cursor.mark_source_down('cdp_down', detail=type(exc).__name__)
        elif not cursor.checked:
            cursor.checked = True
        self._bind_automatic_cursor(cursor)
        view = cursor.view()
        cursor_diag = getattr(self, '_cursor_diagnostic_cache', None)
        if refresh or cursor_diag is None:
            try:
                from bridge.cdp.launch import diagnose_cursor
                cursor_diag = diagnose_cursor(9226)
            except Exception as exc:
                cursor_diag = dict(state='unknown', action=None, message=type(exc).__name__)
            self._cursor_diagnostic_cache = cursor_diag
        diag_state = cursor_diag.get('state')
        if diag_state == 'wrong_install' and cursor.reason != 'same_chat':
            cursor.mark_source_down('wrong_install')
            view = cursor.view()
        elif diag_state == 'desktop_cdp_unsupported' and cursor.reason in (
                'cdp_down', 'not_checked', 'not_selected'):
            # Do not overwrite a successful desktop-cdp catalog read (e.g. not_in_window).
            cursor.mark_source_down(
                'desktop_cdp_unsupported',
                detail=str(cursor_diag.get('message') or 'desktop_cdp_unsupported'),
            )
            view = cursor.view()
        view['cursor_recovery'] = {
            field: cursor_diag.get(field)
            for field in ('state', 'action', 'message', 'preferred_exe', 'running_exes')
        }
        view.update(self._answer_copy().view())
        try:
            view.update(self._gpt_return().view())
        except Exception as exc:
            view['gpt_return'] = dict(armed=False, mode='disarmed', detail='Автовозврат недоступен',
                                      pending=0, expects=0, sent=0, last_error=type(exc).__name__)
        try:
            hub = self._multi_agent()
            cached = getattr(self, '_multi_agent_status_cache', None)
            if refresh or cached is None:
                cached = hub.snapshot()
                self._multi_agent_status_cache = cached
            activity = hub.activity_snapshot()
            previous = {agent.get('alias'): agent for agent in cached.get('agents', [])}
            agents = []
            for current in activity['agents']:
                agent = dict(previous.get(current.get('alias')) or {}, **current)
                if current.get('busy'):
                    agent['status'] = 'busy'
                elif current.get('stopped'):
                    agent['status'] = 'unavailable'
                elif agent.get('status') == 'busy':
                    agent['status'] = 'available' if agent.get('availability') == 'available' else 'unavailable'
                agents.append(agent)
            view['multi_agents'] = dict(
                agents=agents, global_stop=activity['global_stop'],
                default_alias=activity['default_alias'],
                max_parallel=activity.get('max_parallel', hub.max_parallel))
            for agent in view['multi_agents']['agents']:
                if agent.get('executor') == 'codex':
                    agent['session'] = self._codex_auto_executor.session_view(agent['alias'], agent['repo'])
        except Exception as exc:
            view['multi_agents'] = dict(agents=[], global_stop=False, max_parallel=2,
                                        error=type(exc).__name__)
        try:
            view['gpt_channels'] = self.gpt_channels_view()
        except Exception:
            view['gpt_channels'] = dict(
                isolated=self._gpt_channel_registry_isolated(), channels=[],
                selected_binding_id='')
        return self._attach_cursor_catalog(view)

    def recover_connections(self):
        """One safe recovery action: start preferred Cursor only when none is running.

        Existing Cursor processes are never closed or killed. GPT pin, extension lease,
        journal and saved Cursor chat are read/verified but never rewritten here.
        Desktop CDP unsupported builds do not enter a restart loop.
        """
        from bridge.cdp.launch import diagnose_cursor, start_cursor_with_cdp
        diag = diagnose_cursor(9226)
        started = None
        if diag.get('action') == 'offer_start':
            started = start_cursor_with_cdp(port=9226)
            diag = diagnose_cursor(9226)
        cursor = self._automatic()
        try:
            cursor.verify()
        except Exception as exc:
            cursor.mark_source_down('cdp_down', detail=type(exc).__name__)
        if diag.get('state') == 'wrong_install' and cursor.reason != 'same_chat':
            cursor.mark_source_down('wrong_install')
        elif diag.get('state') == 'desktop_cdp_unsupported' and cursor.reason != 'same_chat':
            cursor.mark_source_down(
                'desktop_cdp_unsupported',
                detail=str(diag.get('message') or 'desktop_cdp_unsupported'),
            )
        view = cursor.view()
        view.update(self._extension_poll())
        view['cursor_recovery'] = {
            field: diag.get(field)
            for field in ('state', 'action', 'message', 'preferred_exe', 'running_exes')
        }
        if started is not None:
            view['cursor_recovery']['start'] = started
            if started.get('error'):
                view['cursor_recovery']['message'] = started['error']
        return self._attach_cursor_catalog(view)

    def list_multi_agents(self):
        return self._multi_agent().snapshot()

    def cursor_cli_preference_models(self):
        from cli_dispatcher.model_prefs import cursor_model_catalog
        from cli_dispatcher.multi_agent import MODEL_ID

        path = self.data_dir / 'cursor_models_cache.txt'
        notes = {}
        try:
            ask = cursor_model_catalog(path)
        except ValueError:
            try:
                ask = path.read_text(encoding='utf-8').splitlines()
            except (OSError, UnicodeError):
                ask = []
            notes['ask'] = ('CLI не обновил каталог. Показан сохранённый список.'
                            if ask else 'CursorCLI не подтвердил список моделей.')
        try:
            models = self.cursor_acp_model_catalog()['models']
        except (ValueError, TypeError, KeyError):
            models = []
        names = {row['id']: row.get('name') or row['id'] for row in models if isinstance(row, dict)
                 and isinstance(row.get('id'), str) and MODEL_ID.fullmatch(row['id'])}
        notes['agent'] = ('Модели последней подтверждённой ACP-сессии.'
                          if names else 'Каталог появится после подключения ACP-сессии.')
        return dict(ask=list(dict.fromkeys(['auto', *(item for item in ask if MODEL_ID.fullmatch(item))])),
                    agent=list(names) if 'default[]' in names else ['auto', *names],
                    names={'auto': 'Auto', **names}, notes=notes)

    def set_cursor_cli_preferences(self, alias, mode, model):
        self._multi_agent().set_cursor_cli_preferences(alias, mode, model)
        return self.automatic_cursor_view(refresh=False)

    def select_default_agent(self, alias=''):
        hub = self._multi_agent()
        if any(lane.busy for lane in hub._lanes.values()):
            raise ValueError('Дождитесь завершения текущей задачи')
        hub.registry.set_default(str(alias or ''))
        return self.automatic_cursor_view(refresh=False)

    def list_codex_sessions(self, alias=''):
        from cli_dispatcher.codex_catalog import list_sessions
        agent = self._multi_agent().registry.get(alias) if alias else None
        if agent is not None and agent.executor != 'codex':
            raise ValueError('Сессии доступны только для Codex')
        known = self._codex_auto_executor.session_view(alias, agent.repo)['known'] if agent else ()
        return dict(sessions=list_sessions(agent.repo if agent else '', known=known))

    def create_codex_session(self, alias):
        from cli_dispatcher.codex_catalog import create_session

        hub = self._multi_agent()
        agent = hub.registry.get(alias)
        if agent.executor != 'codex':
            raise ValueError('Сессии доступны только для Codex')
        with hub._lock:
            lane = hub._lanes.get(alias)
            if lane:
                with lane.lock:
                    if lane.busy or lane.queue:
                        raise ValueError('Дождитесь завершения задачи Codex')
        session_id = create_session(agent.repo, agent.title or alias)
        # The ordinary picker rechecks the project, writer and lane before saving.
        return self.select_codex_session(alias, session_id)

    def select_codex_session(self, alias, session_id=''):
        hub = self._multi_agent()
        agent = hub.registry.get(alias)
        if agent.executor != 'codex':
            raise ValueError('Сессии доступны только для Codex')
        executor = self._codex_auto_executor
        selected = executor.check_session(agent.repo, str(session_id or ''))
        with hub._lock:
            if hub.registry.get(alias) != agent:
                raise ValueError('Привязка исполнителя изменилась. Обновите список.')
            lane = hub._lanes.get(alias)
            if lane:
                with lane.lock:
                    if lane.busy or lane.queue:
                        raise ValueError('Дождитесь завершения задачи Codex')
                    executor._persist_selection(alias, agent.repo, selected)
            else:
                executor._persist_selection(alias, agent.repo, selected)
        return self.automatic_cursor_view(refresh=False)

    def register_multi_agent(self, alias, chat_id, repo, title='', project_id=''):
        agent = self._multi_agent().register(
            alias=alias, chat_id=chat_id, repo=repo, title=title, project_id=project_id)
        view = self.automatic_cursor_view(refresh=False)
        view['registered'] = agent
        return view

    def register_codex_agent(self, alias, repo, title='', project_id=''):
        agent = self._multi_agent().register(
            alias=alias, repo=repo, title=title or alias,
            project_id=project_id or alias, executor='codex')
        view = self.automatic_cursor_view(refresh=False)
        view['registered'] = agent
        return view

    def register_cursor_cli_agent(self, alias, repo, model='auto', mode='agent'):
        workspace = Path(repo)
        if not workspace.is_absolute() or not workspace.is_dir():
            raise ValueError('Укажите существующую рабочую папку CursorCLI')
        agent = self._multi_agent().register(
            alias=alias, repo=str(workspace.resolve()), chat_id=str(uuid.uuid4()),
            executor='cursor_cli', bound_at_ms=time.time_ns() // 1_000_000,
            cursor_acp=True, cursor_model=model, cursor_mode=mode)
        view = self.automatic_cursor_view(refresh=False)
        view['registered'] = agent
        return view

    def create_cursor_cli_acp_session(self, alias, *, _guard=None, replace=False):
        """Create, seed, and bind an ACP session that survives process exit.

        Cursor discards empty ``session/new`` IDs after the ACP process exits.
        Bridge therefore sends a minimal Ask seed prompt before closing.
        """
        from contextlib import ExitStack
        from bridge import host_send_gate
        from cli_dispatcher.acp_cursor import (
            ACP_SESSION_SEED_PROMPT, AcpCursorClient, AcpError, AcpSessionNotRestored,
            hidden_agent_acp_command, isolated_acp_model,
        )
        from cli_dispatcher.automatic_send_auth import authorize_manual

        hub = self._multi_agent()
        with self.lock, hub._lock:
            if _guard is not None:
                _guard()
            agent = hub.registry.get(alias)
            if agent.executor != 'cursor_cli' or not agent.cursor_acp:
                raise ValueError('ACP-сессия доступна только для CursorCLI')
            self._require_idle_cli_lane(hub, alias)
            if agent.acp_session_id and not replace:
                raise ValueError('У исполнителя уже есть ACP-сессия')
            previous_session = agent.acp_session_id
            workspace = Path(agent.repo)
            chat_id = agent.chat_id
            model = agent.cursor_model or 'auto'
        client = None
        setup_failed = False
        resources = ExitStack()
        try:
            try:
                client = AcpCursorClient(hidden_agent_acp_command(), workspace,
                                         permission_handler=lambda _tool: False)
            except AcpError as exc:
                raise ValueError(str(exc)) from exc
            seed = 'default[]' if model == 'auto' else model
            try:
                seed = client.resolve_model(model, self.cursor_acp_model_catalog()['models'])
            except (ValueError, AcpError):
                pass
            config_dir = resources.enter_context(isolated_acp_model(seed))
            permit = authorize_manual()
            with host_send_gate.bound_automatic_cursor_cli('bridge: create_agent', workspace, chat_id,
                                                          manual_permit=permit):
                launch = host_send_gate.cursor_process_launch('bridge: create_agent', workspace, chat_id)
                client.start(launch=launch, timeout=20, config_dir=config_dir)
            client.new_session()
            session = client.session_setup
            session_id = client.session_id
            if not session_id:
                raise ValueError('ACP не подтвердил новую сессию')
            # Ask seed keeps tools off and forces Cursor to persist the session ID.
            client.enter_mode(session, 'ask')
            client.assign_model(session, model)
            seeded = client.prompt(ACP_SESSION_SEED_PROMPT, timeout=90)
            if not (seeded.get('text') or '').strip():
                raise ValueError('ACP не закрепил сессию seed-промптом')
            with self.lock, hub._lock:
                if _guard is not None:
                    _guard()
                current = hub.registry.get(alias)
                self._require_idle_cli_lane(hub, alias)
                if current.chat_id != chat_id or current.repo != agent.repo or current.acp_session_id != previous_session:
                    raise ValueError('Привязка исполнителя изменилась')
                hub.bind_cursor_acp_session(alias, chat_id, session_id, replace_session=previous_session)
            return session_id
        except (AcpError, AcpSessionNotRestored) as exc:
            setup_failed = True
            raise ValueError(str(exc)) from exc
        finally:
            try:
                if client is not None:
                    client.close()
                    if setup_failed and getattr(self, 'events', None) is not None:
                        self.events.append('', 'acp_session', 'setup_failed', alias=alias,
                                           process=getattr(client, 'process_exit', {}))
            except OSError:
                pass
            finally:
                resources.close()

    def _transfer_session_results(self, agent, session_id):
        """Read-only last results of the session being transferred. Texts stay off the M4 summary."""
        from cli_dispatcher.context_lifecycle import read_result_rows

        hub = self._multi_agent()
        root = getattr(getattr(hub, 'results', None), 'root', None)
        if root is None:
            root = self.data_dir / 'multi_agent' / 'results'
        owners = {(getattr(agent, 'project_id', '') or '', getattr(agent, 'alias', '') or '',
                   getattr(agent, 'chat_id', '') or '')}
        project_id = getattr(agent, 'project_id', '') or ''
        rows, _complete = read_result_rows(root, owners, set(), {project_id} if project_id else set(), set())
        if session_id:
            rows = [row for row in rows
                    if not row.get('session_id') or row.get('session_id') == session_id]
        return rows

    def transfer_cursor_cli_acp_session(self, alias, notes='', *, expected_session_id=None):
        """Move the alias to a freshly prepared ACP session. Backend only.

        The active binding is untouched until the new session answers with the
        unique operation token. Any failure leaves the previous session working.
        No queue, result or inbox record is replayed or rewritten. Pass
        ``expected_session_id`` to reject a stale card before anything starts.
        """
        import secrets
        from contextlib import ExitStack
        from bridge import host_send_gate
        from cli_dispatcher.acp_cursor import (
            AcpCursorClient, AcpError, hidden_agent_acp_command, isolated_acp_model,
        )
        from cli_dispatcher.automatic_send_auth import authorize_internal, stopped
        from cli_dispatcher.cursor_cli_sessions import SESSION_RE
        from cli_dispatcher.handoff_recovery import prepare_session_transfer

        def result(status, *, reason='', agent=None, previous='', created='', confirmed=False,
                   operation_id='', model='', mode=''):
            return dict(status=status, reason=reason, alias=alias,
                        project_id=getattr(agent, 'project_id', '') or '',
                        previous_session_id=previous, new_session_id=created,
                        model=model or getattr(agent, 'cursor_model', '') or '',
                        mode=mode or getattr(agent, 'cursor_mode', '') or '',
                        confirmed=confirmed, operation_id=operation_id)

        hub = self._multi_agent()
        if not isinstance(alias, str) or not alias.strip():
            return result('refused', reason='Не указан исполнитель')
        operation_id = secrets.token_hex(8)
        with self.lock, hub._lock:
            if getattr(self, 'closed', False):
                return result('refused', reason='Bridge закрыт')
            try:
                agent = hub.registry.get(alias)
            except (KeyError, ValueError):
                return result('refused', reason='Исполнитель не найден')
            if agent.executor != 'cursor_cli' or not agent.cursor_acp:
                return result('refused', reason='ACP-сессия доступна только для CursorCLI', agent=agent)
            lane = hub._lanes.get(alias)
            if (getattr(self, 'busy', False) or (lane and (lane.busy or lane.queue or lane.current))
                    or (lane and lane.stop.is_set()) or stopped()):
                return result('refused', reason='Дождитесь завершения текущей задачи', agent=agent)
            previous = agent.acp_session_id or ''
            if not previous or not SESSION_RE.fullmatch(previous):
                return result('refused', reason='У исполнителя нет действующей ACP-сессии', agent=agent)
            if expected_session_id and str(expected_session_id) != previous:
                return result('refused', agent=agent, previous=previous, operation_id=operation_id,
                              reason='Выбор устарел: активная сессия уже другая. Обновите контекст')
            if not Path(agent.repo).is_dir():
                return result('refused', reason='Рабочая папка исполнителя недоступна', agent=agent)
            try:
                hub.begin_transfer(alias, operation_id)
            except ValueError:
                return result('busy', reason='Перенос этой сессии уже выполняется',
                              operation_id=operation_id)
            project_id, chat_id = agent.project_id, agent.chat_id
            workspace, model = Path(agent.repo), agent.cursor_model or 'auto'
            mode = agent.cursor_mode
        try:
            # The handoff must describe the folder this agent actually works in.
            # A project id that resolves elsewhere would mix two projects' docs.
            registered, _, _ = self._context_bindings(hub)
            resolved = self._context_resolve_project(project_id, registered)
            if resolved.resolve() != workspace.resolve():
                return result('refused', agent=agent, previous=previous, operation_id=operation_id,
                              reason='Проект исполнителя не совпадает с рабочей папкой: перенос отменён')
            handoff = self.multi_agent_handoff(project_id, notes)
            sources = handoff.get('sources') or []
            unavailable = [item for item in sources if not item.get('available')]
            if handoff.get('incomplete') or any(item.get('ref') == 'D6' for item in unavailable):
                return result('refused', agent=agent, previous=previous, operation_id=operation_id,
                              reason='Контекст переноса неполный: переключение не выполнялось')
            result_rows = self._transfer_session_results(agent, previous)
            session_summary = ''
            try:
                record = self._context_compacted_record(previous, include_summary=True)
                session_summary = record.get('summary') or ''
            except Exception:
                session_summary = ''
            prepared = prepare_session_transfer(
                workspace, inputs=dict(project_rows=[], lane={}, result_rows=result_rows, inbox={}, returns={},
                                       incomplete=handoff.get('incomplete', False), accepted_id=None),
                agent=alias, project_id=project_id, session_id=previous, model=model, mode=mode,
                notes=handoff.get('notes') or '', handoff=handoff, session_summary=session_summary)
            if prepared.get('incomplete') or not prepared.get('transfer'):
                return result('refused', agent=agent, previous=previous, operation_id=operation_id,
                              reason=prepared.get('detail') or 'Контекст переноса неполный')
            confirmation = f'BRIDGE_ACP_TRANSFER_OK {operation_id}'
            prompt_text = (prepared['transfer'].rstrip() + '\n\n'
                           'Ответь ровно одной строкой, без пояснений: ' + confirmation)
            if stopped():
                return result('refused', agent=agent, previous=previous, operation_id=operation_id,
                              reason='Остановлено до создания сессии')
            client = None
            resources = ExitStack()
            setup_failed = False
            try:
                try:
                    client = AcpCursorClient(hidden_agent_acp_command(), workspace,
                                             permission_handler=lambda _tool: False,
                                             stop_check=stopped)
                except AcpError as exc:
                    return result('failed', agent=agent, previous=previous, operation_id=operation_id,
                                  reason=str(exc))
                seed = 'default[]' if model == 'auto' else model
                try:
                    seed = client.resolve_model(model, self.cursor_acp_model_catalog()['models'])
                except (ValueError, AcpError):
                    pass
                config_dir = resources.enter_context(isolated_acp_model(seed))
                # Internal action, already authorized by the owner's transfer command.
                # Must not clear STOP pressed while the context was being prepared.
                permit = authorize_internal()
                with host_send_gate.bound_automatic_cursor_cli(
                        'bridge: transfer_session', workspace, chat_id, manual_permit=permit):
                    launch = host_send_gate.cursor_process_launch(
                        'bridge: transfer_session', workspace, chat_id)
                    client.start(launch=launch, timeout=20, config_dir=config_dir)
                client.new_session()
                session = client.session_setup
                created = client.session_id or ''
                if not created:
                    raise AcpError('ACP не подтвердил новую сессию')
                client.enter_mode(session, 'ask')
                client.assign_model(session, model)
                if stopped():
                    return result('refused', agent=agent, previous=previous, created=created,
                                  operation_id=operation_id, reason='Остановлено до передачи контекста')
                answer = client.prompt(prompt_text, timeout=120, should_stop=stopped)
                text = str((answer or {}).get('text') or '').strip()
                if not self._transfer_confirmed(text, operation_id):
                    return result('failed', agent=agent, previous=previous, created=created,
                                  operation_id=operation_id,
                                  reason='Новая сессия не подтвердила получение контекста')
                with self.lock, hub._lock:
                    try:
                        current = hub.registry.get(alias)
                    except (KeyError, ValueError):
                        return result('failed', agent=agent, previous=previous, created=created,
                                      operation_id=operation_id,
                                      reason='Исполнитель удалён во время переноса')
                    lane = hub._lanes.get(alias)
                    if (stopped() or (lane and (lane.busy or lane.queue or lane.current or lane.stop.is_set()))
                            or current.chat_id != chat_id or Path(current.repo) != workspace
                            or current.acp_session_id != previous):
                        return result('failed', agent=agent, previous=previous, created=created,
                                      operation_id=operation_id,
                                      reason='Исходная привязка изменилась во время переноса')
                    if (current.cursor_model or 'auto') != model or current.cursor_mode != mode:
                        return result('failed', agent=agent, previous=previous, created=created,
                                      operation_id=operation_id,
                                      reason='Настройки исполнителя изменились во время переноса')
                    try:
                        hub.activate_transfer(alias, chat_id, created, replace_session=previous)
                    except (ValueError, OSError) as exc:
                        return result('failed', agent=agent, previous=previous, created=created,
                                      operation_id=operation_id,
                                      reason='Не удалось активировать сессию: ' + str(exc))
                return result('activated', agent=agent, previous=previous, created=created,
                              confirmed=True, operation_id=operation_id)
            except AcpError as exc:
                setup_failed = True
                return result('failed', agent=agent, previous=previous, operation_id=operation_id,
                              reason=str(exc))
            except OSError as exc:
                setup_failed = True
                return result('failed', agent=agent, previous=previous, operation_id=operation_id,
                              reason='Ошибка ACP: ' + type(exc).__name__)
            finally:
                try:
                    if client is not None:
                        client.close()
                        if setup_failed and getattr(self, 'events', None) is not None:
                            self.events.append('', 'acp_session', 'transfer_failed', alias=alias,
                                               process=getattr(client, 'process_exit', {}))
                except OSError:
                    pass
                finally:
                    resources.close()
        finally:
            with self.lock, hub._lock:
                hub.end_transfer(alias)

    @staticmethod
    def _transfer_confirmed(text, operation_id):
        lines = [line.strip() for line in str(text or '').splitlines() if line.strip()]
        if not lines:
            return False
        parts = lines[-1].split()
        return len(parts) == 2 and parts[0] == 'BRIDGE_ACP_TRANSFER_OK' and parts[1] == operation_id

    def rollback_cursor_acp_session(self, alias, *, expected_session_id=None):
        """Return the alias to its previous ACP session. Never replays a task."""
        hub = self._multi_agent()
        with self.lock, hub._lock:
            agent = hub.registry.get(alias) if isinstance(alias, str) and alias else None
            if agent is None or not agent.previous_acp_session_id:
                return dict(status='already', alias=alias, session_id=getattr(agent, 'acp_session_id', ''),
                            reason='Предыдущая сессия не сохранена')
            if expected_session_id and str(expected_session_id) != (agent.acp_session_id or ''):
                return dict(status='refused', alias=alias, session_id=agent.acp_session_id,
                            reason='Выбор устарел: активная сессия уже другая. Обновите контекст')
            lane = hub._lanes.get(alias)
            if (getattr(self, 'busy', False) or hub.transfer_state(alias) != 'idle'
                    or (lane and (lane.busy or lane.queue or lane.current))):
                return dict(status='refused', alias=alias, session_id=agent.acp_session_id,
                            reason='Дождитесь завершения текущей задачи')
            try:
                updated = hub.restore_cursor_acp_session(alias, expected_session_id=agent.acp_session_id)
            except (ValueError, OSError) as exc:
                return dict(status='failed', alias=alias, session_id=agent.acp_session_id, reason=str(exc))
            return dict(status='rolled_back', alias=alias, session_id=updated.acp_session_id, reason='')

    def transfer_from_ui(self, alias, expected_session_id=None, notes=''):
        """UI entry point: transfer, then optionally queue one ChatGPT notice.

        The destination binding is captured before the operation and re-read
        before delivery. A changed binding, a missing binding or a disarmed
        auto-return keeps the local result and sends nothing.
        """
        from cli_dispatcher.extension_gpt_bind import read_config

        def current_binding():
            try:
                config = read_config(self._extension_config())
            except (OSError, ValueError, TypeError):
                return ''
            value = config.get('binding_id')
            return value if isinstance(value, str) and value.strip() else ''

        captured = current_binding()
        outcome = self.transfer_cursor_cli_acp_session(
            alias, notes, expected_session_id=expected_session_id)
        outcome = dict(outcome)
        if outcome.get('status') != 'activated' or not outcome.get('confirmed'):
            outcome['return_delivery'] = 'not_successful'
            return outcome
        if not captured:
            outcome['return_delivery'] = 'no_binding'
            return outcome
        if current_binding() != captured:
            outcome['return_delivery'] = 'binding_changed'
            return outcome
        outcome.update(self.notify_acp_transfer(outcome, gpt_binding=captured))
        return outcome

    def rollback_from_ui(self, alias, expected_session_id=None):
        outcome = self.rollback_cursor_acp_session(alias, expected_session_id=expected_session_id)
        hub = self._multi_agent()
        agent = hub.registry.get(alias) if isinstance(alias, str) and alias else None
        return dict(outcome, alias=alias,
                    project_id=getattr(agent, 'project_id', '') or '',
                    previous_session_id=getattr(agent, 'previous_acp_session_id', '') or '',
                    active_session_id=getattr(agent, 'acp_session_id', '') or '',
                    model=getattr(agent, 'cursor_model', '') or '',
                    mode=getattr(agent, 'cursor_mode', '') or '')

    def previous_cursor_acp_session(self, alias):
        hub = self._multi_agent()
        with hub._lock:
            agent = hub.registry.get(alias)
            return agent.previous_acp_session_id if agent else ''

    def notify_acp_transfer(self, outcome, *, gpt_binding=''):
        """Queue one ChatGPT notice about a successful transfer. Never reverts it.

        Delivery is opt-in: it needs a confirmed outcome, a known binding and an
        armed auto-return. A delivery failure is reported and changes nothing.
        """
        import hashlib
        from cli_dispatcher import gpt_return_auth

        if not isinstance(outcome, dict) or outcome.get('status') != 'activated' or not outcome.get('confirmed'):
            return dict(return_delivery='not_successful', reason='Перенос не подтверждён')
        binding = str(gpt_binding or '').strip()
        if not binding:
            return dict(return_delivery='no_binding', reason='Нет подтверждённой привязки ChatGPT')
        if not gpt_return_auth.status().get('armed'):
            return dict(return_delivery='auto_return_off', reason='Автовозврат выключен')
        operation_id = str(outcome.get('operation_id') or '')
        if not operation_id:
            return dict(return_delivery='no_operation', reason='Нет идентификатора операции')
        alias = str(outcome.get('alias') or '')
        hub = self._multi_agent()
        task_id = 'bridge-transfer-' + hashlib.sha256(operation_id.encode()).hexdigest()[:32]
        with self.lock:
            try:
                existing = hub.results.get('bridge', task_id)
            except Exception:
                existing = None
            if existing:
                return dict(return_delivery='duplicate', reason='Уведомление уже поставлено')
            lines = [
                'BRIDGE_ACP_TRANSFER',
                f'action: transfer_agent',
                f'alias: {alias}',
                f'project_id: {outcome.get("project_id") or ""}',
                f'previous_session_id: {outcome.get("previous_session_id") or ""}',
                f'active_session_id: {outcome.get("new_session_id") or ""}',
                f'model: {outcome.get("model") or ""}',
                f'mode: {outcome.get("mode") or ""}',
                f'operation_id: {operation_id}',
                'status: activated',
            ]
            text = '\n'.join(lines)
            try:
                task = hub.results.store(project_id='bridge', chat_id='bridge-local', task_id=task_id,
                                         alias='bridge', title='Перенос ACP-сессии · ' + alias,
                                         status='sent', text=text, detail='',
                                         gpt_binding=binding)
                self._note_gpt_return_expects([dict(result='sent', task=dict(
                    task, gpt_binding=binding))])
            except Exception as exc:  # noqa: BLE001 - delivery never undoes the switch
                return dict(return_delivery='failed', reason=type(exc).__name__)
            return dict(return_delivery='queued', reason='', task_id=task_id)

    def register_worker_agent(self, alias, repo, title='', project_id='', mode='direct'):
        """Register a local Worker lane. mode=direct|ai. Never touches real Cursor DOM."""
        executor = 'worker_ai' if str(mode or 'direct').lower() in ('ai', 'worker_ai', 'ollama') else 'worker'
        root = Path(repo)
        if not root.is_dir():
            raise ValueError('Папка проекта Worker не найдена')
        agent = self._multi_agent().register(
            alias=alias, repo=str(root.resolve()), title=title or alias,
            project_id=project_id or alias, executor=executor)
        view = self.automatic_cursor_view(refresh=False)
        view['registered'] = agent
        return view

    def unregister_multi_agent(self, alias):
        self._multi_agent().unregister(alias)
        return self.automatic_cursor_view(refresh=False)

    def send_manual_agent_task(self, alias, text, cursor_mode=None):
        from cli_dispatcher.automatic_send_auth import authorize_manual
        from cli_dispatcher.multi_agent import ParsedCommand

        if not isinstance(alias, str) or not alias or not isinstance(text, str) or not text.strip():
            raise ValueError('Выберите исполнителя и введите задание')
        with self.lock:
            if self.closed or self.is_fixture or self.busy:
                raise ValueError('Отправка недоступна, пока Bridge занят или закрыт')
            hub = self._multi_agent()
            try:
                agent = hub.registry.get(alias)
            except KeyError as exc:
                raise ValueError('Исполнитель не найден') from exc
            if cursor_mode is None:
                cursor_mode = agent.cursor_mode if agent.executor == 'cursor_cli' else 'ask'
            if (cursor_mode not in ('ask', 'agent', 'agent_new')
                    or (cursor_mode != 'ask' and agent.executor != 'cursor_cli')):
                raise ValueError('Agent mode доступен для ручной задачи CursorCLI')
            if hub.global_stop.is_set():
                if any(row['busy'] for row in hub.activity_snapshot()['agents']):
                    raise ValueError('Дождитесь остановки текущей задачи')
                hub.clear_global_stop()
            result = hub.route(ParsedCommand(target=alias, body=text.strip()),
                               source_id='manual-' + uuid.uuid4().hex,
                               manual_permit=authorize_manual(), cursor_mode=cursor_mode)
            if not result['ok']:
                if result.get('reason') == 'cursor_acp_session_required':
                    raise ValueError('Для режима Agent нужна ACP-сессия этого проекта. '
                                     'Сначала создайте её вручную или выберите Ask.')
                raise ValueError('Задание не поставлено в очередь')
        hub.process_ready(wait=False, manual_only=True)
        return result

    def stop_multi_agent(self, alias=''):
        from cli_dispatcher.automatic_send_auth import stop
        if not alias:
            from cli_dispatcher.gpt_return_auth import stop as stop_return
            stop_return()
        with self.lock:
            hub = self._multi_agent()
            if alias:
                hub.stop_agent(alias)
            else:
                hub.stop_all()
                stop()
        if not alias:
            try:
                self._gpt_return().stop()
            except Exception:
                pass
            try:
                from cli_dispatcher import transfer_mode_prefs as mode_prefs
                mode_prefs.save(self._transfer_mode_prefs_path(), auto_send=False, auto_return=False)
            except Exception:
                pass
        return self.automatic_cursor_view(refresh=False)

    def cancel_multi_agent_task(self, task_id=''):
        cancelled = self._multi_agent().cancel_task(str(task_id or ''))
        view = self.automatic_cursor_view(refresh=False)
        view['cancelled'] = bool(cancelled)
        view['task_id'] = str(task_id or '')
        return view

    def set_max_parallel(self, value=2):
        hub = self._multi_agent()
        parallel = hub.set_max_parallel(int(value))
        view = self.automatic_cursor_view(refresh=False)
        view['max_parallel'] = parallel
        return view

    def _context_bindings(self, hub):
        from cli_dispatcher.codex_executor import CodexAutomaticExecutor
        from cli_dispatcher.multi_agent import AgentRegistry

        root = self.data_dir / 'multi_agent'
        # A context page may open before the dispatcher starts. These readers
        # load only the existing bindings and do not start recovery or workers.
        registry = hub.registry if hub is not None else AgentRegistry(root / 'agents.json')
        preferred_alias, registered = registry.snapshot_bindings()
        executor = getattr(self, '_codex_auto_executor', None)
        if executor is None:
            executor = CodexAutomaticExecutor(root / 'codex_sessions.json')
        codex_views = {}
        for agent in registered:
            if agent.executor == 'codex':
                try:
                    codex_views[agent.alias] = executor.session_view(agent.alias, agent.repo)
                except (OSError, ValueError, TypeError):
                    continue
        return registered, preferred_alias, codex_views

    def _context_project_key(self, path):
        return hashlib.sha256(self._origin(path).encode()).hexdigest()[:16]

    def _context_registered_projects(self, registered):
        mapping = {}
        for agent in registered:
            repo = Path(agent.repo)
            try:
                resolved = self._guard_project_path(repo)
            except (OSError, ValueError):
                continue
            mapping.setdefault(self._context_project_key(resolved), resolved)
        return mapping

    def _context_resolve_project(self, project_id, registered=None, *, alias=''):
        """Resolve the project of one agent. A wrong folder is never a fallback.

        The registered ``agent.repo`` of a named alias is authoritative: it is
        what the executor actually works in. A bare project id is resolved only
        when the registry maps it to exactly one repository; anything else is
        refused instead of picking the first registered folder.
        """
        if alias and registered:
            matches = [agent for agent in registered if agent.alias == alias]
            if len(matches) == 1:
                repo = Path(matches[0].repo)
                try:
                    return self._guard_project_path(repo)
                except (OSError, ValueError):
                    raise ValueError('Рабочая папка исполнителя недоступна')
            if len(matches) > 1:
                raise ValueError('Неоднозначный исполнитель')
        try:
            return self._project(project_id)
        except ValueError:
            pass
        if registered is None:
            registered, _, _ = self._context_bindings(getattr(self, '_multi_agent_hub', None))
        repos = {}
        for agent in registered:
            if agent.project_id != project_id:
                continue
            try:
                repos[str(self._guard_project_path(Path(agent.repo))).casefold()] = Path(agent.repo)
            except (OSError, ValueError):
                continue
        if len(repos) > 1:
            raise ValueError('Неоднозначный проект: исполнители указывают на разные папки')
        if repos:
            return self._guard_project_path(next(iter(repos.values())))
        matches = [repo for repo in self._context_registered_projects(registered).values()
                   if self._context_project_key(repo) == project_id]
        if len(matches) == 1:
            return matches[0]
        raise ValueError('Неизвестный проект')

    def _context_session_rows(self, registered, codex_views, project_id=None, project=None):
        rows = []
        projects = getattr(self, 'projects', {})
        registered_projects = self._context_registered_projects(registered)
        for agent in registered:
            provider = {'codex': 'codex', 'cursor_cli': 'cursor_acp'}.get(agent.executor)
            if provider is None:
                continue
            same_project = project is not None and self._same_project(agent.repo, project)
            if project is not None and not same_project:
                continue
            source_project = project_id if same_project else next(
                (key for key, path in projects.items() if self._same_project(agent.repo, path)), None)
            if not same_project and source_project is not None:
                try:
                    self._project(source_project)
                except ValueError:
                    source_project = None
            if source_project is None:
                try:
                    resolved = self._guard_project_path(Path(agent.repo))
                except (OSError, ValueError):
                    resolved = None
                if resolved is not None:
                    source_project = next(
                        (key for key, path in registered_projects.items() if self._same_project(resolved, path)),
                        None)
            if provider == 'codex':
                view = codex_views.get(agent.alias, {})
                active, known = view.get('active'), view.get('known', ())
            else:
                active = agent.acp_session_id
                known = (active,) if active else ()
            transfer_state = 'idle'
            if provider == 'cursor_acp':
                hub = getattr(self, '_multi_agent_hub', None)
                if hub is not None and hasattr(hub, 'transfer_state'):
                    transfer_state = hub.transfer_state(agent.alias)
            for session in known:
                rows.append(dict(
                    alias=agent.alias, provider=provider, session_id=session, active=session == active,
                    project_id=source_project, project_name=Path(agent.repo).name,
                    observation=self._context_usage.get(self._context_key(agent, provider, session)),
                    # Protocol compaction events are still unavailable. Cursor
                    # counts come from the local ACP store when it can be read.
                    compactions=self._context_compactions(provider, session),
                    model=getattr(agent, 'cursor_model', '') or '',
                    mode=getattr(agent, 'cursor_mode', '') or '',
                    transfer_state=transfer_state,
                    transfer_available=bool(provider == 'cursor_acp' and session == active
                                            and transfer_state == 'idle'),
                    previous_session_id=getattr(agent, 'previous_acp_session_id', '') or '',
                    rollback_available=bool(provider == 'cursor_acp' and session == active
                                            and getattr(agent, 'previous_acp_session_id', '')
                                            and transfer_state == 'idle'),
                ))
        return rows

    def _context_store_roots(self):
        acp = getattr(self, '_context_acp_root', None) or Path.home() / '.cursor' / 'acp-sessions'
        projects = getattr(self, '_context_projects_root', None) or Path.home() / '.cursor' / 'projects'
        return Path(acp), Path(projects)

    def _context_compacted_record(self, session_id, *, include_summary):
        from cli_dispatcher.cursor_acp_store import read_compacted_context

        acp_root, projects_root = self._context_store_roots()
        return read_compacted_context(
            session_id, acp_root=acp_root, projects_root=projects_root, include_summary=include_summary)

    def _context_compactions(self, provider, session_id):
        from cli_dispatcher.cursor_acp_store import public_compaction

        if provider != 'cursor_acp':
            return None
        try:
            return public_compaction(self._context_compacted_record(session_id, include_summary=False))
        except Exception:
            return None

    def cursor_summary_history(self, project_id, alias, session_id):
        from cli_dispatcher.cursor_acp_store import read_summary_history

        registered, _, _ = self._context_bindings(getattr(self, '_multi_agent_hub', None))
        project = self._context_resolve_project(project_id, registered)
        if not any(agent.alias == alias and agent.executor == 'cursor_cli'
                   and getattr(agent, 'cursor_acp', False) and agent.acp_session_id == session_id
                   and self._same_project(agent.repo, project) for agent in registered):
            raise ValueError('Сессия Cursor не привязана к этому проекту')
        acp_root, projects_root = self._context_store_roots()
        return read_summary_history(session_id, acp_root=acp_root, projects_root=projects_root)

    def _context_account_quotas(self):
        from cli_dispatcher.context_lifecycle import account_quota

        return {provider: account_quota(cache) for provider, cache in (
            ('codex', self.codex_rate_limits), ('cursor', self.cursor_rate_limits))}

    def _context_view_preferences(self):
        try:
            data = json.loads((self.data_dir / 'context_view.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def set_context_view_selection(self, project_id, selection):
        from cli_dispatcher.atomic_state import write_state

        if project_id:
            self._project(project_id)
        if not isinstance(selection, str) or not selection or len(selection) > 1024:
            raise ValueError('Некорректный выбор карточки сессии')
        # This is presentation state only. The UI matches it against confirmed
        # rows on read, so a deleted binding cannot become a selected session.
        with self.lock:
            preferences = self._context_view_preferences()
            preferences[project_id or ''] = selection
            write_state(self.data_dir / 'context_view.json', json.dumps(preferences))
        return {}

    def get_context_sessions(self, project_id=None):
        registered, preferred_alias, codex_views = self._context_bindings(getattr(self, '_multi_agent_hub', None))
        project = self._context_resolve_project(project_id, registered) if project_id else None
        return dict(sessions=self._context_session_rows(registered, codex_views, project_id, project),
                    preferred_alias=preferred_alias, quotas=self._context_account_quotas(),
                    selected_session=self._context_view_preferences().get(project_id or ''))

    def multi_agent_handoff(self, project_id, notes=""):
        from cli_dispatcher.context_lifecycle import (
            read_archive_closures, read_inbox_states, read_result_rows, read_return_states,
        )
        from cli_dispatcher.extension_gpt_bind import read_config
        from cli_dispatcher.handoff_recovery import prepare_project_handoff

        if not isinstance(notes, str) or len(notes) > 4000:
            raise ValueError('Решения и прогресс должны занимать до 4000 символов')
        registered, preferred_alias, codex_views = self._context_bindings(getattr(self, '_multi_agent_hub', None))
        # The project of the id must be the one the registry actually works in:
        # a project id never resolves to another project's folder.
        project = self._context_resolve_project(project_id, registered)
        logical_id = self._logical_id(project_id, project)
        hub = getattr(self, '_multi_agent_hub', None)
        project_rows = []
        for row in self.store.list():
            if not row.archived and self._same_project(row.project, project):
                try:
                    updated = datetime.fromisoformat(row.updated_at).timestamp()
                except (TypeError, ValueError, OverflowError):
                    updated = None
                project_rows.append(dict(id=row.id, state=row.state, updated_at=updated))
        agents = [agent for agent in registered if self._same_project(agent.repo, project)]
        lanes = []
        if hub is not None:
            with hub._lock:
                lanes = list(hub._lanes.values())
        def lane_snapshot():
            states = {}
            for lane in lanes:
                with lane.lock:
                    tasks, current = list(lane.queue), lane.current
                states.update((task.task_id, 'queued') for task in tasks
                              if self._same_project(task.repo, project))
                if current is not None and self._same_project(current.repo, project):
                    states[current.task_id] = 'running'
            return states

        lane_states = lane_snapshot()
        owners = set()
        ambiguous = set()
        sessions = {}
        for agent in agents:
            owner = (agent.project_id, agent.alias, agent.chat_id)
            if agent.chat_id or agent.project_id == logical_id:
                owners.add(owner)
            else:
                # Local aliases can be reused across workspaces. A stored Codex
                # result needs proof from the existing per-workspace session store.
                ambiguous.add(owner)
            view = codex_views.get(agent.alias)
            if agent.executor == 'codex' and view is not None:
                sessions[agent.alias] = view['active']
                owners.update((*owner, session) for session in view['known'])
        known = set(lane_states) | {row['id'] for row in project_rows}
        result_root = hub.results.root if hub is not None else self.data_dir / 'multi_agent' / 'results'
        inbox_path = read_config(self._extension_config()).get('inbox')
        inbox_path = Path(inbox_path) if isinstance(inbox_path, str) and inbox_path else None
        closures, archive_ok = read_archive_closures(inbox_path)
        report = {}
        # "Current work" is the project being transferred, not every executor that
        # happens to share its folder: five executors share one repo in Production.
        results, result_ok = read_result_rows(
            result_root, owners, known, {agent.project_id for agent in agents} | {logical_id}, ambiguous,
            closures=closures, current_project=logical_id,
            current_aliases={agent.alias for agent in agents if agent.project_id == logical_id},
            report=report)
        known.update(row['task_id'] for row in results)
        returns, return_ok = read_return_states(self.data_dir / 'gpt_return' / 'queue.json', owners, known)
        known.update(returns)
        inbox, inbox_ok = read_inbox_states(inbox_path, known, owners)
        changed_lanes = lane_snapshot() != lane_states
        observed_at = datetime.now().astimezone().isoformat()
        reasons = []
        if changed_lanes:
            reasons.append(dict(code='lanes_changed', count=1,
                                detail='Очередь исполнителя изменилась во время чтения'))
        if hub is None:
            reasons.append(dict(code='hub_unavailable', count=1,
                                detail='Диспетчер не запущен: живые очереди не подтверждены'))
        if not result_ok:
            unproven = report.get('unproven_ambiguous') or []
            if unproven:
                reasons.append(dict(code='unproven_ambiguous_results', count=len(unproven),
                                    detail='Исторические результаты без проверяемой архивной связи'))
            unreadable = report.get('unreadable_result_files') or 0
            if unreadable:
                reasons.append(dict(code='unreadable_result_files', count=unreadable,
                                    detail='Файлы результатов не прочитаны'))
            if not unproven and not unreadable:
                reasons.append(dict(code='results_unavailable', count=1,
                                    detail='Источник результатов недоступен'))
        if not return_ok:
            reasons.append(dict(code='returns_unavailable', count=1,
                                detail='Очередь возврата не прочитана'))
        if not inbox_ok:
            reasons.append(dict(code='inbox_unavailable', count=1,
                                detail='Inbox не прочитан: закрытие исторических записей не подтверждено'))
        elif not archive_ok:
            reasons.append(dict(code='archive_unavailable', count=1,
                                detail='Архив inbox не прочитан: закрытие исторических записей не подтверждено'))
        closed = report.get('closed_historical') or []
        warnings = []
        if closed:
            safe = [row for row in closed if not row['risky']]
            risky = [row for row in closed if row['risky']]
            if safe:
                warnings.append(dict(
                    code='closed_historical_unattributed', count=len(safe),
                    detail='Закрытые исторические результаты другого исполнителя без session_id: '
                           'архивная запись inbox подтверждает завершение. В контекст не включены.'))
            if risky:
                warnings.append(dict(
                    code='closed_historical_risk', count=len(risky), risk=True,
                    detail='Закрыты вручную (uncertain/abandoned): завершение команды подтверждено, '
                           'побочные действия не доказаны. Автоматический повтор запрещён.'))
        diagnostics = dict(incomplete_reasons=reasons, warnings=warnings,
                           archive_checked=archive_ok, closed_historical=len(closed))
        inputs = dict(project_rows=project_rows, lane=lane_states, result_rows=results, inbox=inbox,
                      returns=returns, incomplete=bool(reasons),
                      accepted_id=self.catalog.accepted_for(self._origin(project)).get('task_id'),
                      diagnostics=diagnostics)
        observations = []
        for agent in agents:
            provider = {'codex': 'codex', 'cursor_cli': 'cursor_acp'}.get(agent.executor)
            if provider is None:
                continue
            session = sessions.get(agent.alias) if provider == 'codex' else agent.acp_session_id
            sample = self._context_usage.get(self._context_key(agent, provider, session))
            observations.append(dict(alias=agent.alias, provider=provider, observation=sample))
        session_rows = self._context_session_rows(registered, codex_views, project_id, project)
        summary = prepare_project_handoff(
            project, inputs=inputs, observed_at=observed_at, production_pid=self._context_production_pid(),
            cursor_sources=[(row['alias'], row['compactions']) for row in session_rows
                            if row['provider'] == 'cursor_acp'],
            notes=notes, source_health={'tasks': result_ok and inbox_ok, 'returns': return_ok},
        )
        return dict(project_id=project_id, **summary, observations=observations, sessions=session_rows,
                    preferred_alias=preferred_alias, quotas=self._context_account_quotas(),
                    selected_session=self._context_view_preferences().get(project_id))

    def _context_production_pid(self):
        return os.getpid() if self.production and not getattr(self, 'closed', True) else None

    @staticmethod
    def _context_key(agent, provider, session):
        return (agent.project_id, provider, agent.alias, str(agent.repo).casefold(), agent.chat_id, session)

    def _record_context_usage(self, task, provider, session, observation):
        # Observability must not affect a completed task, its return or STOP.
        try:
            if observation and observation[0] not in (None, session):
                return
            at, values = observation[1:] if observation else (time.time(), None)
            self._context_usage.record(self._context_key(task, provider, session), task.task_id, at, values)
        except Exception:
            pass

    def set_codex_budget(self, alias, seconds):
        self._multi_agent().set_codex_budget(alias, seconds)
        return {}

    def set_cursor_acp_budget(self, seconds):
        self._multi_agent().set_cursor_acp_budget(seconds)
        return {}

    def close_uncertain_inbox_event(self, event_id, response_id):
        import os
        from bridge.send_journal.store import _pid_alive
        from cli_dispatcher.codex_catalog import writer_status
        from cli_dispatcher.inbox_recovery import close_uncertain
        from cli_dispatcher.cursor_cli_sessions import SESSION_RE

        hub = self._multi_agent()

        def verify_inactive(result):
            pid = result.get('unconfirmed_pid')
            if pid is not None and (type(pid) is not int or _pid_alive(pid)):
                raise ValueError('Выход процесса исполнителя пока не подтверждён')
            target = result.get('target')
            agent = next((item for item in hub.registry.list() if item['alias'] == target), None)
            reason = str(result.get('reason') or '')
            if not reason.startswith('Codex ') and (agent is None or agent['executor'] != 'codex'):
                return
            session = result.get('session_id')
            if not session:
                # Older entries kept the session ID in the timeout detail.
                match = re.search(r'Session kept \(([0-9a-f-]{36})\)', reason)
                session = match[1] if match else ''
            if session and (not SESSION_RE.fullmatch(session) or writer_status(
                    os.environ.get('CODEX_HOME') or str(Path.home()/'.codex'), session) != 'free'):
                raise ValueError('Сессия Codex занята или её блокировка не подтверждена')

        with self.lock, hub._lock:
            if self.closed or self.busy or any(row['busy'] for row in hub.activity_snapshot()['agents']):
                raise ValueError('Дождитесь завершения текущих задач')
            close_uncertain(self._extension_config(), self.data_dir/'delivery_seen.json',
                            event_id, response_id, verify_inactive=verify_inactive)
        return {}

    def close_pending_inbox_event(self, event_id, response_id, reason):
        from cli_dispatcher.inbox_recovery import close_pending, pending_verify_inactive

        hub = self._multi_agent()
        with self.lock, hub._lock:
            if self.closed or self.busy or any(row['busy'] for row in hub.activity_snapshot()['agents']):
                raise ValueError('Дождитесь завершения текущих задач')
            close_pending(self._extension_config(), self.data_dir/'delivery_seen.json',
                          event_id, response_id, reason=reason, verify_inactive=pending_verify_inactive)
        return {}

    def list_task_activity(self, alias='', task_id='', limit=50):
        """Tasks-page API: per-executor activity stream (no UI side effects)."""
        view = self._multi_agent().activity.list(
            alias=str(alias or ''), task_id=str(task_id or ''), limit=int(limit or 50))
        return view

    def list_multi_agent_history(self, alias='', limit=30):
        from cli_dispatcher.inbox_recovery import recovery_history

        history = self._multi_agent().history(alias or None, limit=limit)
        history['inbox_uncertain'], closed = recovery_history(self._extension_config())
        from cli_dispatcher.extension_gpt_bind import read_config
        binding = read_config(self._extension_config()).get('binding_id')
        returns = {}
        ready = []
        snapshot_items = self._gpt_return().queue.snapshot()['items']
        for row in snapshot_items:
            status = row['status']
            if status in ('pending', 'held_busy', 'held_draft', 'held_streaming') and row.get('gpt_binding') != binding:
                status = 'held_pin'
            detail = 'gpt_binding_changed' if status != row['status'] else row.get('detail', '')
            returns[row['task_id']] = dict(status=status, detail=detail, row=row)
            if row.get('status') in ('pending', 'held_draft', 'held_streaming', 'held_pin', 'held_busy'):
                ready.append(row)
        now = time.time()
        for item in history['items']:
            completed = item.get('status') in ('answered', 'done') or (
                item.get('status') == 'sent' and bool(item.get('text')))
            if item.get('status') == 'error':
                completed = False
            item['execution_status'] = 'completed' if completed else item.get('status', '')
            if item.get('task_id') in closed:
                item['inbox_resolution'] = 'abandoned'
            found = returns.get(item.get('task_id'))
            if found:
                row = found['row']
                item['gpt_return_status'], item['gpt_return_detail'] = found['status'], found['detail']
                created = row.get('created_at')
                if isinstance(created, (int, float)):
                    item['gpt_return_wait_s'] = max(0, int(now - created))
                if row.get('payload_frame_bytes'):
                    item['gpt_return_frame_bytes'] = row['payload_frame_bytes']
                probes = ((row.get('extension_diagnostics') or {}).get('probes') or [])
                if probes:
                    last = probes[-1]
                    item['gpt_return_last_attempt'] = dict(
                        reason=last.get('reason') or '',
                        trigger=last.get('trigger') or '',
                        at_ms=last.get('recorded_at_ms') or last.get('at_ms'))
                elif row.get('updated_at') and row.get('status') not in ('pending',):
                    item['gpt_return_last_attempt'] = dict(
                        reason=row.get('detail') or '', at_ms=int(float(row['updated_at']) * 1000))
                same = [entry for entry in ready if entry.get('gpt_binding') == row.get('gpt_binding')
                        and entry.get('binding_epoch') == row.get('binding_epoch')]
                if row in same:
                    item['gpt_return_queue_position'] = same.index(row) + 1
                    item['gpt_return_queue_size'] = len(same)
                    if same[0] is not row:
                        item['gpt_return_blocked_by'] = same[0].get('task_id')
                item['gpt_return_item_id'] = row.get('item_id')
                item['gpt_return_digest'] = row.get('digest')
            elif completed:
                local = item.get('return_scope') == 'local'
                item['gpt_return_status'] = 'local' if local else 'not_queued'
                item['gpt_return_detail'] = 'manual_task_no_gpt_origin' if local else 'no_return_queue_entry'
        return history

    def confirm_manual_gpt_return(self, task_id, confirm=False):
        """Archive one owner-confirmed manual GPT return without sending it again."""
        if confirm is not True:
            raise ValueError('Нужно подтверждение ручного переноса')
        queue = self._gpt_return().queue
        item = next((row for row in queue.snapshot()['items'] if row.get('task_id') == task_id), None)
        if item is None:
            raise ValueError('Запись возврата не найдена')
        closed = queue.confirm_owner_manual_return(item['item_id'], item['task_id'], item['digest'])
        return dict(ok=True, task_id=task_id, status=closed.get('status'), detail=closed.get('detail'))

    def _cursor_cli_store(self):
        store = getattr(self, '_cursor_cli_session_store', None)
        if store is None:
            from cli_dispatcher.cursor_cli_sessions import CursorCliSessionStore
            store = CursorCliSessionStore(self.data_dir / 'cursor_cli_session.json')
            self._cursor_cli_session_store = store
        return store

    def _attach_cursor_catalog(self, view):
        """Desktop CDP rows stay separate from official CLI/ACP sessions."""
        from cli_dispatcher.cursor_cli_sessions import list_cli_sessions
        store = self._cursor_cli_store()
        cli = store.view(rows=store.catalog(list_cli_sessions()))
        cli['projects'] = [dict(id=key, cwd=str(repo), title=repo.name)
                           for key, repo in self._cursor_cli_projects().items()]
        from cli_dispatcher.model_prefs import ModelPrefs
        cli['model'] = ModelPrefs().effective('Cursor') or 'auto'
        view['cursor_cli_sessions'] = cli
        auto = dict(view.get('automatic_cursor') or {})
        auto.setdefault('source', 'desktop-cdp')
        view['automatic_cursor'] = auto
        return view

    def _cursor_cli_projects(self):
        projects = {key: repo for key, repo in self.projects.items() if repo.is_dir()}
        cwd = self._cursor_cli_store().cwd
        if cwd and Path(cwd).is_dir():
            repo = Path(cwd).resolve()
            key = hashlib.sha256(str(repo).encode()).hexdigest()[:16]
            projects.setdefault(key, repo)
        return projects

    def create_cursor_cli_session(self, project_id, folder='', *, _guard=None, _expected_repo=None):
        from cli_dispatcher.cursor_cli_sessions import create_cli_session, list_cli_sessions
        from cli_dispatcher.multi_agent import CURSOR_CLI_ALIAS

        if folder:
            workspace = Path(folder).resolve() if Path(folder).is_absolute() else None
        else:
            workspace = self._cursor_cli_projects().get(project_id)
        if workspace is None or not workspace.is_dir():
            raise ValueError('Выберите доступный проект CursorCLI')
        if _expected_repo is not None and workspace.resolve() != Path(_expected_repo):
            raise ValueError('Папка проекта CursorCLI изменилась')
        hub = self._multi_agent()
        with self.lock, hub._lock:
            if _guard is not None:
                _guard()
                self._require_idle_cli_lane(hub, CURSOR_CLI_ALIAS)
            else:
                lane = hub._lanes.get(CURSOR_CLI_ALIAS)
                if self.busy or (lane and (lane.busy or lane.queue)):
                    raise ValueError('Дождитесь завершения задачи CursorCLI')
        session_id = create_cli_session(workspace)
        if list_cli_sessions(session_id_filter=session_id):
            raise ValueError('CursorCLI вернул ID уже существующей сессии')
        with self.lock:
            if _guard is not None:
                _guard()
            self._cursor_cli_store().remember_created(session_id, workspace)
        return self.select_cursor_cli_session(session_id, _guard=_guard, _expected_repo=_expected_repo)

    def list_automatic_cursor_chats(self):
        cursor = self._automatic()
        try:
            cursor.refresh_list()
            cursor.checked = True
            if cursor.pin:
                cursor._apply(cursor.rows)
            else:
                cursor.available = False
                cursor.reason = 'not_selected'
                cursor.unavailable_reason = None
        except Exception as exc:
            cursor.mark_source_down('cdp_down', detail=type(exc).__name__)
            _agent_log('B', 'desktop_service.py:list', 'failed', {'error': type(exc).__name__})
        self._bind_automatic_cursor(cursor)
        view = self._attach_cursor_catalog(cursor.view())
        _agent_log('B', 'desktop_service.py:list', 'roster', {
            'rows': len(cursor.rows),
            'selectable': sum(1 for row in cursor.rows if row.get('selectable')),
            'available': sum(1 for row in cursor.rows if row.get('available')),
            'reason': cursor.reason,
            'cli_sessions': len((view.get('cursor_cli_sessions') or {}).get('sessions') or []),
        })
        return view

    def select_cursor_cli_session(self, session_id='', *, _guard=None, _expected_repo=None):
        """Bind the existing CLI picker to the CursorCLI lane."""
        from cli_dispatcher.cursor_cli_sessions import list_cli_sessions
        from cli_dispatcher.multi_agent import CURSOR_CLI_ALIAS

        session_id = str(session_id or '')
        rows = list_cli_sessions(session_id_filter=session_id) if session_id else []
        hub = self._multi_agent()
        with self.lock, hub._lock:
            if _guard is not None:
                _guard()
                self._require_idle_cli_lane(hub, CURSOR_CLI_ALIAS)
            existing = next((agent for agent in hub.activity_snapshot()['agents']
                             if agent['alias'] == CURSOR_CLI_ALIAS), None)
            if self.busy or (existing and (existing['busy'] or existing['queue_length'])):
                raise ValueError('Смена CLI-сессии запрещена, пока Bridge занят')
            if existing and existing['executor'] != 'cursor_cli':
                raise ValueError('Alias CursorCLI уже занят')
            store = self._cursor_cli_store()
            if not session_id:
                if existing:
                    hub.unregister(CURSOR_CLI_ALIAS)
                store.clear()
            else:
                rows = store.catalog(rows, session_id=session_id)
                if (len(rows) != 1 or rows[0]['selectable'] is not True or not rows[0]['cwd']
                        or not Path(rows[0]['cwd']).is_dir()):
                    raise ValueError('CLI-сессия или её папка недоступна')
                repo = str(Path(rows[0]['cwd']).resolve())
                if _expected_repo is not None and Path(repo) != Path(_expected_repo):
                    raise ValueError('Папка CLI-сессии не совпадает с проектом CursorCLI')
                store.select(session_id, rows=rows)
                if not existing or (existing['chat_id'], existing['repo']) != (session_id, repo):
                    hub.register(alias=CURSOR_CLI_ALIAS, chat_id=session_id, repo=repo,
                                 title=store.title, executor='cursor_cli',
                                 bound_at_ms=time.time_ns() // 1_000_000)
        if _guard is not None:
            return session_id
        return self.automatic_cursor_view(refresh=False)

    def select_automatic_cursor_chat(self, key):
        """Save one existing Cursor chat. Does not change the GPT pin, baseline or journal."""
        if self.busy:
            _agent_log('E', 'desktop_service.py:select', 'busy', {})
            raise ValueError('Смена чата запрещена, пока Bridge занят')
        cursor = self._automatic()
        previous = cursor.pin
        _agent_log('E', 'desktop_service.py:select', 'enter', {'keyLen': len(key or ''), 'previousLen': len(previous or '')})
        try:
            cursor.select('' if key is None else key)
        except Exception as exc:
            _agent_log('E', 'desktop_service.py:select', 'raise', {'error': str(exc)[:160]})
            raise
        if cursor.pin != previous:
            self._answer_copy().rebind()
        self._bind_automatic_cursor(cursor)
        view = self._attach_cursor_catalog(cursor.view())
        view.update(self._answer_copy().view())
        _agent_log('E', 'desktop_service.py:select', 'saved', {
            'changed': cursor.pin != previous,
            'available': cursor.available is True,
            'reason': cursor.reason,
        })
        return view

    def arm_automatic_send_once(self):
        """Explicit one automatic attempt. Does not arm Live Send or write pin, baseline, or journal."""
        if self.busy:
            raise ValueError('Разрешение запрещено, пока Bridge занят')
        from cli_dispatcher.automatic_send_auth import arm_once
        arm_once()
        return self.automatic_cursor_view()

    def arm_automatic_send(self):
        """Turn auto-send on. Preference survives ordinary restarts; pin/draft/STOP gates stay."""
        if self.busy:
            raise ValueError('Разрешение запрещено, пока Bridge занят')
        from cli_dispatcher.automatic_send_auth import arm_on
        arm_on()
        from cli_dispatcher import transfer_mode_prefs as mode_prefs
        mode_prefs.save(self._transfer_mode_prefs_path(), auto_send=True)
        try:
            self._multi_agent().clear_global_stop()
        except Exception:
            pass
        return self.automatic_cursor_view()

    def stop_automatic_send(self):
        """User Stop for automatic sends. Does not rewrite the GPT baseline or the journal."""
        from cli_dispatcher.automatic_send_auth import stop
        from cli_dispatcher.gpt_return_auth import stop as stop_return
        stop_return()
        with self.lock:
            stop()
            try:
                self._multi_agent().stop_all()
            except Exception:
                pass
        if self._gpt_channel_registry_isolated():
            from cli_dispatcher import gpt_channel_auth
            gpt_channel_auth.note_global_stop()
        from cli_dispatcher import transfer_mode_prefs as mode_prefs
        mode_prefs.save(self._transfer_mode_prefs_path(), auto_send=False, auto_return=False)
        try:
            self._gpt_return().stop()
        except Exception:
            pass
        return self.automatic_cursor_view()

    def _attach_automatic_cursor(self, pair):
        try:
            cursor = self._automatic()
            if cursor.pin and cursor.reason != 'same_chat':
                cursor.verify()
            cursor.bind(getattr(pair, 'cancel', None))
            choose = getattr(pair, 'select_automatic_cursor', None)
            if callable(choose):
                choose(cursor if cursor.available else None)
        except Exception:
            choose = getattr(pair, 'select_automatic_cursor', None)
            if callable(choose):
                choose(None)

    def _get_acp_pair(self):
        raise ValueError('Старый маршрут автопередачи удалён.')
        if self.closed or self.is_fixture:
            raise ValueError('Настоящая автопередача доступна только в основном Bridge')
        if self.acp_pair is None:
            from bridge.send_journal import SendJournal
            from cli_dispatcher.acp_pair import AcpAutoTransfer
            from cli_dispatcher.desktop_r2 import LEGACY_SESSIONS, inspect_legacy_chrome_guard
            def check(pin):
                for path in (self.sessions.path, LEGACY_SESSIONS):
                    result = inspect_legacy_chrome_guard(pin, sessions_path=path)
                    if not result['ok'] or result['blocked']:
                        return False
                return True
            lane_dir = self.data_dir / 'auto_transfer_cdp'
            self.acp_pair = AcpAutoTransfer(
                lane_dir,
                legacy_check=check,
                gpt_factory=self._acp_gpt_factory,
                client_factory=self._acp_client_factory or self._default_acp_client_factory(),
                journal=self._acp_journal or SendJournal(),
                project_resolver=lambda: self._resolve_acp_project(lane_dir),
            )
            pair = self.acp_pair
            pair.delivery_ledger = self.data_dir / 'delivery_seen.json'
            pair.timing_sink = lambda stage, **fields: self.events.append(
                '', 'automatic_timing', stage, **fields)
            def launch_reserved():
                # Same service busy/Stop lifecycle as exact-preview launch,
                # without asking for or manufacturing a second owner consent.
                with self.lock:
                    self._ensure_idle()
                    self.busy = True
                    self.operation = pair.auth.operation_id
                    self.cancel = pair.cancel
                    self.message = 'Предварительный допуск израсходован; запуск Cursor CLI.'
                    def done():
                        with self.lock:
                            self.busy = False
                            self.stopping = False
                            self.message = 'Автопередача: '+pair.engine.data['state']
                    try:
                        pair.launch(done)
                        self.worker = pair.worker
                    except Exception:
                        self.busy = False
                        pair.auth.revoke()
                        raise
            pair.on_reserved_launch = launch_reserved
            self._attach_automatic_cursor(self.acp_pair)
        return self.acp_pair

    def _connect_acp_pair(self, target_id, pin):
        raise ValueError('Старый маршрут автопередачи удалён.')
        from bridge.cdp.discover import list_chatgpt_chats
        from cli_dispatcher.auto_transfer_cdp import CdpEndpoint
        from cli_dispatcher.auto_transfer_chats import chat_link
        pair=self._get_acp_pair()
        factory=self._acp_gpt_factory
        if factory is None:
            targets=[t for t in list_chatgpt_chats(9222) if t.target_id==target_id]
            if len(targets)!=1 or chat_link(targets[0].url)[0]!=pin:
                raise ValueError('Выбранный GPT target/URL не совпадает с pin')
            with stage('cdp_connect'):
                endpoint=CdpEndpoint(targets[0], pair, allow_loading_history=True)
        else:
            endpoint=factory(target_id, pin, pair)
        with stage('observe'):
            return pair.connect(endpoint)

    def _get_acp_source_state(self, probe_override=None, status_timeout=None):
        raise ValueError('Старый маршрут автопередачи удалён.')
        if self.closed or self.is_fixture:
            raise ValueError('Настоящая автопередача доступна только в основном Bridge')
        from cli_dispatcher.acp_readiness import source_state, probe_gpt
        from cli_dispatcher.desktop_r2 import LEGACY_SESSIONS, inspect_legacy_chrome_guard
        from bridge.send_journal import get_journal_path
        binding=self.auto_transfer_binding or {}
        selected={}
        path=self.data_dir/'auto_transfer_chats.json'
        if path.is_file():selected=json.loads(path.read_text(encoding='utf-8')).get('selection',{})
        key=binding.get('selected_gpt_key') or ''
        pin=binding.get('selected_gpt_pin') or (key.split(':')[1] if key.startswith('gpt:') else None) or selected.get('gpt_pin')
        target=binding.get('opened_gpt_target_id') or selected.get('gpt_target_id')
        if pin:
            key='gpt:'+pin+(':'+target if target else '')
        def legacy(pin):
            return all((r:=inspect_legacy_chrome_guard(pin,sessions_path=p))['ok'] and not r['blocked']
                       for p in (self.sessions.path,LEGACY_SESSIONS))
        catalog=self._get_auto_chat_catalog()
        cdp_available=None
        def probe(pin,target):
            nonlocal cdp_available
            if probe_override is None and self._acp_gpt_factory is not None and self.acp_pair and self.acp_pair.gpt:
                cdp_available=True
                return _read_gpt_status(self.acp_pair.gpt, status_timeout)
            with stage('profile_cdp'):
                cdp_available=False
                catalog.ensure_profile()
                cdp_available=True
            if probe_override is not None:
                return probe_override(pin,target)
            with stage('dom_ready'):
                if status_timeout is None:
                    return probe_gpt(pin,target)
                return probe_gpt(pin,target,timeout=status_timeout)
        result=source_state(self.data_dir/'auto_transfer_cdp',get_journal_path(),pin,target,legacy_check=legacy,probe=probe)
        result['observer_ready']=False  # A DOM probe alone is not an active observer.
        result.update(selected_gpt_key=key,selected_gpt_pin=pin,selected_cursor_key='',
                      project_busy=self.busy,gpt_cdp_available=cdp_available,
                      acp_live_armed=False,acp_resume_verified=False,acp_live=self._acp_live_view())
        if self.busy or self.stopping:
            result.update(source_ready=False,live_available=False,gpt_status='paused')
        return result

    def _get_acp_pair_state(self, status_timeout=None):
        pair=self.acp_pair
        if pair and pair.engine and self.busy and self.operation==pair.engine.data.get('operation_id'):
            return self._with_unsent_kind(dict(pair.snapshot(),cursor_transport='acp',project_busy=False,
                confirmed_gpt_pin=pair.gpt.pin,opened_gpt_target_id=pair.gpt.target.target_id,
                acp_live=self._acp_live_view(),acp_live_armed=False,cursor_cdp_status='not_required'))
        reading=[]
        def probe_once(pin,target):
            with stage('find_main'):
                if pair.gpt.pin!=pin or pair.gpt.target.target_id!=target:
                    raise ValueError('GPT pin/target не совпадает с закреплённым наблюдением')
            with stage('dom_ready'):
                dom_started = time.monotonic()
                from cli_dispatcher.auto_transfer_cdp import UnreadableTurn
                try:
                    snap=_read_gpt_status(pair.gpt, status_timeout)
                except UnreadableTurn as exc:
                    if exc.pin!=pin or exc.busy:
                        raise
                    if callable(getattr(pair, '_recover_boundary', None)) and callable(getattr(pair.gpt, 'scroll_older', None)):
                        _, window=pair._recover_boundary(pair.engine.data, [], dict(status='unproven', rows=[], note=None))
                        if window['status']=='unproven':
                            raise
                    snap=_read_gpt_status(pair.gpt, status_timeout)
            pair._last_gpt_dom_seconds = time.monotonic()-dom_started
            reading.append(snap)
            return snap
        reusable=bool(pair and pair.engine and pair.gpt)
        source=self._get_acp_source_state(probe_once if reusable else None, status_timeout)
        note=getattr(pair, 'observation_note', None)
        if (getattr(pair, '_boundary_attempts', 0) and isinstance(note, dict) and note.get('message')
                and source.get('connection_error_domain')=='content'):
            source['observation_note']=note
            source['ordering_status']='unproven'
            source['boundary_retry_pending']=pair.boundary_retry_pending()
            source['observation_recovery']=pair._observation_recovery()
        if reusable and reading:
            if source.get('ordering_status') in ('idle','ready') and source.get('source_ready') and not source.get('error'):
                pair.last_observed_monotonic=time.monotonic()
            else:
                pair.last_observed_monotonic=None
                if source.get('ordering_status')=='unproven':pair.ordering_status='unproven'
        if source.get('error') and source.get('ordering_status')!='ordering_unproven':
            # Pin/profile/journal failures from the independent source check must
            # not be erased by stale in-memory pair readiness.
            if pair and source.get('connection_error_domain')=='content':
                pair.stable=None
            if pair and hasattr(pair, 'mark_network_poll'):
                pair.mark_network_poll('source_error')
            return self._with_unsent_kind(source)
        pair=self.acp_pair
        if pair and pair.engine and not self.busy:
            with stage('observe'):
                if reading:pair.observe(source_snapshot=reading[0])
                else:pair.observe()
            snap=pair.snapshot()
            source.update(snap)
            source.update(acp_handoff_available=True,cursor_cdp_status='not_required',
                          acp_live=self._acp_live_view(),project_busy=self.busy)
            if self.auto_transfer_binding:
                key=source.get('selected_gpt_key')
                source.update(self.auto_transfer_binding)
                source['selected_gpt_key']=key
                source['confirmed_gpt_pin'] = snap.get('confirmed_gpt_pin')
            if snap.get('source_ready'):
                source.update(connection_state='gpt_ready',connection_error='',error=snap.get('error',''))
        else:
            source.update(acp_handoff_available=True,live_available=False)
        if self.busy or self.stopping:
            source.update(live_available=False,source_ready=False)
        return self._with_unsent_kind(source)

    def initialize_auto_transfer_baseline(self,gpt_pin,cursor_pin,confirm=False):
        raise ValueError('Старый маршрут автопередачи удалён.')
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()=='acp':
                raise ValueError('ACP использует сохранённую GPT-границу; парная CDP-инициализация здесь недоступна')
            if self.preview or self.analysis_preview or self.is_fixture:
                raise ValueError('Закройте подготовку другого режима; нужны подключённые реальные чаты')
            lane=self._get_auto_transfer_live()
            result=lane.initialize_baseline(gpt_pin,cursor_pin,confirm)
            if self.auto_transfer_binding:
                self.auto_transfer_binding.update(connection_state='available',connection_error='',connection_error_domain='',
                    confirmed_gpt_pin=gpt_pin,confirmed_cursor_pin=cursor_pin)
                result.update(self.auto_transfer_binding)
            return result

    def disconnect_auto_transfer_live(self):
        with self.lock:
            self._ensure_idle()
            if self.auto_transfer_live:
                self.auto_transfer_live.close()
                self.auto_transfer_live=None
            if self.acp_pair:
                self.acp_pair.close()
                self.acp_pair=None
            self.auto_transfer_binding=None
            return dict(state='disconnected',transport=self._cursor_transport(),preview=None,live_available=False,
                        acp_handoff_available=self._cursor_transport()=='acp')

    def _cursor_transport(self):
        return 'acp'

    def set_auto_transfer_cursor_transport(self, mode):
        # Compatibility with older windows that explicitly selected background Cursor.
        with self.lock:
            if mode != 'acp':
                raise ValueError('Автопередача работает только с фоновым Cursor')
            if self.is_fixture:
                return dict(cursor_transport=mode, acp_live_armed=False, acp_resume_verified=False, live_available=False)
            return self.get_auto_transfer_live_state()

    def _acp_live_view(self):
        # getattr: partial objects built via __new__ in tests have no acp_live slot.
        if getattr(self, 'acp_live', None) is not None:
            return self.acp_live.view()
        path=self.data_dir / 'auto_transfer_cdp' / 'acp_live' / 'state.json'
        if not path.is_file():
            return dict(state='idle', preview=None, operation_id=None, answer='', matched=False, error='', resume_verified=False)
        try:
            data=json.loads(path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            return dict(state='uncertain', preview=None, operation_id=None, answer='', matched=False,
                        error='Повреждена подготовка ACP-теста', resume_verified=False)
        from cli_dispatcher.acp_live import _public_view
        return _public_view(data)

    def _get_acp_live(self):
        if self.acp_live is None:
            from bridge.send_journal import SendJournal
            from cli_dispatcher.acp_live import AcpLiveTest
            self.acp_live=AcpLiveTest(
                self.data_dir / 'auto_transfer_cdp' / 'acp_live',
                self._acp_journal or SendJournal(),
                self._acp_client_factory)
        return self.acp_live

    def prepare_acp_live_test(self):
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()!='acp':
                raise ValueError('Сначала выберите фоновый ACP. Подготовка ничего не отправляет.')
            view=self._get_acp_live().prepare()
            result=self.get_auto_transfer_live_state()
            result['acp_live']=view
            return result

    def start_acp_live_test(self, operation_id, consent=False):
        with self.lock:
            self._ensure_idle()
            if self.preview or self.analysis_preview:
                raise ValueError('Закройте подготовку другого режима')
            if self._cursor_transport()!='acp':
                raise ValueError('Текстовый ACP-тест доступен только в режиме ACP')
            view=self._get_acp_live().start(operation_id, consent is True)
            self.busy=True
            self.operation=operation_id
            live=self.acp_live
            def done():
                if live.thread is not None:
                    live.thread.join(180)
                with self.lock:
                    if self.operation==operation_id:
                        self.operation=None
                    self.busy=False
                    self.stopping=False
            threading.Thread(target=done, name='acp-live-wait', daemon=True).start()
            result=self.get_auto_transfer_live_state()
            result['acp_live']=view
            return result

    def stop_acp_live_test(self, operation_id):
        with self.lock:
            view=self._get_acp_live().stop(operation_id)
            result=self.get_auto_transfer_live_state()
            result['acp_live']=view
            return result

    def prepare_acp_delivered_closure(self):
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()!='acp':
                raise ValueError('Завершение ACP доступно только в режиме ACP')
            view=self._get_acp_live().prepare_delivered_closure()
            result=self.get_auto_transfer_live_state()
            result['acp_live']=self.acp_live.view()
            result['acp_closure']=view
            return result

    def confirm_acp_delivered_closure(self, preview_id, consent=False):
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()!='acp':
                raise ValueError('Завершение ACP доступно только в режиме ACP')
            view=self._get_acp_live().confirm_delivered_closure(preview_id, consent is True)
            result=self.get_auto_transfer_live_state()
            result['acp_live']=view
            result['acp_closure']=None
            return result

    def cancel_acp_delivered_closure(self):
        with self.lock:
            view=self._get_acp_live().cancel_delivered_closure() if self.acp_live else {}
            return dict(cancelled=True, acp_live=view, acp_closure=None)

    def initialize_acp_gpt_baseline(self, gpt_pin, confirm=False, recovery=None):
        raise ValueError('Старый маршрут автопередачи удалён.')
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()!='acp':
                raise ValueError('Граница GPT для ACP доступна только в режиме ACP')
            if self.preview or self.analysis_preview or self.is_fixture:
                raise ValueError('Закройте подготовку другого режима; нужны подключённые реальные чаты')
            pair=self.acp_pair
            if not pair or not pair.engine or not pair.gpt:
                raise ValueError('Сначала подтвердите GPT-чат')
            if recovery is not None:
                if confirm is not True or is_live_send_armed():
                    raise ValueError('Подтвердите восстановление наблюдения при выключенном Live Send')
                catalog=self._get_auto_chat_catalog()
                catalog.ensure_profile()
                selected=catalog.data.get('selection',{})
                owned=catalog.data.get('service_tab') or {}
                target=pair.gpt.target.target_id
                if (not catalog._owned_browser_ws or selected.get('gpt_pin')!=gpt_pin or selected.get('gpt_target_id')!=target
                        or owned.get('state')!='owned' or owned.get('target_id')!=target
                        or owned.get('browser_ws')!=catalog._owned_browser_ws):
                    raise ValueError('Служебная вкладка выбранного GPT изменилась')
            result=pair.initialize_gpt_baseline(gpt_pin, confirm is True, recovery)
            result.update(cursor_transport='acp', acp_live=self._acp_live_view(),
                          acp_handoff_available=True, cursor_cdp_status='not_required')
            if self.auto_transfer_binding:
                result.update(self.auto_transfer_binding)
                result['confirmed_gpt_pin']=pair.gpt.pin
            return result

    def start_auto_transfer_live(self, operation_id, consent, gpt_pin, cursor_pin):
        raise ValueError('Старый маршрут автопередачи удалён.')
        from bridge.host_send_gate import register_auto_transfer_grant
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()=='acp':
                raise ValueError('CDP-пара в режиме ACP не вооружена. Подтвердите отдельный preview ACP-пары.')
            if self.preview or self.analysis_preview:
                raise ValueError('Подготовлен запуск другого режима')
            lane=self._get_auto_transfer_live()
            auth=lane.authorize(operation_id,consent,gpt_pin,cursor_pin)
            try:
                register_auto_transfer_grant(auth)
            except Exception:
                auth.revoke()
                lane.engine.stop()
                raise
            self.busy=True
            self.operation=operation_id
            self.cancel=lane.cancel
            self.message='Автопередача: разрешена одна пара сообщений.'
            def done():
                with self.lock:
                    self.busy=False
                    self.stopping=False
                    self.message='Автопередача: '+lane.engine.data['state']
            lane.launch(done)
            self.worker=lane.worker
            return lane.snapshot()

    def authorize_next_cursor_task(self, gpt_pin, project, files, actions, seconds=600, consent=False):
        """K2.3a: owner scope reservation only; no CLI or host submit registration."""
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()!='acp' or self.is_fixture or not self.acp_pair:
                raise ValueError('Подключите GPT в режиме Cursor CLI/ACP')
            if self.preview or self.analysis_preview:
                raise ValueError('Закройте подготовку другого режима')
            root=Path(project)
            if not root.is_absolute() or str(root.resolve())!=self.catalog.selected:
                raise ValueError('Допуск выдаётся только выбранной рабочей копии')
            self._guard_project_path(root)
            binding=self.catalog.binding_for(str(root.resolve()))
            if (self.sandbox_root is None or not root.resolve().is_relative_to((self.sandbox_root/'projects').resolve())
                    or binding.kind!='disposable_copy' or binding.archived or not binding.source_origin
                    or root.resolve()==Path(binding.source_origin).resolve()):
                raise ValueError('Нужна зарегистрированная disposable-копия, не оригинал')
            from cli_dispatcher.auto_transfer_authorization import _scope_file
            from cli_dispatcher.project_context import _path_in_allowlist
            if not isinstance(files,(list,tuple)) or not files:
                raise ValueError('Укажите конкретные файлы')
            if any(not _path_in_allowlist(_scope_file(root.resolve(),f),binding.allowed_paths) for f in files):
                raise ValueError('Файлы выходят за существующую область проекта')
            return self.acp_pair.reserve_next_cursor_task(gpt_pin=gpt_pin,project=str(root.resolve()),
                files=files,actions=actions,seconds=seconds,consent=consent)

    def cancel_next_cursor_task(self, operation_id):
        with self.lock:
            self._ensure_idle()
            pair=self.acp_pair
            if not pair or not pair.pre_authorization or pair.pre_authorization.operation_id!=operation_id:
                raise ValueError('Неизвестный предварительный допуск')
            pair.cancel_next_cursor_task()
            return pair.pre_authorization_status()

    def start_acp_pair_live(self, operation_id, consent, gpt_pin, cursor_pin):
        raise ValueError('Старый маршрут автопередачи удалён.')
        from bridge.host_send_gate import register_acp_pair_grant
        from cli_dispatcher.acp_pair import ACP_PIN
        with self.lock:
            self._ensure_idle()
            if self._cursor_transport()!='acp':
                raise ValueError('Сначала выберите фоновый ACP')
            if self.preview or self.analysis_preview:
                raise ValueError('Подготовлен запуск другого режима')
            if cursor_pin != ACP_PIN:
                raise ValueError('ACP-пара принимает только назначение acp:bridge')
            pair=self.acp_pair
            if not pair or not pair.engine:
                raise ValueError('Сначала подключите GPT для ACP-пары')
            auth=pair.authorize(operation_id,consent is True,gpt_pin,cursor_pin)
            try:
                register_acp_pair_grant(auth)
            except Exception:
                auth.revoke()
                pair.engine.stop()
                raise
            self.busy=True
            self.operation=operation_id
            self.cancel=pair.cancel
            self.message='ACP-пара: разрешена одна передача GPT→ACP→GPT.'
            if pair.engine.grant.get('diagnostic_expected'):
                self.message='Диагностика: разрешён один запуск Cursor CLI с локальным ответом.'
            def done():
                with self.lock:
                    self.busy=False
                    self.stopping=False
                    self.message='ACP-пара: '+pair.engine.data['state']
            pair.launch(done)
            self.worker=pair.worker
            return pair.snapshot()

    def stop_auto_transfer_live(self, operation_id):
        if self.acp_pair and self.acp_pair.engine and operation_id == self.acp_pair.engine.data.get('operation_id'):
            return self.stop_acp_pair_live(operation_id)
        lane=self.auto_transfer_live
        if self.auto_unsent_close:
            self.auto_unsent_close.cancel()
            if not lane or not lane.engine:
                return self.get_auto_transfer_live_state()
        if not lane or not lane.engine or operation_id != lane.engine.data.get('operation_id'):
            raise ValueError('Неизвестная операция автопередачи')
        lane.cancel.set()
        if lane.auth:lane.auth.revoke()
        return lane.stop(operation_id)

    def cancel_acp_pair_preview(self, operation_id):
        """Forget one prepared preview. Does not grant, send, or stop the pair."""
        with self.lock:
            if self.closed or self.busy:
                raise ValueError('Сначала дождитесь остановки передачи')
            pair=self.acp_pair
            if not pair or not pair.engine:
                raise ValueError('Нет этого Preview')
            return pair.cancel_preview(operation_id)

    def stop_acp_pair_live(self, operation_id):
        pair=self.acp_pair
        if pair and pair.pre_authorization and pair.pre_authorization.operation_id==operation_id:
            return pair.stop(operation_id)
        if not pair or not pair.engine or operation_id != pair.engine.data.get('operation_id'):
            raise ValueError('Неизвестная ACP-пара')
        pair.cancel.set()
        if pair.auth:pair.auth.revoke()
        if pair.cursor:pair.cursor.close()
        return pair.stop(operation_id)

    def _unsent_close_guard(self):
        self._ensure_idle()
        if self.closed or self.is_fixture or self.preview or self.analysis_preview:
            raise ValueError('Завершение доступно только в простаивающем основном Bridge')
        lane=self.auto_transfer_live
        if lane and ((lane.worker and lane.worker.is_alive()) or
                (lane.auth and not lane.auth.revoked) or (lane.engine and lane.engine.grant)):
            raise ValueError('Сначала дождитесь остановки отправки/агента')
        pair=self.acp_pair
        if pair and ((pair.worker and pair.worker.is_alive()) or
                (pair.auth and not pair.auth.revoked) or (pair.engine and pair.engine.grant)):
            raise ValueError('Сначала дождитесь остановки ACP/CLI')

    def _unsent_close_kind(self, result=None):
        from cli_dispatcher.auto_transfer_close import GPT_RETURN_ACK_CASE
        data=result or {}
        path=self.data_dir/'auto_transfer_cdp'/'state.json'
        if path.is_file():
            try:saved=json.loads(path.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):saved={}
            data={**saved,**data}
        if data.get('operation_id')==GPT_RETURN_ACK_CASE['task_id'] and data.get('state') in ('uncertain','finalizing_unsent'):
            return 'gpt_return_ack'
        return ''

    def _restore_terminal_transfer_state(self, state):
        """RELEASE.2: a durable unresolved/closed attempt wins over transport status.

        The extension poll reports a healthy observation channel as `watching`, which
        used to hide an unfinished send recorded in auto_transfer_cdp/state.json. A
        not-proven delivery must stay visible (uncertain/stopped) until the owner
        closes it — this strengthens, never weakens, the no-repeat guarantee.
        """
        path = self.data_dir / 'auto_transfer_cdp' / 'state.json'
        if not path.is_file():
            return state
        try:
            saved = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            return state
        if not isinstance(saved, dict):
            return state
        if saved.get('state') not in ('uncertain', 'finalizing_unsent', 'stopped'):
            return state
        restored = dict(state)
        for key in ('state', 'operation_id', 'closure_outcome', 'error', 'recipient'):
            if key in saved:
                restored[key] = saved[key]
        # Never expose a permission to send while the outcome is unresolved.
        restored['live_available'] = False
        restored['permitted'] = False
        restored['preview'] = None
        return restored

    def _cursor_facts(self):
        """CLI presence only. Never starts Cursor, ACP, or a model request."""
        found=False
        try:
            from cli_dispatcher.providers.cursor_cli import find_agent_cmd
            found=find_agent_cmd() is not None
        except Exception:
            found=False
        client=getattr(getattr(getattr(self, 'acp_pair', None), 'cursor', None), 'client', None)
        proven=bool(client is not None and getattr(client, 'resume_verified', False) is True
                    and getattr(client, 'loaded_session_id', None))
        proc=getattr(client, 'proc', None) if client is not None else None
        started=bool(proc is not None and getattr(proc, 'poll', lambda: 0)() is None)
        return dict(cursor_cli_found=found, cursor_session_proven=proven, cursor_process_started=started)

    def _annotate_cursor(self, result):
        if not isinstance(result, dict) or result.get('cursor_transport') not in (None, 'acp'):
            return result
        if result.get('cursor_transport')!='acp' and self._cursor_transport()!='acp':
            return result
        return dict(result, **self._cursor_facts())

    def _with_unsent_kind(self, result):
        kind=self._unsent_close_kind(result)
        if kind:
            result=dict(result,unsent_close_kind=kind)
            if not str(result.get('error') or '').strip():
                result['error']='Отправка ответа Cursor в GPT не подтверждена (ACK timeout). Повтор запрещён.'
        return self._annotate_cursor(result)

    def _get_unsent_close(self, acp_attempt_id=None, gpt_return_attempt_id=None):
        current=self.auto_unsent_close
        if current is not None and (
                current.acp_attempt_id!=acp_attempt_id
                or getattr(current,'gpt_return_attempt_id',None)!=gpt_return_attempt_id):
            current.cancel()
            self.auto_unsent_close=None
        if self.auto_unsent_close is None:
            from cli_dispatcher.auto_transfer_close import UnsentClosure, inspect_cursor_unsent
            def selected():
                path=self.data_dir / 'auto_transfer_chats.json'
                return json.loads(path.read_text(encoding='utf-8')).get('selection',{})
            journal_path=self.auto_transfer_live.journal.path if self.auto_transfer_live else self._send_journal_path()
            if (acp_attempt_id is not None or gpt_return_attempt_id is not None) and self.acp_pair:
                journal_path=self.acp_pair.journal.path
            elif gpt_return_attempt_id is not None:
                journal_path=self._send_journal_path()
            self.auto_unsent_close=UnsentClosure(self.data_dir/'auto_transfer_cdp'/'state.json',journal_path,
                selected,inspect_cursor_unsent,self._unsent_close_guard,acp_attempt_id=acp_attempt_id,
                gpt_return_attempt_id=gpt_return_attempt_id)
        return self.auto_unsent_close

    def prepare_auto_transfer_unsent(self):
        with self.lock:
            from cli_dispatcher.auto_transfer_close import GPT_RETURN_ACK_CASE
            if self._unsent_close_kind()=='gpt_return_ack':
                return self._get_unsent_close(gpt_return_attempt_id=GPT_RETURN_ACK_CASE['attempt_id']).prepare()
            if self.auto_unsent_close and (self.auto_unsent_close.acp_attempt_id is not None
                    or getattr(self.auto_unsent_close,'gpt_return_attempt_id',None)):
                self.auto_unsent_close.cancel();self.auto_unsent_close=None
            return self._get_unsent_close().prepare()

    def prepare_acp_unsent(self, attempt_id):
        with self.lock:
            from cli_dispatcher.auto_transfer_close import ACP_PRELAUNCH_CASE
            if attempt_id!=ACP_PRELAUNCH_CASE['attempt_id']:
                raise ValueError('Неизвестная ACP-попытка; завершение запрещено')
            return self._get_unsent_close(attempt_id).prepare()

    def finish_acp_unsent(self, attempt_id, preview_id, consent=False):
        with self.lock:
            from cli_dispatcher.auto_transfer_close import ACP_PRELAUNCH_CASE
            closure=self.auto_unsent_close
            if (attempt_id!=ACP_PRELAUNCH_CASE['attempt_id'] or closure is None
                    or closure.acp_attempt_id!=attempt_id):
                raise ValueError('Нет точной подготовки завершения ACP')
            return self.finish_auto_transfer_unsent(preview_id,consent)

    def finish_auto_transfer_unsent(self, preview_id, consent=False):
        with self.lock:
            self._unsent_close_guard()
            if self.auto_unsent_close is None:
                raise ValueError('Нет подготовленного завершения')
            try:return self.auto_unsent_close.confirm(preview_id,consent)
            finally:
                # Publish durable state even after a partial failure. Never keep a
                # stale in-memory ready/uncertain engine over a finalization intent.
                if self.auto_unsent_close and self.auto_unsent_close.state_path.exists():
                    saved=json.loads(self.auto_unsent_close.state_path.read_text(encoding='utf-8'))
                    if self.auto_transfer_live and self.auto_transfer_live.engine:
                        self.auto_transfer_live.engine.data=saved
                    if self.acp_pair and self.acp_pair.engine:
                        self.acp_pair.engine.data=saved
                    if saved.get('closure_outcome')=='abandoned' and saved.get('state')=='stopped':
                        if self.auto_transfer_live:self.auto_transfer_live.close();self.auto_transfer_live=None
                        if self.acp_pair:self.acp_pair.close();self.acp_pair=None
                        self.auto_transfer_binding=None

    def cancel_auto_transfer_unsent(self):
        # No service lock: Stop must interrupt read-only verification promptly.
        if self.auto_unsent_close:self.auto_unsent_close.cancel()
        return dict(cancelled=True)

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

    def _result_app_project(self, rec):
        if self.sandbox_root is None or self.is_fixture:
            raise ValueError('Открытие результата доступно только для реальной рабочей копии.')
        if rec.state != 'complete' or not rec.scope_valid:
            raise ValueError('Открытие доступно после успешного завершения задачи в разрешённой области.')
        raw = Path(rec.project)
        project = self._guard_project_path(raw)
        if not project.is_relative_to(self.sandbox_root / 'projects'):
            raise ValueError('Результат находится вне папки рабочих копий.')
        for part in (raw, *raw.parents):
            if part == self.sandbox_root.parent:
                break
            if part.is_symlink() or part.is_junction():
                raise ValueError('Ссылки в пути запуска копии запрещены.')
        binding = self.catalog.binding_for(str(project))
        if binding.kind != 'disposable_copy' or not binding.source_origin or Path(binding.source_origin).resolve() == project:
            raise ValueError('Не подтверждена привязка результата к копии. Оригинал не запускается.')
        for other in self.store.list():
            if (other.id != rec.id and other.state != 'draft'
                    and Path(other.project).resolve() == project and other.created_at > rec.created_at):
                raise ValueError('Эту копию использовала более новая задача. Откройте результат новой задачи.')
        return project

    def _result_app_status(self, rec):
        try:
            return self.result_apps.describe(rec.id, self._result_app_project(rec))
        except (ValueError, OSError, SyntaxError) as exc:
            return dict(available=False, status='unavailable', message=str(exc), log='')

    def open_result_app(self, task_id, token):
        with self.lock:
            self._ensure_idle()
            if self.closed or self.preview is not None:
                raise ValueError('Сначала завершите или отмените подготовку задачи.')
            rec = self.store.get(task_id)
            if not rec:
                raise ValueError('Неизвестная задача')
            project = self._result_app_project(rec)
            # Completed tasks already carry a measured manifest in current R3.
            artifact = self.store.read_artifact(task_id) or {}
            if artifact.get('result_manifest'):
                from cli_dispatcher.project_versions import workspace_manifest, manifest_digest
                if manifest_digest(workspace_manifest(project)) != artifact['result_manifest']:
                    raise ValueError('Копия изменилась после завершения задачи. Открытие старого результата заблокировано.')
            return self.result_apps.start(task_id, project, token)

    def _promotion_context(self,task_id,*,applying=False):
        self._ensure_idle()
        if self.is_fixture or self.sandbox_root is None or self.preview or self.analysis_preview:
            raise ValueError('Сначала завершите текущую подготовку. Нужна зарегистрированная рабочая копия.')
        lane=self.auto_transfer_live
        if lane and ((lane.worker and lane.worker.is_alive()) or (lane.auth and not lane.auth.revoked)):
            raise ValueError('Сначала остановите автопередачу')
        rec=self.store.get(task_id)
        if not rec or not self._same_project(rec.project,self.catalog.selected):raise ValueError('Выберите проект этой задачи')
        binding=self.catalog.binding_for(rec.project)
        if binding.kind!='disposable_copy' or not binding.source_origin:raise ValueError('Нет подтверждённого оригинала')
        original=Path(binding.source_origin)
        if not original.is_absolute() or not original.is_dir():raise ValueError('Исходная папка отсутствует: '+str(original))
        if original.resolve().is_relative_to(self.sandbox_root.resolve()):raise ValueError('Вместо оригинала указана другая копия Bridge')
        if applying:
            self._result_app_project(rec)
            if not rec.ready_to_promote or rec.archived:raise ValueError('Результат не готов к переносу')
        for run in self.result_apps.running.values():
            if run['project'].resolve()==original.resolve() and run['process'].poll() is None:
                raise ValueError('Сначала закройте окно основного приложения')
        return rec,original

    def prepare_result_promotion(self,task_id,rollback=False):
        with self.lock:
            rec,original=self._promotion_context(task_id,applying=not rollback)
            if rollback:return self.result_promotion.prepare_rollback(task_id,original)
            reason=validate_approved_test_cmd(rec.test_cmd)
            if reason:raise ValueError(reason)
            return self.result_promotion.prepare(task_id,Path(rec.project),original,
                self.store.read_artifact(task_id) or {},rec.allowed_paths,rec.test_cmd)

    def cancel_result_promotion(self,preview_id):
        with self.lock:
            self._ensure_idle()
            p=self.result_promotion.preview
            if p and p['public']['preview_id']==preview_id:self.result_promotion.preview=None
            return {}

    def confirm_result_promotion(self,task_id,preview_id,consent=False,rollback=False):
        with self.lock:
            rec,original=self._promotion_context(task_id,applying=not rollback)
            # Validate before spawning. The worker consumes the same exact token.
            p=self.result_promotion.preview
            if consent is not True or not p or p['public']['preview_id']!=preview_id or p['public']['task_id']!=task_id or p['public']['kind']!=('rollback' if rollback else 'apply'):
                raise ValueError('Подтвердите точный просмотр переноса/отката')
            if not rollback and (p['public']['test_cmd']!=rec.test_cmd or p['public']['project']!=str(Path(rec.project).resolve())):
                raise ValueError('Задача изменилась после preview')
            self.cancel=threading.Event();cancel=self.cancel
            self.busy=True;self.operation=uuid.uuid4().hex;self.current_task=task_id
            self.message='Отменяю перенос…' if rollback else 'Сохраняю резервную копию и переношу результат…'
            checker=ProjectLoopRunner(self.store,None,None,should_stop=cancel.is_set,provider_timeout_s=120)
            self.runner=checker
            def work():
                try:
                    if rollback:
                        result=self.result_promotion.rollback(preview_id,consent,task_id,original,cancel.is_set)
                    else:
                        result=self.result_promotion.apply(preview_id,consent,task_id,original,
                            lambda root:checker._run_host_check_raw(rec.test_cmd,root),cancel.is_set)
                    with self.lock:self.message=result['message']
                    self.events.append(self.operation,'result_promotion',result['message'],source='host',task_id=task_id)
                except Exception as exc:self._error(self.operation,exc)
                finally:
                    with self.lock:self.busy=self.stopping=False;self.runner=None
            self.worker=threading.Thread(target=work,daemon=True);self.worker.start()
            return dict(task_id=task_id,operation_id=self.operation)

    def open_promoted_app(self,task_id):
        with self.lock:
            rec,original=self._promotion_context(task_id)
            result=self.result_promotion.status(task_id)
            if not result or result['state'] not in ('applied','check_failed'):raise ValueError('Нет завершённого переноса')
            info=self.result_apps.describe('original:'+task_id,original)
            return self.result_apps.start('original:'+task_id,original,info['token'])

    def get_task(self, task_id):
        rec = self.store.get(task_id)
        if not rec:
            raise ValueError('Неизвестная задача')
        public = rec.to_public_dict()
        public['title'] = rec.title or task_title(rec.goal)
        public['result_app'] = self._result_app_status(rec)
        promotion=self.result_promotion.status(task_id)
        public['promotion']=promotion
        public['can_apply_result']=bool(self.sandbox_root is not None and not self.is_fixture
            and rec.state=='complete' and rec.ready_to_promote and rec.scope_valid and not rec.archived
            and self.catalog.binding_for(rec.project).source_origin)
        accepted = self.catalog.accepted_for(self._origin(rec.project))
        public['accepted_for_next_tasks'] = accepted.get('task_id') == task_id
        public['can_accept_result'] = (self.sandbox_root is not None and rec.state == 'complete'
            and rec.ready_to_promote and rec.scope_valid and not rec.archived)
        public.pop('artifact_path', None)
        public['stages'] = build_stage_rows(phase=rec.phase, state=rec.state, history=rec.history,
            executor_count=rec.executor_count, last_checks_passed=rec.last_checks_passed,
            reason=rec.reason, error=rec.error)
        public["project_id"] = self._origin(rec.project)
        artifact = self.store.read_artifact(task_id) or {}
        public['reports'] = list(artifact.get('reports', []))
        if rec.error or rec.reason:
            public['reports'].append(dict(kind='Технические подробности', text=rec.error or rec.reason))
        static_only = 'bridge_host_check' in rec.test_cmd
        human_reason = user_problem(rec.error or rec.reason or 'Результат ещё не получен', rec.phase)
        if rec.state == 'draft':
            human_reason = 'Черновик сохранён. Выполнение ещё не начиналось.'
        elif rec.state == 'stopped':
            human_reason = ('Задача остановлена. Cursor не запускался.' if rec.executor_count == 0 else
                            'Задача остановлена. Полученные изменения сохранены в рабочей копии.')
        elif 'uncertain' in human_reason.lower() or 'resend' in human_reason.lower():
            human_reason = 'Доставка сообщения не подтверждена. Автоматический повтор запрещён.'
        artifact = self.store.read_artifact(task_id) or {}
        final = artifact.get('final_report') or {}
        checked_meta = final.get('checked') if isinstance(final.get('checked'), dict) else {}
        baseline_fails = checked_meta.get('baseline_failures') or checked_meta.get('baseline_still_failing') or []
        new_fails = checked_meta.get('new_failures') or []
        if rec.last_checks_passed is None and not final:
            checked_text = 'Не выполнялись'
        elif rec.last_checks_skipped:
            checked_text = 'Пропущены'
        elif rec.last_task_related_passed:
            checked_text = (
                'Задача: без новых ошибок'
                + (f'; прежние падения сохранены: {", ".join(map(str, baseline_fails[:8]))}' if baseline_fails else '')
            )
            if rec.last_checks_passed and static_only:
                checked_text = 'Базовая проверка пройдена; функциональные тесты не настроены'
            elif rec.last_checks_passed:
                checked_text = 'Успешно'
        elif rec.last_checks_passed:
            checked_text = 'Успешно'
        else:
            checked_text = 'Есть новые ошибки' if new_fails else 'Есть ошибки'
        issues = ''
        if rec.state in ('needs_user', 'stopped', 'failed', 'error'):
            issues = human_reason
        if new_fails:
            issues = (issues + ' · ' if issues else '') + 'Новые: ' + ', '.join(map(str, new_fails[:12]))
        if baseline_fails and rec.state == 'complete':
            issues = (issues + ' · ' if issues else '') + 'Прежние (не блокируют): ' + ', '.join(map(str, baseline_fails[:12]))
        binding = self.catalog.binding_for(rec.project)
        ready = bool(getattr(rec, 'ready_to_promote', False) or final.get('ready_to_promote'))
        public['result_summary'] = dict(
            done=human_reason if rec.state != 'complete' else (final.get('done') or human_reason or 'Задача выполнена'),
            checked=checked_text,
            issues=issues,
            result_path=rec.project,
            source_origin=binding.source_origin or '',
            ready_to_promote=ready,
            promote_note=(
                'Изменения только в рабочей копии; в оригинал не перенесены.'
                if ready else
                'К переносу в оригинал не готово.' if rec.state in ('complete','needs_user','stopped','failed','error','done') else ''
            ),
        )
        if promotion:
            public['result_summary']['promote_note']=promotion['message']
        return public

    def get_snapshot(self):
        with self.lock:
            preview = None
            if self.preview:
                preview = self.preview.to_public_dict()
                preview.update(preview_id=self.preview_id, payload=self.preview.payload,
                               omissions=[asdict(o) for o in self.preview.omissions])
                binding = self.catalog.binding_for(self.preview.project)
                preview['project_name'] = (Path(binding.source_origin).name if binding.source_origin else Path(self.preview.project).name)
                preview['source_origin'] = binding.source_origin
                preview['profile'] = binding.profile
            readiness = self._readiness_snapshot()
            armed = False if self.is_fixture else bool(readiness.get('live_send_armed'))
            planning_ready = (self.supports_task_permissions and infrastructure_ready(readiness)
                              and not [b for b in readiness.get('blockers',[]) if b!='live_send_disarmed'])
            target_error = None
            project_rows = []
            for k, p in self.projects.items():
                binding = self.catalog.binding_for(str(p))
                project_rows.append(dict(
                    id=k, name=(Path(binding.source_origin).name if binding.source_origin else p.name), path=str(p),
                    kind=binding.kind or ('hello' if p.name.startswith('hello_') else ''),
                    source_origin=binding.source_origin or '',
                    test_cmd=binding.test_cmd or self.command,
                    allowed_paths=list(binding.allowed_paths or self.allowed_paths),
                    last_goal=binding.last_goal or '',
                    demo=binding.kind=='hello' or p.name.startswith('hello_'),
                    archived=binding.archived,
                    profile=binding.profile,
                ))
            # A non-destructive projection: all aliases remain registered and on disk.
            grouped = {}
            for row in project_rows:
                identity = self._origin(row['path'])
                if identity not in grouped:
                    row['id'] = self._logical_id(row['id'], Path(row['path']))
                    row['copy_paths'] = []
                    row['project_id'] = identity
                    grouped[identity] = row
                grouped[identity]['copy_paths'].append(row['path'])
                if row['path'] == self.catalog.selected and row is not grouped[identity]:
                    row['id'] = grouped[identity]['id']
                    row['project_id'] = identity
                    row['copy_paths'] = grouped[identity]['copy_paths']
                    grouped[identity] = row
            project_rows = list(grouped.values())
            selected_id = next((r['id'] for r in project_rows if self._same_project(r['path'], self.catalog.selected)), '')
            selected_row = next((row for row in project_rows if row['id'] == selected_id), None)
            for row in project_rows:
                row['accepted_version'] = self.catalog.accepted_for(self._origin(row['path']))
            selected_goal = self.default_goal
            if selected_row and selected_row['kind']=='disposable_copy':
                selected_goal = selected_row['last_goal']
            if self.user_projects_only:
                selected_goal = ''
            gpt_status = 'fixture'
            cursor_status = 'fixture'
            if not self.is_fixture:
                detail = readiness if isinstance(readiness, dict) else {}
                chat = detail.get('chat') or {}
                conn = self.connection.snapshot() if self.connection else {}
                # GPT connection ≠ send-journal / Live ARM. Journal blockers stay in readiness.
                if conn.get('state') == 'connected' or (
                    chat.get('authorized') is True and detail.get('pin_open')
                ):
                    gpt_status = 'connected'
                elif detail.get('cdp', {}).get('cdp_ok') or conn.get('state') in (
                    'connecting', 'not_ready', 'login_required',
                ):
                    gpt_status = 'cdp_ok_pin_pending'
                else:
                    gpt_status = 'disconnected'
                phase = ''
                tid = self.current_task
                if tid:
                    rec = self.store.get(tid)
                    if rec is not None:
                        phase = getattr(rec, 'phase', '') or ''
                cursor_status = detail.get('cursor_agent_status') or (
                    'available' if detail.get('cursor_available') else 'missing'
                )
                if self.busy and phase in ('executor', 'host_tests'):
                    cursor_status = 'working'
            return dict(
                protocol_version=1, fixture=self.is_fixture,
                analysis_available=not self.is_fixture,
                mode='fixture' if self.is_fixture else 'real',
                sandbox=self.sandbox_root is not None,
                live_send_armed=armed,
                can_request_plan=self.supports_task_permissions,
                planning_ready=bool(planning_ready),
                launch_target_error=target_error,
                execution_plan=dict(self.execution_plan) if self.execution_plan else None,
                task_permission=(dict(stage=self.task_authorization.stage,project=self.task_authorization.project)
                                 if self.task_authorization and not self.task_authorization.revoked else None),
                blocked_send=dict((self.sessions._data.get('chrome_operations') or {}).get(self.chrome_session_id) or {}),
                readiness=readiness.get('status'),
                readiness_blockers=list(readiness.get('blockers') or []),
                readiness_detail=readiness,
                gpt_status=gpt_status,
                cursor_status=cursor_status,
                can_add_projects=bool(self.sandbox_root is not None and not self.is_fixture),
                user_projects_only=self.user_projects_only,
                backend_ok=True,
                connection=self.connection.snapshot() if self.connection else None,
                chrome_session_id=self.chrome_session_id,
                default_goal=(selected_goal if selected_goal is not None else
                              ('Записать ready в result.txt и проверить результат'
                               if self.is_fixture else '')),
                busy=self.busy, stopping=self.stopping,
                message=self.message, operation_id=(self.analysis_operation if self.analysis_operation and self.busy else self.operation), task_id=self.current_task,
                selected=selected_id,
                selected_meta=selected_row,
                projects=project_rows,
                preview=preview, tasks=[dict(id=r.id, title=r.title or task_title(r.goal), goal=r.goal, state=r.state, project=r.project, project_id=self._origin(r.project), archived=r.archived)
                                       for r in reversed(self.store.list())],
                notifications=self._notification_settings())

    def get_events(self, after_seq=0):
        return self.events.read(after_seq)

    def _notification_settings(self) -> dict:
        """B-IMG.7: three modes, exposed read-only in the snapshot."""
        try:
            from cli_dispatcher import delivery_notify
            mode = delivery_notify.load_mode(self.data_dir)
            return dict(mode=mode, modes=list(delivery_notify.MODES))
        except Exception:
            return dict(mode='important', modes=['all', 'important', 'off'])

    def set_notification_mode(self, mode):
        """Change the tray-notification mode. No focus, no restart, no provider call."""
        from cli_dispatcher import delivery_notify
        saved = delivery_notify.save_mode(self.data_dir, str(mode))
        self.events.append('', 'notifications', 'mode', mode=saved)
        return dict(mode=saved, notifications=self._notification_settings())

    def test_notification(self):
        from cli_dispatcher.delivery_notify import test_notification
        if self.is_fixture:
            return dict(status='unconfirmed', message='Проверка Windows недоступна в тестовом пульте.')
        result = test_notification()
        self.events.append('', 'notifications', 'test', **result)
        return result

    def export_text(self, kind, task_id=None):
        """Local text export only. No provider calls, clipboard writes or arbitrary paths."""
        if kind not in ('report', 'logs', 'answer'):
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
        if kind == 'answer':
            # Only the agent's answer text — not the journal/metadata of the full report.
            reports = (task.get('reports') if task else None) or []
            text = '\n\n'.join(r['text'] for r in reports if r.get('text'))
            if not task:
                text = 'Задача не выбрана.'
            elif not text:
                text = task.get('reason') or task.get('error') or 'Ответ ещё не готов.'
            return {'text': text, 'report_count': len(reports)}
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
            app = task.get('result_app') or {}
            if app:
                lines += ['Открытие приложения: ' + app.get('message', '')]
                if app.get('log'):
                    lines += ['', '--- Журнал запуска приложения ---', app['log']]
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
            blocked = (self.sessions._data.get('chrome_operations') or {}).get(self.chrome_session_id) or {}
            if blocked.get('state') in ('pending', 'uncertain'):
                lines += ['Запуск заблокирован: результат прежней отправки в выбранный чат не подтверждён.',
                          'Техническая причина: ' + str(blocked.get('detail') or '')]
            events = [row for row in events if row.get('operation_id') == self.operation] if self.operation else []
        lines += ['', '--- Журнал задачи (' + str(len(events)) + ' событий) ---']
        lines.extend(json.dumps(row, ensure_ascii=False) for row in events)
        return {'text': '\n'.join(lines), 'event_count': len(events)}

    def close(self):
        with self.lock:
            if self.busy:
                raise RuntimeError('Сначала остановите текущую задачу')
            self.closed = True
            limits = getattr(self, 'codex_rate_limits', None)
            if limits is not None:
                limits.stop()
            cursor_limits = getattr(self, 'cursor_rate_limits', None)
            if cursor_limits is not None:
                cursor_limits.stop()
            return_service = getattr(self, '_gpt_return_service', None)
            if return_service is not None:
                return_service.close()
            if self.auto_unsent_close:self.auto_unsent_close.cancel()
            if self.auto_transfer_live:
                self.auto_transfer_live.close()
            if self.acp_pair:
                self.acp_pair.close()
                self.acp_pair=None
            if self.analysis:
                self.analysis.close()
            if self.connection:
                # Events already flush per append; record teardown before Chrome stop.
                try:
                    self.events.append(
                        self.operation or '',
                        'chrome_teardown',
                        'closing: stop Bridge-owned Chrome only',
                        source='host',
                    )
                except Exception:
                    pass
                self.connection.close()
            self.instance.close()


class DesktopApi:
    def initialize_auto_transfer_baseline(self,gpt_pin,cursor_pin,confirm=False):
        return self._call('initialize_auto_transfer_baseline',gpt_pin,cursor_pin,confirm)

    def cancel_result_promotion(self,preview_id):
        return self._call('cancel_result_promotion',preview_id)

    def prepare_result_promotion(self,task_id,rollback=False):
        return self._call('prepare_result_promotion',task_id,rollback)

    def confirm_result_promotion(self,task_id,preview_id,consent=False,rollback=False):
        return self._call('confirm_result_promotion',task_id,preview_id,consent,rollback)

    def open_promoted_app(self,task_id):
        return self._call('open_promoted_app',task_id)

    """Only this facade is exposed to JavaScript, never service internals."""
    def __init__(self, service, on_ui_ready=None, on_choose_folder=None,
                 on_choose_analysis_file=None, window_host=None, *, startup_log=None):
        self._service = service
        self._on_ui_ready = on_ui_ready
        self._on_choose_folder = on_choose_folder
        self._on_choose_analysis_file = on_choose_analysis_file
        self._window_host = window_host
        self._startup_log = startup_log
        self._startup_snapshot_lock = threading.Lock()
        self._startup_snapshot_started = False

    def trace_ui_startup(self, event):
        if self._startup_log is not None and event in (
            'get_snapshot.begin', 'get_snapshot.end', 'get_snapshot.error',
            'ui_ready.begin', 'ui_ready.end', 'ui_ready.error',
        ):
            self._startup_log(f'react.{event}')
        return {'ok': True, 'data': {}}

    def open_transfer_window(self):
        return self._window_call('open')

    def get_transfer_window_state(self):
        result=self._window_call('snapshot')
        if result.get('ok'):
            result['data']['connection_timing']=public_trace(getattr(self._service,'_connection_trace',None))
            limits = getattr(self._service, 'codex_rate_limits', None)
            if isinstance(self._service, DesktopService) and limits is not None:
                limits.refresh_if_stale()
                result['data']['codex_rate_limits'] = limits.view()
            cursor_limits = getattr(self._service, 'cursor_rate_limits', None)
            if isinstance(self._service, DesktopService) and cursor_limits is not None:
                cursor_limits.refresh_if_stale()
                result['data']['cursor_rate_limits'] = cursor_limits.view()
            if isinstance(self._service, DesktopService):
                result['data']['cursor_acp_budget_s'] = self._service._multi_agent().registry.cursor_acp_budget_s
                result['data']['notifications'] = self._service._notification_settings()
        return result

    def refresh_codex_rate_limits(self):
        return self._call('refresh_codex_rate_limits')

    def refresh_cursor_rate_limits(self):
        return self._call('refresh_cursor_rate_limits')

    def hide_transfer_window(self):
        return self._window_call('hide')

    def minimize_transfer_window(self):
        return self._window_call('minimize')

    def set_transfer_topmost(self, enabled):
        return self._window_call('set_topmost',enabled)

    def activate_transfer_input(self):
        return self._window_call('activate_input')

    def begin_transfer_drag(self):
        return self._window_call('begin_drag')

    def resize_transfer_window(self, width, height):
        return self._window_call('resize_panel', width, height)

    def set_transfer_window_expanded(self, expanded):
        return self._window_call('set_panel_expanded', expanded)

    def move_transfer_window(self, dx, dy):
        return self._window_call('move',dx,dy)

    def collapse_transfer_window(self, value):
        return self._window_call('set_collapsed',value)

    def dock_transfer_window(self, side):
        return self._window_call('set_side',side)

    def select_transfer_chat(self, key):
        return self._window_call('select_chat',key)

    def show_transfer_chrome(self):
        return self._call('show_transfer_chrome')

    def hide_transfer_chrome(self):
        return self._call('hide_transfer_chrome')

    def open_transfer_chat_picker(self):
        return self._window_call('open_chat_picker')

    def _window_call(self, name, *args):
        try:
            if self._window_host is None:
                raise ValueError('Мини-окно недоступно в этом запуске')
            return {'ok':True,'data':getattr(self._window_host,name)(*args)}
        except Exception as exc:
            return {'ok':False,'error':{'code':'WINDOW_UNAVAILABLE','message':str(exc)}}

    def choose_analysis_file(self):
        try:
            if self._service.busy or self._on_choose_analysis_file is None:
                raise ValueError('Выбор снимка сейчас недоступен')
            return {'ok': True, 'data': {'path': self._on_choose_analysis_file() or ''}}
        except Exception as exc:
            return {'ok': False, 'error': {'message': str(exc)}}

    def list_auto_transfer_chats(self, refresh=False):
        return self._call('list_auto_transfer_chats',refresh)

    def add_auto_transfer_chat(self, url, title=''):
        return self._call('add_auto_transfer_chat',url,title)

    def select_auto_transfer_chats(self, gpt_key, cursor_key):
        return self._call('select_auto_transfer_chats',gpt_key,cursor_key)

    def auto_connect_auto_transfer_chats(self, gpt_key='', cursor_key=''):
        return self._call('auto_connect_auto_transfer_chats',gpt_key,cursor_key)

    def discover_auto_transfer(self):
        return self._call('discover_auto_transfer')

    def connect_auto_transfer_live(self, gpt_key, cursor_key):
        return self._call('connect_auto_transfer_live',gpt_key,cursor_key)

    def list_automatic_cursor_chats(self):
        return self._call('list_automatic_cursor_chats')

    def recover_connections(self):
        return self._call('recover_connections')

    def select_automatic_cursor_chat(self, key):
        return self._call('select_automatic_cursor_chat', key)

    def select_cursor_cli_session(self, session_id=''):
        return self._call('select_cursor_cli_session', session_id)

    def create_cursor_cli_session(self, project_id, folder=''):
        return self._call('create_cursor_cli_session', project_id, folder)

    def arm_automatic_send_once(self):
        return self._call('arm_automatic_send_once')

    def arm_automatic_send(self):
        return self._call('arm_automatic_send')

    def stop_automatic_send(self):
        return self._call('stop_automatic_send')

    def arm_gpt_return(self):
        return self._call('arm_gpt_return')

    def stop_gpt_return(self):
        return self._call('stop_gpt_return')

    def gpt_channels_view(self):
        return self._call('gpt_channels_view')

    def select_gpt_channel_view(self, binding_id):
        return self._call('select_gpt_channel_view', binding_id)

    def arm_channel_automatic_send(self, binding_id, mode='on'):
        return self._call('arm_channel_automatic_send', binding_id, mode)

    def disarm_channel_automatic_send(self, binding_id):
        return self._call('disarm_channel_automatic_send', binding_id)

    def arm_channel_gpt_return(self, binding_id):
        return self._call('arm_channel_gpt_return', binding_id)

    def disarm_channel_gpt_return(self, binding_id):
        return self._call('disarm_channel_gpt_return', binding_id)

    def stop_gpt_channel(self, binding_id):
        return self._call('stop_gpt_channel', binding_id)

    def resume_gpt_channel(self, binding_id):
        return self._call('resume_gpt_channel', binding_id)

    def rename_gpt_channel(self, binding_id, title):
        return self._call('rename_gpt_channel', binding_id, title)

    def disconnect_gpt_channel(self, binding_id):
        return self._call('disconnect_gpt_channel', binding_id)

    def list_multi_agents(self):
        return self._call('list_multi_agents')

    def cursor_cli_preference_models(self):
        return self._call('cursor_cli_preference_models')

    def set_cursor_cli_preferences(self, alias, mode, model):
        return self._call('set_cursor_cli_preferences', alias, mode, model)

    def select_default_agent(self, alias=''):
        return self._call('select_default_agent', alias)

    def select_codex_session(self, alias, session_id=''):
        return self._call('select_codex_session', alias, session_id)

    def list_codex_sessions(self, alias=''):
        return self._call('list_codex_sessions', alias)

    def create_codex_session(self, alias):
        return self._call('create_codex_session', alias)

    def register_multi_agent(self, alias, chat_id, repo, title='', project_id=''):
        return self._call('register_multi_agent', alias, chat_id, repo, title, project_id)

    def register_codex_agent(self, alias, repo, title='', project_id=''):
        return self._call('register_codex_agent', alias, repo, title, project_id)

    def register_cursor_cli_agent(self, alias, repo, model='auto', mode='agent'):
        return self._call('register_cursor_cli_agent', alias, repo, model, mode)

    def register_worker_agent(self, alias, repo, title='', project_id='', mode='direct'):
        return self._call('register_worker_agent', alias, repo, title, project_id, mode)

    def unregister_multi_agent(self, alias):
        return self._call('unregister_multi_agent', alias)

    def stop_multi_agent(self, alias=''):
        return self._call('stop_multi_agent', alias)

    def cancel_multi_agent_task(self, task_id=''):
        return self._call('cancel_multi_agent_task', task_id)

    def set_max_parallel(self, value=2):
        return self._call('set_max_parallel', value)

    def set_notification_mode(self, mode):
        return self._call('set_notification_mode', mode)

    def test_notification(self):
        return self._call('test_notification')

    def send_manual_agent_task(self, alias, text, cursor_mode=None):
        return self._call('send_manual_agent_task', alias, text, cursor_mode)

    def multi_agent_handoff(self, project_id, notes=""):
        return self._call('multi_agent_handoff', project_id, notes)

    def transfer_cursor_cli_acp_session(self, alias, expected_session_id='', notes=''):
        return self._call('transfer_from_ui', alias, expected_session_id or None, notes)

    def rollback_cursor_cli_acp_session(self, alias, expected_session_id=''):
        return self._call('rollback_from_ui', alias, expected_session_id or None)

    def get_context_sessions(self, project_id=None):
        return self._call('get_context_sessions', project_id)

    def cursor_summary_history(self, project_id, alias, session_id):
        return self._call('cursor_summary_history', project_id, alias, session_id)

    def set_context_view_selection(self, project_id, selection):
        return self._call('set_context_view_selection', project_id, selection)

    def set_codex_budget(self, alias, seconds):
        return self._call('set_codex_budget', alias, seconds)

    def set_cursor_acp_budget(self, seconds):
        return self._call('set_cursor_acp_budget', seconds)

    def cursor_acp_model_catalog(self):
        return self._call('cursor_acp_model_catalog')

    def close_uncertain_inbox_event(self, event_id, response_id):
        return self._call('close_uncertain_inbox_event', event_id, response_id)

    def close_pending_inbox_event(self, event_id, response_id, reason):
        return self._call('close_pending_inbox_event', event_id, response_id, reason)

    def list_task_activity(self, alias='', task_id='', limit=50):
        return self._call('list_task_activity', alias, task_id, limit)

    def list_multi_agent_history(self, alias='', limit=30):
        return self._call('list_multi_agent_history', alias, limit)

    def confirm_manual_gpt_return(self, task_id, confirm=False):
        return self._call('confirm_manual_gpt_return', task_id, confirm)

    def copy_multi_agent_roster(self):
        return self._call('copy_multi_agent_roster')

    def set_answer_auto_copy(self, enabled):
        return self._call('set_answer_auto_copy', enabled)

    def select_transfer_source(self, source):
        return self._call('select_transfer_source', source)

    def get_auto_transfer_live_state(self):
        result=self._call('get_auto_transfer_live_state')
        if result.get('ok'):
            result['data']['connection_timing']=public_trace(getattr(self._service,'_connection_trace',None))
            view=getattr(self._service,'automatic_cursor_view',None)
            if callable(view):
                try:
                    extra=view()
                    if isinstance(extra, dict):
                        result['data'].update(extra)
                except Exception:
                    pass
        return result

    def get_connection_timing(self):
        return {'ok':True,'data':public_trace(getattr(self._service,'_connection_trace',None))}

    def connection_ui_ready(self, trace_id):
        trace=getattr(self._service,'_connection_trace',None)
        if trace and trace['id']==trace_id and trace['outcome']=='ready':
            trace.setdefault('ui_ready_seconds',time.monotonic()-trace['started'])
        return self.get_connection_timing()

    def copy_auto_transfer_diagnostics(self, ui_build=''):
        return self._call('copy_auto_transfer_diagnostics', ui_build)

    def get_capture_route(self, selector=''):
        return self._call('get_capture_route', selector)

    def disconnect_auto_transfer_live(self):
        return self._call('disconnect_auto_transfer_live')

    def set_auto_transfer_cursor_transport(self, mode):
        return self._call('set_auto_transfer_cursor_transport', mode)

    def prepare_acp_live_test(self):
        return self._call('prepare_acp_live_test')

    def start_acp_live_test(self, operation_id, consent=False):
        return self._call('start_acp_live_test', operation_id, consent)

    def stop_acp_live_test(self, operation_id):
        return self._call('stop_acp_live_test', operation_id)

    def prepare_acp_delivered_closure(self):
        return self._call('prepare_acp_delivered_closure')

    def confirm_acp_delivered_closure(self, preview_id, consent=False):
        return self._call('confirm_acp_delivered_closure', preview_id, consent)

    def cancel_acp_delivered_closure(self):
        return self._call('cancel_acp_delivered_closure')

    def initialize_acp_gpt_baseline(self, gpt_pin, confirm=False, recovery=None):
        return self._call('initialize_acp_gpt_baseline', gpt_pin, confirm, recovery)

    def start_auto_transfer_live(self, operation_id, consent, gpt_pin, cursor_pin):
        return self._call('start_auto_transfer_live',operation_id,consent,gpt_pin,cursor_pin)

    def start_acp_pair_live(self, operation_id, consent, gpt_pin, cursor_pin):
        reply=self._call('start_acp_pair_live',operation_id,consent,gpt_pin,cursor_pin)
        # Diagnostics only: preserve the original RPC reply, never authorize or
        # retry from this receipt. Polling must not erase the latest refusal.
        with self._service.lock:
            self._service._last_acp_consent_rpc=dict(preview_id=operation_id,ok=reply['ok'],
                error=dict(reply['error']) if reply.get('error') else None)
        return reply

    def authorize_next_cursor_task(self, gpt_pin, project, files, actions, seconds=600, consent=False):
        return self._call('authorize_next_cursor_task',gpt_pin,project,files,actions,seconds,consent)

    def cancel_next_cursor_task(self, operation_id):
        return self._call('cancel_next_cursor_task',operation_id)

    def stop_auto_transfer_live(self, operation_id):
        return self._call('stop_auto_transfer_live',operation_id)

    def cancel_acp_pair_preview(self, operation_id):
        return self._call('cancel_acp_pair_preview', operation_id)

    def stop_acp_pair_live(self, operation_id):
        return self._call('stop_acp_pair_live',operation_id)

    def prepare_auto_transfer_unsent(self):
        return self._call('prepare_auto_transfer_unsent')

    def prepare_acp_unsent(self, attempt_id):
        return self._call('prepare_acp_unsent',attempt_id)

    def finish_acp_unsent(self, attempt_id, preview_id, consent=False):
        return self._call('finish_acp_unsent',attempt_id,preview_id,consent)

    def finish_auto_transfer_unsent(self, preview_id, consent=False):
        return self._call('finish_auto_transfer_unsent',preview_id,consent)

    def cancel_auto_transfer_unsent(self):
        return self._call('cancel_auto_transfer_unsent')

    def prepare_analysis(self, input_file, selected_pin):
        return self._call('prepare_analysis', input_file, selected_pin)

    def get_analysis_state(self, refresh=False):
        return self._call('get_analysis_state', refresh)

    def request_analysis(self, preview_id, request_id, selected_pin, consent=False):
        return self._call('request_analysis', preview_id, request_id, selected_pin, consent)

    def stop_analysis(self, operation_id):
        return self._call('stop_analysis', operation_id)

    def get_analysis_result(self, operation_id):
        return self._call('get_analysis_result', operation_id)

    def choose_project_folder(self):
        try:
            if self._service.busy or self._on_choose_folder is None:
                raise ValueError('Выбор папки сейчас недоступен. Можно ввести путь вручную.')
            return {'ok':True,'data':{'path':self._on_choose_folder() or ''}}
        except Exception as exc:
            return {'ok':False,'error':{'message':str(exc)}}

    def choose_cli_project_folder(self):
        try:
            window = self._window_host.window if self._window_host else None
            if self._service.busy or window is None:
                raise ValueError('Выбор папки сейчас недоступен')
            import webview
            result = window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=False)
            return {'ok': True, 'data': {'path': result[0] if result else ''}}
        except Exception as exc:
            return {'ok': False, 'error': {'message': str(exc)}}

    def archive_project(self, project_id, archived=True):
        return self._call('archive_project', project_id, archived)

    def archive_task(self, task_id, archived=True):
        return self._call('archive_task', task_id, archived)

    def finish_checked_send(self, digest, confirm=False):
        return self._call('finish_checked_send', digest, confirm)

    def accept_task_result(self, task_id, confirm=False):
        return self._call('accept_task_result', task_id, confirm)

    def open_result_app(self, task_id, token):
        return self._call('open_result_app', task_id, token)

    def focus_task(self, task_id):
        return self._call('focus_task', task_id)

    def begin_task(self, project_id):
        return self._call('begin_task', project_id)

    def _call(self, method, *args, startup_log=None):
        try:
            return {'ok': True, 'data': getattr(self._service, method)(*args)}
        except Exception as exc:
            if startup_log is not None:
                startup_log(f'host.get_snapshot.error {type(exc).__name__}')
            return {'ok': False, 'error': {'code': 'REQUEST_BLOCKED', 'message': str(exc),
                                          'safe_next_action': 'Проверьте состояние задачи'}}

    def ui_ready(self):
        """Reveal the host window only; never authorizes or starts a task."""
        if self._startup_log is not None:
            self._startup_log('host.ui_ready.begin')
        try:
            if self._on_ui_ready:
                self._on_ui_ready()
            if self._startup_log is not None:
                self._startup_log('host.ui_ready.end')
            return {'ok': True, 'data': {}}
        except Exception as exc:
            if self._startup_log is not None:
                self._startup_log(f'host.ui_ready.error {type(exc).__name__}')
            return {'ok': False, 'error': {'code': 'WINDOW_NOT_READY', 'message': str(exc)}}

    def get_snapshot(self):
        startup_log = None
        if self._startup_log is not None:
            with self._startup_snapshot_lock:
                if not self._startup_snapshot_started:
                    self._startup_snapshot_started = True
                    startup_log = self._startup_log
        if startup_log is not None:
            startup_log('host.get_snapshot.begin')
        try:
            result = self._call('get_snapshot', startup_log=startup_log)
            if result.get('ok'):
                result['data']['mini_window_available'] = self._window_host is not None and not self._service.is_fixture
                result['data']['transfer_selector_request'] = self._window_host.selector_request if self._window_host else 0
                if startup_log is not None:
                    startup_log('host.get_snapshot.end')
        except Exception as exc:
            if startup_log is not None:
                startup_log(f'host.get_snapshot.error {type(exc).__name__}')
            raise
        return result

    def ensure_connection(self):
        return self._call('ensure_connection')

    def open_gpt_login(self):
        return self._call('open_gpt_login')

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

    def request_plan(self, preview_id, request_id, consent=False):
        return self._call('request_plan', preview_id, request_id, consent)

    def approve_plan(self, plan_id, operation_id, consent=False):
        return self._call('approve_plan', plan_id, operation_id, consent)

    def stop_task(self, operation_id):
        return self._call('stop_task', operation_id)

    def get_task(self, task_id):
        return self._call('get_task', task_id)

    def get_events(self, after_seq=0):
        return self._call('get_events', after_seq)

    def export_text(self, kind, task_id=None):
        return self._call('export_text', kind, task_id)
