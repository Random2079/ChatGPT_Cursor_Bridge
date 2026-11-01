"""In-memory permission for ONE preview/project/pin. Never arms the process."""
from pathlib import Path
import threading
import time


class TaskAuthorization:
    def __init__(self, preview, preview_id, *, seconds=3600):
        self.project = str(Path(preview.project).resolve())
        self.pin = preview.chrome_session_id
        self.preview_id = preview_id
        self.content_hash = preview.content_hash
        self.test_cmd = preview.test_cmd
        self.allowed_paths = tuple(preview.allowed_paths)
        self.deadline = time.monotonic() + min(3600, max(1, seconds))
        self.stage = 'planning'
        self.revoked = False
        self.planning_sends = 0
        self.lock = threading.RLock()

    def require(self, action, *, project, pin=None):
        with self.lock:
            if self.revoked or time.monotonic() >= self.deadline:
                raise RuntimeError('Разрешение задачи отозвано или истекло')
            if str(Path(project).resolve()) != self.project or (pin and pin != self.pin):
                raise RuntimeError('Разрешение выдано другому проекту или чату')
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
