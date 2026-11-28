"""Catalog and explicit creation of official Cursor CLI/ACP sessions.

Desktop IDE DOM chats are a separate source (desktop-cdp). This module never
claims a CLI session is the same thing as an open Agents panel chat.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

SESSION_RE = re.compile(
    r'(?ai)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
)
SOURCE = 'cli-acp'


def create_cli_session(workspace: Path) -> str:
    from cli_dispatcher.providers.cursor_cli import CREATE_NO_WINDOW, find_agent_cmd

    cwd = Path(workspace).resolve()
    command = find_agent_cmd()
    if not cwd.is_dir() or not command:
        raise ValueError('Рабочая папка или Cursor CLI недоступны')
    try:
        response = subprocess.run([*command, '--workspace', str(cwd), 'create-chat'], cwd=cwd,
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  encoding='utf-8', errors='replace', timeout=15,
                                  creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError('CursorCLI не подтвердил создание чата') from exc
    ids = [line.strip() for line in response.stdout.splitlines() if SESSION_RE.fullmatch(line.strip())]
    if response.returncode != 0 or len(ids) != 1:
        raise ValueError('CursorCLI не подтвердил ID нового чата')
    return ids[0].lower()


def default_chats_root() -> Path:
    return Path.home() / '.cursor' / 'chats'


def list_cli_sessions(
    *,
    root: Path | None = None,
    limit: int = 80,
    cwd_filter: str = '',
    session_id_filter: str = '',
) -> list[dict]:
    """Scan ``~/.cursor/chats/*/meta.json`` for resume-capable session IDs."""
    base = Path(root) if root is not None else default_chats_root()
    if not base.is_dir():
        return []
    want_cwd = str(Path(cwd_filter)).casefold() if cwd_filter else ''
    rows: list[dict] = []
    for meta in base.glob('*/*/meta.json'):
        session_id = meta.parent.name
        if not SESSION_RE.fullmatch(session_id) or (session_id_filter and session_id != session_id_filter):
            continue
        try:
            data = json.loads(meta.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            rows.append(dict(
                key='cursor-cli:' + session_id,
                session_id=session_id,
                title=session_id[:12] + '…',
                cwd='',
                source=SOURCE,
                available=False,
                selectable=False,
                status='meta.json повреждён',
                unavailable_reason='meta_unreadable',
                created_at_ms=0,
                updated_at_ms=0,
            ))
            continue
        if not isinstance(data, dict):
            continue
        cwd = str(data.get('cwd') or '')
        if want_cwd and str(Path(cwd)).casefold() != want_cwd:
            continue
        has_conversation = data.get('hasConversation') is True
        # A partially written or newer meta.json must not break the entire picker.
        created = data.get('createdAtMs')
        created = created if type(created) is int and created >= 0 else 0
        updated = data.get('updatedAtMs')
        updated = updated if type(updated) is int and updated >= 0 else created
        available = has_conversation
        reason = '' if available else 'no_conversation'
        title = Path(cwd).name if cwd else session_id[:12]
        rows.append(dict(
            key='cursor-cli:' + session_id,
            session_id=session_id,
            title=f'{title} · CLI',
            cwd=cwd,
            source=SOURCE,
            available=available,
            selectable=available,
            status=('CLI-сессия' if available else 'CLI-сессия недоступна'),
            unavailable_reason=reason or None,
            created_at_ms=created,
            updated_at_ms=updated,
        ))
    rows.sort(key=lambda item: (-int(item.get('updated_at_ms') or 0), item['session_id']))
    return rows[: max(1, int(limit))]


class CursorCliSessionStore:
    """Persist the owner-selected CLI session. Never auto-creates a new one."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.session_id = ''
        self.cwd = ''
        self.title = ''
        self._created: dict[str, str] = {}
        self._lock = threading.RLock()
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(data, dict):
            return
        created = data.get('created')
        if isinstance(created, dict):
            self._created = {sid: cwd for sid, cwd in created.items() if SESSION_RE.fullmatch(sid)
                             and isinstance(cwd, str) and Path(cwd).is_absolute()}
        sid = data.get('session_id')
        if isinstance(sid, str) and SESSION_RE.fullmatch(sid):
            self.session_id = sid
            self.cwd = str(data.get('cwd') or '')
            self.title = str(data.get('title') or '')

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_state(self.path, json.dumps(dict(
            session_id=self.session_id,
            cwd=self.cwd,
            title=self.title,
            saved_at_ms=int(time.time() * 1000),
            source=SOURCE, created=self._created,
        ), ensure_ascii=False))

    def clear(self):
        with self._lock:
            self.session_id = self.cwd = self.title = ''
            if self._created:
                self._save()
            elif self.path.is_file():
                try:
                    self.path.unlink()
                except OSError:
                    self._save()

    def remember_created(self, session_id: str, workspace: Path):
        with self._lock:
            if not SESSION_RE.fullmatch(session_id) or session_id in self._created:
                raise ValueError('CursorCLI вернул неподтверждённый ID нового чата')
            self._created[session_id] = str(workspace.resolve())
            try:
                self._save()
            except OSError:
                self._created.pop(session_id)
                raise

    def catalog(self, rows: list[dict], *, session_id='') -> list[dict]:
        with self._lock:
            result = list(rows)
            changed = False
            for sid, cwd in list(self._created.items()):
                if session_id and sid != session_id:
                    continue
                matches = [row for row in rows if row.get('session_id') == sid]
                if not matches and not session_id:
                    matches = list_cli_sessions(session_id_filter=sid)
                    result.extend(matches)
                if matches:
                    if any(row.get('available') for row in matches):
                        self._created.pop(sid)
                        changed = True
                    continue
                available = Path(cwd).is_dir()
                result.insert(0, dict(key='cursor-cli:' + sid, session_id=sid, cwd=cwd,
                                      title=f'{Path(cwd).name} · CLI · новая', available=available,
                                      selectable=available, source=SOURCE, unavailable_reason=None if available else 'workspace_missing'))
            if changed:
                self._save()
            return result

    def select(self, session_id: str, *, rows: list[dict] | None = None):
        if session_id in ('', None):
            self.clear()
            return self.view(rows=rows)
        if not isinstance(session_id, str) or not SESSION_RE.fullmatch(session_id):
            raise ValueError('Нужен ID официальной CLI-сессии')
        catalog = rows if rows is not None else self.catalog(list_cli_sessions(session_id_filter=session_id), session_id=session_id)
        matches = [
            row for row in catalog
            if row.get('session_id') == session_id and row.get('selectable') is True
        ]
        if len(matches) != 1:
            raise ValueError('CLI-сессия недоступна — выбор не сохранён')
        chosen = matches[0]
        with self._lock:
            previous = self.session_id, self.cwd, self.title
            self.session_id = chosen['session_id']
            self.cwd = str(chosen.get('cwd') or '')
            self.title = str(chosen.get('title') or chosen['session_id'])
            try:
                self._save()
            except OSError:
                self.session_id, self.cwd, self.title = previous
                raise
        return self.view(rows=catalog)

    def view(self, *, rows: list[dict] | None = None, probe=None) -> dict:
        catalog = list(rows) if rows is not None else self.catalog(list_cli_sessions())
        selected = None
        unavailable_reason = None
        available = False
        if self.session_id:
            matches = [row for row in catalog if row.get('session_id') == self.session_id]
            if len(matches) == 1 and matches[0].get('available') is True:
                selected = matches[0]
                available = True
            elif matches:
                selected = matches[0]
                unavailable_reason = selected.get('unavailable_reason') or 'saved_unavailable'
            else:
                unavailable_reason = 'saved_missing'
                selected = dict(
                    key='cursor-cli:' + self.session_id,
                    session_id=self.session_id,
                    title=self.title or (self.session_id[:12] + '…'),
                    cwd=self.cwd,
                    source=SOURCE,
                    available=False,
                    selectable=False,
                    status='Сохранённая CLI-сессия не найдена',
                    unavailable_reason=unavailable_reason,
                    saved=True,
                )
                catalog = [selected] + catalog
        if available and callable(probe):
            # Optional live probe (ACP session/load). Fail-closed: never invent a new id.
            try:
                ok = bool(probe(self.session_id, self.cwd))
            except Exception as exc:  # noqa: BLE001
                ok = False
                unavailable_reason = f'probe_failed:{type(exc).__name__}'
            if not ok:
                available = False
                unavailable_reason = unavailable_reason or 'resume_unconfirmed'
                if selected is not None:
                    selected = dict(selected, available=False, selectable=False,
                                    status='Resume не подтвердил тот же ID',
                                    unavailable_reason=unavailable_reason)
        return dict(
            source=SOURCE,
            selected_session_id=self.session_id or '',
            selected=selected,
            available=available,
            unavailable_reason=unavailable_reason,
            sessions=catalog,
            checked_at_ms=int(time.time() * 1000),
            note=(
                'CLI/ACP продолжает свою сессию через --resume / session/load. '
                'Это не присоединение к произвольному Desktop-чату IDE.'
            ),
        )


_RESUME_TOKEN = re.compile(r'(?ai)^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')


def require_resume_session_id(session_id: str | None) -> str:
    """Fail closed before spawning a new CLI chat when a saved id is expected.

    Official meta.json sessions are UUIDs, but the CLI itself may resume any
    opaque session token. Empty/missing ids are refused so we never invent a
    new chat in place of an explicit resume request.
    """
    if not isinstance(session_id, str) or not _RESUME_TOKEN.fullmatch(session_id.strip()):
        raise ValueError('Нужен точный ID CLI-сессии для --resume; новая сессия сама не создаётся')
    return session_id.strip()
