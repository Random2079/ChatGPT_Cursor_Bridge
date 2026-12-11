"""Unified per-task executor activity stream (Codex JSONL + Cursor ACP updates).

Records existing protocol events only — no extra model calls. Caps retention and
redacts obvious secrets so the Tasks page can poll per-alias activity safely.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from cli_dispatcher.activity_protocol import acp_update_activity
from cli_dispatcher.cli_events import CliEvent
from cli_dispatcher.atomic_state import write_state

DEFAULT_MAX_EVENTS_PER_TASK = 200
DEFAULT_MAX_TASKS = 100
DEFAULT_MAX_DETAIL = 240
DEFAULT_MAX_SUMMARY = 160
_ACTIVE_STATES = {'pending', 'in_progress'}
_TERMINAL_STATES = {'completed', 'failed', 'declined', 'cancelled', 'interrupted', 'unconfirmed'}

_SECRET_SUBS = (
    (re.compile(r'(?i)\b([A-Za-z_][A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD))\s*[=:]\s*\S+'),
     r'\1=[redacted]'),
    (re.compile(r'(?i)\b(authorization:\s*bearer)\s+\S+'), r'\1 [redacted]'),
    (re.compile(r'(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*'), 'Bearer [redacted]'),
    (re.compile(r'(?i)\bsk-[A-Za-z0-9]{8,}'), 'sk-[redacted]'),
    (re.compile(r'(?i)\b(token|password)\s*[=:]\s*\S+'), r'\1=[redacted]'),
)


def redact_secrets(text: str) -> str:
    value = str(text or '')
    if not value:
        return ''
    for pattern, repl in _SECRET_SUBS:
        value = pattern.sub(repl, value)
    return value


def _short(text: str, limit: int) -> str:
    cleaned = ' '.join(str(text or '').split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 1)] + '…'


def _looks_like_test(command: str) -> bool:
    text = (command or '').casefold()
    needles = (
        'pytest', 'py.test', 'unittest', 'npm test', 'npm run test', 'npx jest',
        'vitest', 'cargo test', 'go test', 'pytest.exe', 'node --test',
    )
    return any(token in text for token in needles)


def activity_from_cli_event(event: CliEvent) -> dict[str, str] | None:
    """Map a normalized CliEvent into a Tasks-page activity row (or None to skip)."""
    kind = (event.kind or '').strip()
    summary = event.summary or ''
    detail = event.detail or ''
    joined = f'{summary} {detail}'.casefold()

    if kind == 'error':
        return dict(kind='error', summary=summary or 'error', detail=detail)
    if kind == 'message':
        return dict(kind='message', summary=summary or 'message', detail=detail)
    if kind != 'tool':
        return None

    if 'command_execution' in summary:
        mapped = 'test' if _looks_like_test(detail) else 'command'
        return dict(kind=mapped, summary=summary, detail=detail)
    if 'file_change' in summary:
        return dict(kind='file_write', summary=summary, detail=detail)

    name = detail.casefold() or summary.casefold()
    if any(token in name for token in ('read_file', 'readfile', 'read_text', 'read ')):
        return dict(kind='file_read', summary=summary or 'read', detail=detail)
    if name in ('read',) or name.endswith(' read') or summary.casefold().startswith('read'):
        return dict(kind='file_read', summary=summary or 'read', detail=detail)
    if any(token in name for token in (
            'write', 'edit', 'apply_patch', 'search_replace', 'strreplace', 'create_file')):
        return dict(kind='file_write', summary=summary or 'write', detail=detail)
    if any(token in name for token in ('shell', 'bash', 'powershell', 'cmd', 'terminal', 'run_terminal_cmd')):
        mapped = 'test' if _looks_like_test(detail) or _looks_like_test(summary) else 'command'
        return dict(kind=mapped, summary=summary or 'command', detail=detail)
    if 'mcp_tool_call' in summary or 'web_search' in summary or 'tool_call' in summary:
        return dict(kind='command', summary=summary, detail=detail)
    if 'error' in joined or 'fail' in joined:
        return dict(kind='error', summary=summary or 'tool error', detail=detail)
    return dict(kind='command', summary=summary or 'tool', detail=detail)


def activity_from_acp_update(update: dict[str, Any]) -> dict[str, str] | None:
    """Map an ACP session/update tool payload into an activity row."""
    if not isinstance(update, dict):
        return None
    session_update = str(update.get('sessionUpdate') or '')
    if session_update == 'agent_message_chunk':
        text = ((update.get('content') or {}).get('text') if isinstance(update.get('content'), dict) else '') or ''
        text = str(text)
        if not text.strip():
            return None
        return dict(kind='message', summary='assistant message', detail=text)

    if session_update not in ('tool_call', 'tool_call_update'):
        return None

    title = str(update.get('title') or '')
    tool_kind = str(update.get('kind') or '').casefold()
    raw = update.get('rawInput') if isinstance(update.get('rawInput'), dict) else {}
    locations = update.get('locations') if isinstance(update.get('locations'), list) else []
    path = ''
    if isinstance(raw.get('path'), str):
        path = raw['path']
    elif locations:
        first = locations[0]
        if isinstance(first, dict) and isinstance(first.get('path'), str):
            path = first['path']
    command = ''
    for key in ('command', 'cmd', 'script'):
        if isinstance(raw.get(key), str) and raw[key].strip():
            command = raw[key]
            break
    status = str(update.get('status') or '')
    prefix = 'update' if session_update == 'tool_call_update' else 'start'
    if status:
        prefix = status

    if tool_kind in ('read', 'read_file', 'readfile') or title.casefold().startswith('read'):
        return dict(kind='file_read', summary=f'{prefix} {title or "read"}'.strip(),
                    detail=path or title)
    if tool_kind in ('edit', 'write', 'write_file', 'create') or any(
            token in title.casefold() for token in ('edit', 'write', 'create file', 'apply')):
        return dict(kind='file_write', summary=f'{prefix} {title or "write"}'.strip(),
                    detail=path or title)
    if tool_kind in ('execute', 'shell', 'terminal', 'command') or any(
            token in title.casefold() for token in ('shell', 'bash', 'terminal', 'command')):
        detail = command or path or title
        mapped = 'test' if _looks_like_test(detail) else 'command'
        return dict(kind=mapped, summary=f'{prefix} {title or mapped}'.strip(), detail=detail)
    if tool_kind in ('error',) or status.casefold() in ('failed', 'error'):
        return dict(kind='error', summary=f'{prefix} {title or "tool"}'.strip(),
                    detail=command or path or title)
    detail = command or path or title
    if _looks_like_test(detail):
        return dict(kind='test', summary=f'{prefix} {title or "test"}'.strip(), detail=detail)
    return dict(kind='command', summary=f'{prefix} {title or "tool"}'.strip(), detail=detail)


def _activity_view(row: dict) -> dict | None:
    """Keep the original display fields as a read projection of structured rows."""
    protocol = row.get('protocol')
    if not protocol:
        return dict(row)
    kind = row.get('type')
    if not isinstance(kind, str) or not kind:
        return None
    if kind == 'plan':
        steps = row.get('steps')
        return dict(row, kind='plan', summary='План', detail='',
                    steps=steps if isinstance(steps, list) else [])
    if kind in ('message', 'reasoning_summary', 'error'):
        text = row.get('text')
        if not isinstance(text, str) or not text.strip():
            return None
        labels = {'message': 'Сообщение агента', 'reasoning_summary': 'Сводка агента', 'error': 'Ошибка'}
        return dict(row, kind=kind, summary=labels[kind], detail=text)
    title = row.get('title', '')
    path = ', '.join(row.get('paths', []))
    command = row.get('command', '')
    if protocol == 'cursor_acp':
        fields = activity_from_acp_update(dict(
            sessionUpdate='tool_call_update', title=title, kind=row.get('kind'),
            rawInput=dict(path=path, command=command), status=row.get('state')))
        return dict(row, **dict(fields, summary=title or {
            'file_read': 'Чтение файла', 'file_write': 'Изменение файла', 'test': 'Тесты',
            'error': 'Ошибка инструмента',
        }.get(fields['kind'], 'Операция агента')))
    source_kind = {'command_execution': 'test' if _looks_like_test(command) else 'command',
                   'file_change': 'file_write'}.get(kind, 'command')
    label = {'test': 'Тесты', 'command': 'Команда', 'file_write': 'Изменение файлов'}[source_kind]
    detail = command or path or row.get('query') or row.get('tool') or ''
    if 'exit_code' in row:
        detail = f"exit={row['exit_code']} {detail}".rstrip()
    return dict(row, kind=source_kind, summary=label, detail=detail)


class TaskActivityStore:
    """Bounded durable activity log keyed by task_id, filterable by alias."""

    def __init__(self, root: Path, *, max_events_per_task: int = DEFAULT_MAX_EVENTS_PER_TASK,
                 max_tasks: int = DEFAULT_MAX_TASKS, max_detail: int = DEFAULT_MAX_DETAIL,
                 max_summary: int = DEFAULT_MAX_SUMMARY):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.tasks_dir = self.root / 'tasks'
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / 'index.json'
        self.max_events_per_task = max(1, int(max_events_per_task))
        self.max_tasks = max(1, int(max_tasks))
        self.max_detail = max(40, int(max_detail))
        self.max_summary = max(40, int(max_summary))
        self._lock = threading.RLock()
        self._order: list[str] = []
        self._meta: dict[str, dict] = {}
        self._cache: dict[str, list[dict]] = {}
        self._load_index()

    def _load_index(self) -> None:
        try:
            data = json.loads(self.index_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        order = data.get('order') if isinstance(data, dict) else None
        meta = data.get('meta') if isinstance(data, dict) else None
        if isinstance(order, list):
            self._order = [str(item) for item in order if isinstance(item, str)]
        if isinstance(meta, dict):
            self._meta = {
                str(key): value for key, value in meta.items()
                if isinstance(key, str) and isinstance(value, dict)
            }

    def _save_index(self) -> None:
        write_state(self.index_path, json.dumps(
            dict(order=list(self._order), meta=dict(self._meta)),
            ensure_ascii=False))

    def _task_path(self, task_id: str) -> Path:
        safe = re.sub(r'[^A-Za-z0-9._-]+', '_', task_id)[:120] or 'task'
        return self.tasks_dir / f'{safe}.json'

    def _load_task(self, task_id: str) -> list[dict]:
        if task_id in self._cache:
            return self._cache[task_id]
        path = self._task_path(task_id)
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            items = data.get('items') if isinstance(data, dict) else None
            rows = [row for row in items if isinstance(row, dict)] if isinstance(items, list) else []
        except (OSError, ValueError):
            rows = []
        self._cache[task_id] = rows
        return rows

    def _persist_task(self, task_id: str, rows: list[dict]) -> None:
        self._cache[task_id] = rows
        write_state(self._task_path(task_id), json.dumps(
            dict(task_id=task_id, items=rows), ensure_ascii=False))

    def _touch(self, task_id: str, alias: str) -> None:
        if task_id in self._order:
            self._order.remove(task_id)
        self._order.append(task_id)
        self._meta[task_id] = dict(alias=alias, updated_at_ms=int(time.time() * 1000))
        self._trim_tasks(protect={task_id})

    def _trim_tasks(self, *, protect: set[str]) -> None:
        while len(self._order) > self.max_tasks:
            old = next((candidate for candidate in self._order if candidate not in protect
                        and not any(row.get('state') in _ACTIVE_STATES for row in self._load_task(candidate))), None)
            if old is None:
                break
            try:
                self._task_path(old).unlink(missing_ok=True)
            except OSError:
                break
            self._order.remove(old)
            self._meta.pop(old, None)
            self._cache.pop(old, None)

    def recover_interrupted(self, *, live_task_ids: set[str]) -> None:
        """Recover activity after the owner has acquired the Bridge instance lock."""
        now = int(time.time() * 1000)
        with self._lock:
            for task_id in self._order:
                if task_id in live_task_ids:
                    continue
                rows = self._load_task(task_id)
                recovered = [dict(row, state='unconfirmed', closed_by='restart', closed_at_ms=now)
                             if row.get('state') in _ACTIVE_STATES else row for row in rows]
                if recovered != rows:
                    self._persist_task(task_id, self._trim_rows(recovered))
            self._trim_tasks(protect=live_task_ids)
            self._save_index()

    def record(self, *, task_id: str, alias: str, kind: str, summary: str,
               detail: str = '', at_ms: int | None = None, provider: str = '') -> dict | None:
        task_id = str(task_id or '').strip()
        alias = str(alias or '').strip()
        kind = str(kind or '').strip()
        if not task_id or not alias or not kind:
            return None
        event = dict(
            task_id=task_id,
            alias=alias,
            kind=kind,
            summary=redact_secrets(_short(summary, self.max_summary)),
            detail=redact_secrets(_short(detail, self.max_detail)),
            at_ms=int(at_ms if at_ms is not None else time.time() * 1000),
            provider=str(provider or ''),
        )
        with self._lock:
            rows = list(self._load_task(task_id))
            if not self._open_scope(task_id, alias, rows):
                return None
            rows.append(event)
            self._commit(task_id, alias, rows)
        return event

    def _commit(self, task_id: str, alias: str, rows: list[dict]) -> None:
        self._persist_task(task_id, self._trim_rows(rows))
        self._touch(task_id, alias)
        self._save_index()

    def _trim_rows(self, rows: list[dict]) -> list[dict]:
        # Pin in-flight operations, current plans and execution outcomes separately
        # from the rolling history so bursts cannot hide an operation still running.
        recent = [i for i, row in enumerate(rows)
                  if row.get('state') not in _ACTIVE_STATES and row.get('type') not in ('plan', 'execution')]
        drop = set(recent[:-self.max_events_per_task])
        return [row for i, row in enumerate(rows) if i not in drop]

    def _safe_fields(self, value):
        if isinstance(value, dict):
            return {key: self._safe_fields(data) for key, data in value.items()}
        if isinstance(value, list):
            return [self._safe_fields(data) for data in value]
        if isinstance(value, str):
            return redact_secrets(value)[:self.max_detail]
        return value

    def _record_structured(self, task_id, alias, provider, event):
        if not task_id or not alias:
            return None
        with self._lock:
            rows = list(self._load_task(task_id))
            if not self._open_scope(task_id, alias, rows):
                return None
            fields = self._safe_fields({key: value for key, value in event.items() if key != 'operation_id'})
            operation_id = event.get('operation_id')
            keyed = operation_id is not None or event['type'] == 'plan'
            previous_index = next((index for index, row in enumerate(rows)
                                   if keyed and row.get('protocol') == event['protocol']
                                   and row['alias'] == alias and row.get('provider') == provider
                                   and row.get('type') == event['type']
                                   and row.get('operation_id') == operation_id), None)
            now = int(time.time() * 1000)
            if previous_index is not None:
                previous = rows[previous_index]
                if previous.get('state') in _TERMINAL_STATES and fields.get('state') != previous.get('state'):
                    fields = {key: value for key, value in fields.items() if key not in previous}
                elif previous.get('state') == 'in_progress' and fields.get('state') == 'pending':
                    fields.pop('state')
                if all(previous.get(key) == value for key, value in fields.items()):
                    return None
                updated = dict(previous, **fields)
                if event['type'] == 'plan':
                    previous_steps = previous.get('steps')
                    steps = fields.get('steps')
                    if isinstance(previous_steps, list) and isinstance(steps, list) and steps != previous_steps:
                        revision = dict(at_ms=previous['at_ms'], steps=previous_steps)
                        updated['revisions'] = (previous.get('revisions', []) + [revision])[-16:]
                del rows[previous_index]
            else:
                updated = dict(fields, task_id=task_id, alias=alias, provider=provider, first_at_ms=now)
                if operation_id is not None:
                    updated['operation_id'] = operation_id
            if 'state' in fields and (previous_index is None or fields['state'] != previous.get('state')):
                transition = dict(state=fields['state'], at_ms=now)
                updated['transitions'] = [*updated.get('transitions', []), transition]
            updated['at_ms'] = now
            rows.append(updated)
            self._commit(task_id, alias, rows)
            return _activity_view(updated)

    def _open_scope(self, task_id, alias, rows):
        owner = self._meta.get(task_id, {}).get('alias')
        return (not owner or owner == alias) and not any(row.get('type') == 'execution' for row in rows)

    def finish_execution(self, task_id: str, alias: str, status: str) -> None:
        """Close the activity scope on the executor outcome, independently of GPT delivery."""
        with self._lock:
            rows = list(self._load_task(task_id))
            if not self._open_scope(task_id, alias, rows):
                return
            now = int(time.time() * 1000)
            state = 'cancelled' if status == 'stopped' else 'unconfirmed'
            rows = [dict(row, state=state, closed_by='execution', closed_at_ms=now)
                    if row['alias'] == alias and row.get('state') in _ACTIVE_STATES else row for row in rows]
            rows.append(dict(protocol='bridge', type='execution', task_id=task_id, alias=alias,
                             status=status, at_ms=now))
            self._commit(task_id, alias, rows)

    def record_cli(self, task_id: str, alias: str, event: CliEvent) -> dict | None:
        if event.activity is not None:
            return self._record_structured(task_id, alias, event.provider, event.activity)
        mapped = activity_from_cli_event(event)
        if not mapped:
            return None
        return self.record(
            task_id=task_id, alias=alias, kind=mapped['kind'], summary=mapped['summary'],
            detail=mapped.get('detail', ''), provider=event.provider or '')

    def record_acp(self, task_id: str, alias: str, update: dict[str, Any], *,
                   provider: str = 'CursorACP') -> dict | None:
        event = acp_update_activity(update)
        return self._record_structured(task_id, alias, provider, event) if event else None

    def list(self, *, alias: str = '', task_id: str = '', limit: int = 50) -> dict:
        alias = str(alias or '').strip()
        task_id = str(task_id or '').strip()
        limit = max(1, min(int(limit or 50), 500))
        with self._lock:
            if task_id:
                candidates = [task_id] if task_id in self._order or self._task_path(task_id).is_file() else []
            else:
                candidates = list(self._order)
            items: list[dict] = []
            active_operations: list[dict] = []
            plans: list[dict] = []
            executions: dict[str, dict] = {}
            matched_tasks = 0
            for current in candidates:
                meta = self._meta.get(current) or {}
                if alias and meta.get('alias') and meta.get('alias') != alias:
                    continue
                rows = self._load_task(current)
                matched = False
                for row in rows:
                    if alias and row.get('alias') != alias:
                        continue
                    if task_id and row.get('task_id') != task_id:
                        continue
                    if row.get('type') == 'execution':
                        executions[current] = dict(row)
                        continue
                    view = _activity_view(row)
                    if view is None:
                        continue
                    matched = True
                    items.append(view)
                    if row.get('state') in _ACTIVE_STATES:
                        active_operations.append(view)
                    if row.get('type') == 'plan':
                        plans.append(view)
                if matched:
                    matched_tasks += 1
            items.sort(key=lambda row: (int(row.get('at_ms') or 0), row.get('task_id') or ''))
            if len(items) > limit:
                items = items[-limit:]
            return dict(alias=alias, task_id=task_id, limit=limit, items=items,
                        task_count=matched_tasks, active_operations=active_operations,
                        plans=plans, executions=executions)
