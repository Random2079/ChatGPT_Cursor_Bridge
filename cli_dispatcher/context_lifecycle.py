"""Read-only project handoff and bounded, passive CLI observations."""

import json
import re
import sqlite3
from collections import OrderedDict
from contextlib import closing
from threading import RLock

_RESULT = frozenset({
    'sent', 'answered', 'running', 'refused', 'stopped', 'unavailable', 'error',
    'duplicate', 'uncertain', 'quarantined', 'abandoned', 'budget_exhausted', 'disarmed',
})
_HELD = frozenset({'held_draft', 'held_streaming', 'held_pin', 'held_busy'})
_RETURN = _HELD | frozenset({'pending', 'sending', 'sent', 'archived', 'cancelled',
                            'uncertain', 'not_attempted'})
_BLOCKED = _HELD | frozenset({'uncertain', 'quarantined', 'needs_user', 'abandoned', 'not_attempted'})
_ID = re.compile(r'[A-Za-z0-9_-]{1,80}')
_RETURN_LABELS = {
    'sent': 'доставка подтверждена', 'pending': 'ожидает отправки', 'sending': 'отправляется',
    'uncertain': 'доставка не подтверждена (uncertain)', 'not_attempted': 'отправка не выполнена',
    'archived': 'в архиве', 'cancelled': 'отменён',
    'held_draft': 'пауза из-за черновика', 'held_streaming': 'пауза до конца ответа',
    'held_pin': 'пауза из-за привязки', 'held_busy': 'чат занят',
}


def codex_usage(event):
    usage = event.get('usage')
    if event.get('type') != 'turn.completed' or not isinstance(usage, dict):
        return None
    values = {key: usage[key] for key in ('input_tokens', 'cached_input_tokens', 'output_tokens')
              if type(usage.get(key)) is int and 0 <= usage[key] <= 2**53 - 1}
    if values.get('cached_input_tokens', 0) > values.get('input_tokens', -1):
        values.pop('cached_input_tokens', None)
    return values or None


def acp_usage(update):
    used, size = update.get('used'), update.get('size')
    if (update.get('sessionUpdate') == 'usage_update' and type(used) is int
            and type(size) is int and 0 <= used <= size <= 2**53 - 1 and size > 0):
        return dict(used=used, size=size)
    return None


class UsageObservations:
    def __init__(self):
        self._data = OrderedDict()
        self._lock = RLock()

    def record(self, key, task_id, at, values):
        if not key[-1] or not task_id:
            return
        with self._lock:
            previous = self._data.get(key)
            if previous and (previous['task_id'] == task_id or previous['observed_at'] >= at):
                return
            self._data[key] = dict(task_id=task_id, observed_at=at, values=values)
            self._data.move_to_end(key)
            if len(self._data) > 128:
                self._data.popitem(last=False)

    def get(self, key):
        with self._lock:
            entry = self._data.get(key)
            return entry if entry and entry['values'] else None


def _owner(row):
    return tuple(row.get(key, '') for key in ('project_id', 'alias', 'chat_id'))


def _matches(row, owners, known):
    task_id = row.get('task_id')
    if not isinstance(task_id, str) or not _ID.fullmatch(task_id):
        return False
    if task_id in known:
        return True
    owner = _owner(row)
    if not all(isinstance(part, str) for part in owner):
        return False
    session = row.get('session_id')
    return owner in owners or (isinstance(session, str) and (*owner, session) in owners)


def read_result_rows(root, owners, known, project_ids, ambiguous):
    rows = []
    complete = True
    directories = {root / (re.sub(r'[^A-Za-z0-9_.-]+', '_', project)[:80] or 'project')
                   for project in project_ids if project not in ('.', '..')}
    for directory in directories:
        for path in directory.glob('*.json'):
            try:
                row = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(row, dict):
                    complete = False
                elif _matches(row, owners, known):
                    rows.append(dict(task_id=row['task_id'], status=row.get('status'),
                                     stored_at=row.get('stored_at'), return_intent_ns=row.get('return_intent_ns'),
                                     has_result=isinstance(row.get('text'), str) and bool(row['text'].strip())))
                elif all(isinstance(part, str) for part in _owner(row)) and _owner(row) in ambiguous:
                    complete = False
            except (OSError, ValueError):
                complete = False
    return rows, complete


def read_return_states(path, owners, known):
    states = {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        rows = data.get('items') if isinstance(data, dict) else None
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            return states, False
        for row in rows:
            status = row.get('status')
            if _matches(row, owners, known) and isinstance(status, str) and status in _RETURN:
                task_id = row['task_id']
                # Once a receipt exists, an old attempt must not mask it.
                if states.get(task_id) != 'sent':
                    states[task_id] = status
        return states, True
    except FileNotFoundError:
        return states, not path.parent.exists()
    except (OSError, ValueError):
        return states, False


def read_inbox_states(path, known, owners=()):
    states = {}
    if path is None or not path.is_file():
        return states, False
    complete = True
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=0.15)) as db:
            rows = db.execute("SELECT state, result FROM events WHERE state IN ('pending', 'uncertain')")
            for state, raw in rows:
                try:
                    row = json.loads(raw)
                except (TypeError, ValueError):
                    complete = False
                    continue
                if isinstance(row, dict) and _matches(dict(
                        task_id=row.get('route_task_id'), project_id=row.get('project_id'),
                        alias=row.get('target'), chat_id=row.get('chat_id')), owners, known):
                    task_id = row['route_task_id']
                    if states.get(task_id) != 'uncertain':
                        states[task_id] = state
    except (OSError, sqlite3.Error):
        complete = False
    return states, complete


def build_handoff(project_rows, lane, result_rows, inbox, returns, *, incomplete, accepted_id=None):
    from cli_dispatcher.project_loop_store import NONTERMINAL_STATES

    returns = dict(returns)
    work = {row['id']: row['state'] for row in project_rows
            if row['state'] in NONTERMINAL_STATES or row['state'] == 'needs_user'}
    work.update(lane)
    outcomes = {}
    confirmed = []
    for row in result_rows:
        task_id, status = row['task_id'], row.get('status')
        if not isinstance(status, str) or status not in _RESULT:
            incomplete = True
            continue
        outcomes[task_id] = status
        if status in ('sent', 'answered') and row.get('has_result'):
            confirmed.append((row.get('stored_at'), task_id, status))
        elif status == 'sent' and not row.get('has_result') and task_id not in returns:
            work.setdefault(task_id, 'awaiting_answer')
        if task_id not in returns and row.get('return_intent_ns'):
            returns[task_id] = 'pending'
    confirmed.extend((row.get('updated_at'), row['id'], row['state'])
                     for row in project_rows if row['state'] in ('complete', 'done'))
    incomplete = incomplete or any(
        outcomes.get(task_id) in ('sent', 'answered') for task_id in lane)
    open_ids = sorted(set(work) | set(inbox) |
                      {key for key, state in outcomes.items() if state in _BLOCKED or state == 'running'} |
                      {key for key, state in returns.items() if state in _BLOCKED
                       or state in ('pending', 'sending')})
    latest = max(confirmed, key=lambda row: row[0] if type(row[0]) in (int, float) else 0,
                 default=None)
    lines = ['Локальная сводка проекта',
             'Полнота: ' + ('неполная или несогласованная' if incomplete else 'по доступным записям'),
             'Последний подтверждённый итог: ' + (f'{latest[1]} · результат сохранён' if latest else 'неизвестно'),
             f'Незавершённые работы: {len(open_ids)}']
    if latest and latest[1] in returns:
        lines.append(f'Возврат последнего итога: {_RETURN_LABELS[returns[latest[1]]]}')
    if accepted_id and any(row['id'] == accepted_id for row in project_rows):
        lines.append(f'Принятая основа следующих задач: {accepted_id}')
    blocked = {task_id for source in (work, outcomes, inbox, returns)
               for task_id, state in source.items() if state in _BLOCKED}
    for task_id in sorted(open_ids, key=lambda value: (value not in blocked, value)):
        labels = [f'{name}: {source[task_id]}' for name, source in (
            ('работа', work), ('итог', outcomes), ('вход', inbox)) if task_id in source]
        if task_id in returns:
            labels.append(f'возврат: {_RETURN_LABELS[returns[task_id]]}')
        line = f'{task_id} · ' + ', '.join(labels)
        if sum(len(item) + 1 for item in lines) + len(line) > 1900:
            lines.append('Остальные ID доступны в полном списке.')
            break
        lines.append(line)
    return dict(handoff='\n'.join(lines), unfinished_ids=open_ids, incomplete=incomplete)


def account_quota(cache):
    if cache is None:
        return None
    snapshot = cache.view()
    windows = {}
    for row in snapshot.get('windows', ()):
        period, value = row.get('period'), row.get('remaining_percent')
        if period in ('primary', 'secondary', 'auto', 'api') and type(value) in (int, float) and 0 <= value <= 100:
            windows[period] = value
    total = snapshot.get('total_remaining_percent')
    if type(total) in (int, float) and 0 <= total <= 100:
        windows['total'] = total
    if not windows:
        return None
    return dict(windows=windows, observed_at=snapshot.get('updated_at'), stale=bool(snapshot.get('stale')))
