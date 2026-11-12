"""Tk-independent application boundary. Runs the EXISTING ProjectLoopRunner."""
from __future__ import annotations
import hashlib
import json
import re
import threading
import time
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
from cli_dispatcher.result_launch import ResultApps
from cli_dispatcher.task_authorization import TaskAuthorization, scoped_readiness, infrastructure_ready
from cli_dispatcher.task_plan import host_plan_verdict, scope_key, validate_plan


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


class DesktopService:
    def __init__(self, data_dir: Path, projects: list[Path], provider_factory, test_cmd: str,
                 *, prepare=prepare_project, runner_factory=ProjectLoopRunner,
                 chrome_session_id: str | None = None, sandbox_root: Path | None = None,
                 is_fixture: bool = True, allowed_paths: list[str] | None = None,
                 readiness_probe=None, readiness_guard=None, default_goal: str | None = None,
                 supports_task_permissions=False):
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
        self.result_apps = ResultApps(data_dir)
        self.projects = {hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:16]: p.resolve()
                         for p in projects}
        for p in self.projects.values():
            self._guard_project_path(p)
            self.catalog.add_extra(str(p), select=False)
        if self.catalog.selected not in [str(p) for p in self.projects.values()] and projects:
            self.catalog.set_selected(str(projects[0].resolve()))
        self.busy = False
        self.stopping = False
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
            matches = [(k,p) for k,p in self.projects.items()
                       if self._logical_id(k,p) == project_id]
            if matches:
                project_id = next((k for k,p in matches if str(p)==self.catalog.selected), matches[0][0])
        if project_id not in self.projects:
            raise ValueError('Неизвестный проект')
        p = self.projects[project_id]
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
            self.catalog.set_selected(str(self._project(project_id)))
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

    def get_task(self, task_id):
        rec = self.store.get(task_id)
        if not rec:
            raise ValueError('Неизвестная задача')
        public = rec.to_public_dict()
        public['title'] = rec.title or task_title(rec.goal)
        public['result_app'] = self._result_app_status(rec)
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
                message=self.message, operation_id=self.operation, task_id=self.current_task,
                selected=selected_id,
                selected_meta=selected_row,
                projects=project_rows,
                preview=preview, tasks=[dict(id=r.id, title=r.title or task_title(r.goal), goal=r.goal, state=r.state, project=r.project, project_id=self._origin(r.project), archived=r.archived)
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
    """Only this facade is exposed to JavaScript, never service internals."""
    def __init__(self, service, on_ui_ready=None, on_choose_folder=None):
        self._service = service
        self._on_ui_ready = on_ui_ready
        self._on_choose_folder = on_choose_folder

    def choose_project_folder(self):
        try:
            if self._service.busy or self._on_choose_folder is None:
                raise ValueError('Выбор папки сейчас недоступен. Можно ввести путь вручную.')
            return {'ok':True,'data':{'path':self._on_choose_folder() or ''}}
        except Exception as exc:
            return {'ok':False,'error':{'message':str(exc)}}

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
