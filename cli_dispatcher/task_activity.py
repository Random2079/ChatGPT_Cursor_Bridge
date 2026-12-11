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

from cli_dispatcher.cli_events import CliEvent
from cli_dispatcher.atomic_state import write_state

DEFAULT_MAX_EVENTS_PER_TASK = 200
DEFAULT_MAX_TASKS = 100
DEFAULT_MAX_DETAIL = 240
DEFAULT_MAX_SUMMARY = 160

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
        while len(self._order) > self.max_tasks:
            old = self._order.pop(0)
            self._meta.pop(old, None)
            self._cache.pop(old, None)
            try:
                self._task_path(old).unlink(missing_ok=True)
            except OSError:
                pass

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
            rows.append(event)
            if len(rows) > self.max_events_per_task:
                rows = rows[-self.max_events_per_task:]
            self._persist_task(task_id, rows)
            self._touch(task_id, alias)
            self._save_index()
        return event

    def record_cli(self, task_id: str, alias: str, event: CliEvent) -> dict | None:
        mapped = activity_from_cli_event(event)
        if not mapped:
            return None
        return self.record(
            task_id=task_id, alias=alias, kind=mapped['kind'], summary=mapped['summary'],
            detail=mapped.get('detail', ''), provider=event.provider or '')

    def record_acp(self, task_id: str, alias: str, update: dict[str, Any], *,
                   provider: str = 'CursorACP') -> dict | None:
        mapped = activity_from_acp_update(update)
        if not mapped:
            return None
        return self.record(
            task_id=task_id, alias=alias, kind=mapped['kind'], summary=mapped['summary'],
            detail=mapped.get('detail', ''), provider=provider)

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
                    items.append(dict(row))
                    matched = True
                if matched:
                    matched_tasks += 1
            items.sort(key=lambda row: (int(row.get('at_ms') or 0), row.get('task_id') or ''))
            if len(items) > limit:
                items = items[-limit:]
            return dict(alias=alias, task_id=task_id, limit=limit, items=items,
                        task_count=matched_tasks)
