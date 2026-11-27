"""Read-only catalog of official Cursor CLI/ACP sessions.

Desktop IDE DOM chats are a separate source (desktop-cdp). This module never
claims a CLI session is the same thing as an open Agents panel chat.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

SESSION_RE = re.compile(
    r'(?ai)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
)
SOURCE = 'cli-acp'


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
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(data, dict):
            return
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
            source=SOURCE,
        ), ensure_ascii=False))

    def clear(self):
        self.session_id = ''
        self.cwd = ''
        self.title = ''
        if self.path.is_file():
            try:
                self.path.unlink()
            except OSError:
                self._save()

    def select(self, session_id: str, *, rows: list[dict] | None = None):
        if session_id in ('', None):
            self.clear()
            return self.view(rows=rows)
        if not isinstance(session_id, str) or not SESSION_RE.fullmatch(session_id):
            raise ValueError('Нужен ID официальной CLI-сессии')
        catalog = rows if rows is not None else list_cli_sessions()
        matches = [
            row for row in catalog
            if row.get('session_id') == session_id and row.get('selectable') is True
        ]
        if len(matches) != 1:
            raise ValueError('CLI-сессия недоступна — выбор не сохранён')
        chosen = matches[0]
        self.session_id = chosen['session_id']
        self.cwd = str(chosen.get('cwd') or '')
        self.title = str(chosen.get('title') or chosen['session_id'])
        self._save()
        return self.view(rows=catalog)

    def view(self, *, rows: list[dict] | None = None, probe=None) -> dict:
        catalog = list(rows) if rows is not None else list_cli_sessions()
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
