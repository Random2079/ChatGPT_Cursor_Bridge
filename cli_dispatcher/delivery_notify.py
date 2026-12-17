"""Windows notifications for finished execution and confirmed or failed delivery."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import threading
from collections import OrderedDict, deque
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

MODES = ('all', 'important', 'off')
DEFAULT_MODE = 'important'
STATE_FILE = 'notifications.json'

_PS = """$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon=New-Object System.Windows.Forms.NotifyIcon
try {
 $icon.Icon=[System.Drawing.SystemIcons]::Information
 $icon.Text='Bridge'
 $script:shownAt=$null
 $icon.add_BalloonTipShown({ $script:shownAt=[DateTime]::UtcNow })
 $icon.Visible=$true
 $icon.ShowBalloonTip(5000,'Bridge','TITLE',[System.Windows.Forms.ToolTipIcon]::Info)
 $until=[DateTime]::UtcNow.AddSeconds(5)
 while((-not $script:shownAt) -and ([DateTime]::UtcNow -lt $until)){
  [System.Windows.Forms.Application]::DoEvents();Start-Sleep -Milliseconds 80
 }
 if($script:shownAt){
  [Console]::WriteLine('BRIDGE_BALLOON_SHOWN')
  $until=$script:shownAt.AddSeconds(4)
  while([DateTime]::UtcNow -lt $until){[System.Windows.Forms.Application]::DoEvents();Start-Sleep -Milliseconds 80}
 }
} finally {$icon.Dispose()}
"""


def load_important_aliases(root: Path | str | None) -> set[str]:
    """Retained for config compatibility; importance is decided by EVENT TYPE, not alias."""
    if not root:
        return set()
    path = Path(root) / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return set()
    listed = data.get('important_aliases') or []
    return {str(item).casefold() for item in listed if isinstance(item, str)}


# Which delivery outcomes deserve the owner's attention. This is a property of WHAT
# HAPPENED, not of which executor produced it.
IMPORTANT_EVENTS = frozenset({'uncertain', 'error', 'refused', 'failed', 'blocked',
                              'manual_delivery_unconfirmed', 'gpt_binding_changed',
                              'task_failed', 'task_uncertain', 'delivery_failed', 'delivery_uncertain'})


def is_important_event(event: str) -> bool:
    return str(event or '').casefold() in IMPORTANT_EVENTS


def save_important_aliases(root: Path | str, aliases: list[str]) -> list[str]:
    path = Path(root) / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data['important_aliases'] = [str(a) for a in aliases if str(a).strip()]
    if data.get('mode') not in MODES:
        data['mode'] = DEFAULT_MODE
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return data['important_aliases']


def is_important(root: Path | str | None, alias: str) -> bool:
    """Deprecated: alias is not a measure of importance. Kept for old callers/tests."""
    return str(alias or '').casefold() in load_important_aliases(root)


def load_mode(root: Path | str | None) -> str:
    """Read the configured mode. Unreadable state must not enable notifications."""
    if not root:
        return DEFAULT_MODE
    path = Path(root) / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return DEFAULT_MODE
    mode = data.get('mode') if isinstance(data, dict) else None
    return mode if mode in MODES else DEFAULT_MODE


def save_mode(root: Path | str, mode: str) -> str:
    if mode not in MODES:
        raise ValueError('unknown_notification_mode')
    path = Path(root) / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data['mode'] = mode
    write_state(path, json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return mode


def should_notify(mode: str, *, important: bool = False, intermediate: bool = False) -> bool:
    """Pure decision — the single place that encodes the policy."""
    if mode == 'off':
        return False
    # Auto-mode interim replies are noise: the final answer is what matters.
    if intermediate:
        return False
    if mode == 'all':
        return True
    if mode == 'important':
        return bool(important)
    return False


def _titles(alias: str = '', important: bool = False, event: str = '') -> str:
    who = f' ({alias})' if alias else ''
    titles = {
        'task_completed': 'Задача завершена',
        'task_failed': 'Выполнение задачи завершилось с ошибкой',
        'task_uncertain': 'Завершение задачи не подтверждено',
        'delivery_failed': 'Ответ не доставлен в ChatGPT',
        'delivery_uncertain': 'Доставка ответа в ChatGPT не подтверждена',
    }
    if event in titles:
        return titles[event] + who
    if important:
        return f'Требует внимания: {event or "сбой"}{who}'
    return f'Ответ доставлен в ChatGPT{who}'


class NotificationNotShown(RuntimeError):
    pass


def notify(title: str, *, timeout: float = 20.0) -> None:
    """Wait for Windows to report the balloon shown, with its standard system sound."""
    if os.name != 'nt':
        raise RuntimeError('notifications_require_windows')
    # Integration tests build DesktopService(is_fixture=False) and would otherwise
    # pop real owner balloons (e.g. delivery_failed / CursorCLI during pytest).
    if os.environ.get('PYTEST_CURRENT_TEST'):
        return
    script = _PS.replace('TITLE', str(title)[:120].replace("'", "''"))
    encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    result = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden',
         '-EncodedCommand', encoded],
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError('notification_failed: ' + result.stderr.decode(errors='replace')[-300:])
    if b'BRIDGE_BALLOON_SHOWN' not in result.stdout.splitlines():
        raise NotificationNotShown('windows_balloon_not_shown')


def test_notification() -> dict:
    try:
        notify('Проверка уведомлений Bridge')
    except NotificationNotShown:
        return dict(status='unconfirmed',
                    message='Windows не подтвердила показ. Проверьте системные уведомления и режим «Не беспокоить».')
    except Exception as exc:
        return dict(status='error', message='Не удалось показать уведомление Windows.', error=type(exc).__name__)
    return dict(status='shown', message='Windows подтвердила показ тестового уведомления.')


def on_answer_delivered(root: Path | str | None, *, alias: str = '', event: str = 'sent',
                        intermediate: bool = False) -> dict:
    """Called after a delivery event. Importance comes from the EVENT, never the alias."""
    mode = load_mode(root)
    important = is_important_event(event)
    if not should_notify(mode, important=important, intermediate=intermediate):
        return dict(status='skipped', mode=mode, important=important)
    try:
        notify(_titles(alias, important, event))
        return dict(status='submitted', mode=mode, important=important)
    except Exception as exc:  # noqa: BLE001 - notification must not break delivery
        return dict(status='error', mode=mode, important=important, error=type(exc).__name__)


class NotificationDispatcher:
    """Serialize Shell calls in a short-lived worker, isolated from executor and relay locks."""

    def __init__(self, root, *, report=None):
        self.root = root
        self.report = report
        self._lock = threading.Lock()
        self._pending = deque()
        self._seen = OrderedDict()
        self._running = False

    def task(self, report):
        task = report.get('task') or {}
        status = task.get('status') or report.get('result')
        if report.get('intermediate') or task.get('intermediate'):
            return
        if status in ('completed', 'answered') or (status == 'sent' and (report.get('answer') or task.get('text'))):
            event = 'task_completed'
        elif status in ('uncertain', 'unconfirmed'):
            event = 'task_uncertain'
        elif status in ('error', 'failed', 'refused', 'unavailable', 'budget_exhausted'):
            event = 'task_failed'
        else:
            return
        self._submit(event, task.get('task_id'), task.get('alias'))

    def delivery(self, status, item):
        events = {'sent': 'delivered', 'uncertain': 'delivery_uncertain',
                  'not_attempted': 'delivery_failed', 'failed': 'delivery_failed', 'refused': 'delivery_failed'}
        event = events.get(status)
        if event and not item.get('intermediate'):
            self._submit(event, item.get('item_id'), item.get('alias'),
                         stage='delivery_problem' if status != 'sent' else event, task_id=item.get('task_id'))

    def _submit(self, event, key, alias, *, stage=None, task_id=None):
        if not key:
            return
        with self._lock:
            identity = (stage or event, key)
            if identity in self._seen:
                return
            self._seen[identity] = None
            if len(self._seen) > 1024:
                self._seen.popitem(last=False)
            self._pending.append((event, task_id or key, str(alias or '')))
            if not self._running:
                self._running = True
                threading.Thread(target=self._drain, daemon=True, name='bridge-notifications').start()

    def _drain(self):
        while True:
            with self._lock:
                if not self._pending:
                    self._running = False
                    return
                event, key, alias = self._pending.popleft()
            try:
                result = on_answer_delivered(self.root, alias=alias, event=event)
                if self.report:
                    self.report(event, key, result)
            except Exception:
                continue  # Diagnostics must not interrupt subsequent notifications.
