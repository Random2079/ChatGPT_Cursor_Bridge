"""In-memory permission for ONE preview/project/pin. Never arms the process."""
from pathlib import Path
import threading
import time


class TaskAuthorization:
    """One in-memory grant. It is not stored and dies with this process."""

    def __init__(self, preview, preview_id, *, seconds=3600, source_origin='', binding_paths=()):
        self.project = str(Path(preview.project).resolve())
        self.work_copy = self.project
        self.source_origin = str(Path(source_origin).resolve()) if source_origin else ''
        if self.source_origin and self.source_origin == self.work_copy:
            raise RuntimeError('Разрешение нельзя выдать на оригинальный проект')
        self.pin = preview.chrome_session_id
        self.preview_id = preview_id
        self.content_hash = preview.content_hash
        self.goal = preview.goal
        self.test_cmd = preview.test_cmd
        self.allowed_paths = tuple(preview.allowed_paths)
        self.binding_paths = tuple(binding_paths)
        self.task_id = None
        self.deadline = time.monotonic() + min(3600, max(1, seconds))
        self.stage = 'planning'
        self.revoked = False
        self.planning_sends = 0
        self.lock = threading.RLock()

    def bind_task(self, task_id):
        with self.lock:
            if self.revoked or time.monotonic() >= self.deadline:
                raise RuntimeError('Разрешение задачи отозвано или истекло')
            if not isinstance(task_id, str) or not task_id:
                raise RuntimeError('Разрешение не привязано к задаче')
            if self.task_id is None:
                self.task_id = task_id
            elif self.task_id != task_id:
                raise RuntimeError('Разрешение выдано другой задаче')

    def require(self, action, *, project, pin=None, task_id=None, goal=None, test_cmd=None):
        with self.lock:
            if self.revoked or time.monotonic() >= self.deadline:
                raise RuntimeError('Разрешение задачи отозвано или истекло')
            resolved = str(Path(project).resolve())
            if self.source_origin and resolved == self.source_origin:
                raise RuntimeError('Оригинальный проект менять нельзя')
            if resolved != self.project or (pin and pin != self.pin):
                raise RuntimeError('Разрешение выдано другому проекту или чату')
            if task_id is not None and self.task_id is not None and task_id != self.task_id:
                raise RuntimeError('Разрешение выдано другой задаче')
            if goal is not None and goal != self.goal:
                raise RuntimeError('Цель изменилась. Нужно новое разрешение.')
            if test_cmd is not None and test_cmd != self.test_cmd:
                raise RuntimeError('Проверка изменилась. Нужно новое разрешение.')
            if action == 'execute' and self.stage != 'execution':
                raise RuntimeError('Сначала одобрите план: Cursor ещё не разрешён')
            if action == 'send' and self.stage != 'execution':
                if self.stage != 'planning' or self.planning_sends:
                    raise RuntimeError('Отправка плана уже использована; повтор запрещён')

    def consume_send(self, *, project, pin):
        with self.lock:
            self.require('send', project=project, pin=pin)
            if self.stage == 'planning':
                self.planning_sends += 1

    def pause_for_plan(self):
        with self.lock:
            self.require('status', project=self.project, pin=self.pin)
            self.stage = 'awaiting_plan'

    def approve_execution(self):
        with self.lock:
            self.require('status', project=self.project, pin=self.pin)
            if self.stage != 'awaiting_plan':
                raise RuntimeError('Нет плана, ожидающего одобрения')
            self.stage = 'execution'

    def revoke(self):
        with self.lock:
            self.revoked = True
        from bridge.host_send_gate import forget_live_grant
        forget_live_grant(self)


def infrastructure_ready(snapshot):
    return ((snapshot.get('cdp') or {}).get('cdp_ok') is True
                and snapshot.get('pin_open') is True
                and (snapshot.get('chat') or {}).get('authorized') is True
                and snapshot.get('cursor_available') is True
                and (snapshot.get('legacy_guard') or {}).get('ok') is True
                and not (snapshot.get('legacy_guard') or {}).get('blocked')
                and snapshot.get('backend_ok') is True)


def scoped_readiness(snapshot, authorization, *, project, pin):
    """Use the SAME infrastructure/guard checks, replace ONLY process ARM gate."""
    authorization.require('status', project=project, pin=pin)
    result = dict(snapshot)
    blockers = [b for b in snapshot.get('blockers', []) if b != 'live_send_disarmed']
    evidence = infrastructure_ready(snapshot)
    if not evidence and not blockers:
        blockers.append('readiness_unverified')
    blocked = any(b in blockers for b in ('legacy_sessions_blocked', 'r2_sessions_blocked'))
    result.update(live_send_armed=True, blockers=blockers,
                  ready=evidence and not blockers,
                  status='blocked' if blocked else 'not_ready' if blockers or not evidence else 'ready')
    return result
