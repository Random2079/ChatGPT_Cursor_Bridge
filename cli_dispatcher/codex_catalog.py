"""Local Codex thread metadata and a read-only probe of Codex's writer lock."""

import errno
import json
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from cli_dispatcher.providers.codex_cli import CREATE_NO_WINDOW, find_codex_exe
from cli_dispatcher.stream_watch import StreamStall, iter_stdout_lines


class CatalogError(ValueError):
    pass


def path_key(path):
    return os.path.normcase(str(Path(path).resolve()))


def _id(value):
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError):
        raise CatalogError('Некорректный ID сессии Codex') from None


@contextmanager
def app_server(exe, *, client, timeout=15):
    """Open an RPC connection without loading any thread."""
    if exe is None:
        raise CatalogError('CLI Codex недоступен')
    try:
        with subprocess.Popen(
            [str(exe), 'app-server', '--listen', 'stdio://'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', creationflags=CREATE_NO_WINDOW,
        ) as process:
            deadline = time.monotonic() + timeout
            lines = iter_stdout_lines(process.stdout, idle_timeout=timeout,
                                      should_stop=lambda: time.monotonic() >= deadline)
            request_id = 0

            def request(method, *, notification=False, **params):
                nonlocal request_id
                message = dict(method=method)
                if params:
                    message['params'] = params
                if not notification:
                    request_id += 1
                    message['id'] = request_id
                process.stdin.write(json.dumps(message) + '\n')
                process.stdin.flush()
                if notification:
                    return None
                for line in lines:
                    reply = json.loads(line)
                    if isinstance(reply, dict) and reply.get('id') == request_id:
                        result = reply.get('result')
                        if isinstance(result, dict):
                            return result
                        raise CatalogError(f'Codex отклонил запрос {method}')
                raise CatalogError('Codex не ответил на запрос')

            try:
                info = request('initialize', clientInfo=dict(name=client, version='1.0.0'))
                request('initialized', notification=True)
                yield request, info
            finally:
                lines.close()
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill()
    except (OSError, subprocess.SubprocessError, StreamStall, json.JSONDecodeError) as exc:
        raise CatalogError('Локальный API Codex недоступен') from exc


def writer_status(home, session_id):
    """Probe a pre-existing lock and immediately release it. Never create it."""
    if not isinstance(home, str) or not Path(home).is_absolute():
        return 'unknown'
    directory = Path(home) / 'thread-writer-locks'
    if not directory.is_dir():
        return 'unknown'
    try:
        lock = (directory / (_id(session_id) + '.lock')).open('rb')
    except FileNotFoundError:
        return 'free' if directory.is_dir() else 'unknown'
    except OSError:
        return 'unknown'
    try:
        with lock:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return 'busy'
        return 'unknown'
    return 'free'


def _thread(row, home):
    if not isinstance(row, dict):
        return None
    cwd = row.get('cwd')
    if (not isinstance(cwd, str) or not Path(cwd).is_absolute() or not row.get('path')
            or row.get('ephemeral') or row.get('parentThreadId')
            or row.get('canAcceptDirectInput') is False):
        return None
    try:
        session_id = _id(row.get('id'))
    except CatalogError:
        return None
    name = row.get('name') or row.get('title') or row.get('preview') or 'Без названия'
    updated = row.get('updatedAt')
    return dict(id=session_id, cwd=cwd, title=' '.join(str(name).split())[:120] or 'Без названия',
                updated_at=updated if type(updated) is int and 0 < updated <= 8_640_000_000_000 else None,
                writer=writer_status(home, session_id))


def list_sessions(project='', *, known=()):
    rows = {}
    filters = dict(limit=100, sortKey='updated_at',
                   sourceKinds=['cli', 'vscode', 'exec', 'appServer', 'unknown'])
    project_key = path_key(project) if project else None
    with app_server(find_codex_exe(), client='bridge_session_catalog') as (request, info):
        cursor = None
        seen = set()
        while True:
            response = request('thread/list', cursor=cursor, **filters)
            for raw in response.get('data', []):
                row = _thread(raw, info.get('codexHome'))
                if row:
                    row['project_matches'] = bool(project_key and path_key(row['cwd']) == project_key)
                    rows[row['id']] = row
            cursor = response.get('nextCursor')
            if not cursor:
                break
            if cursor in seen:
                raise CatalogError('Codex повторил страницу каталога')
            seen.add(cursor)
        # The native list can omit named threads until their first turn.
        # Confirm previously selected IDs against this project before showing them.
        for session_id in known:
            if session_id in rows:
                continue
            try:
                response = request('thread/read', threadId=session_id, includeTurns=False)
            except CatalogError:
                continue
            row = _thread(response.get('thread'), info.get('codexHome'))
            if row and row['id'] == session_id and project_key == path_key(row['cwd']):
                rows[session_id] = dict(row, project_matches=True)
    return list(rows.values())


def list_models():
    """Read the current account's visible model slugs through the local CLI."""
    from cli_dispatcher.multi_agent import MODEL_ID

    models = {}
    with app_server(find_codex_exe(), client='bridge_model_catalog') as (request, _):
        cursor = None
        seen = set()
        while True:
            page = request('model/list', cursor=cursor, limit=100, includeHidden=False)
            for row in page.get('data', []):
                model = row.get('model') if isinstance(row, dict) else None
                if isinstance(model, str) and MODEL_ID.fullmatch(model) and not row.get('hidden'):
                    models[model] = None
            cursor = page.get('nextCursor')
            if not cursor:
                break
            if cursor in seen:
                raise CatalogError('Codex повторил страницу моделей')
            seen.add(cursor)
    if not models:
        raise CatalogError('Codex не подтвердил список моделей аккаунта')
    return list(models)


def read_session(session_id, project):
    session_id = _id(session_id)
    if not Path(project).is_dir():
        raise CatalogError('Рабочая папка проекта Codex недоступна')
    with app_server(find_codex_exe(), client='bridge_session_catalog') as (request, info):
        response = request('thread/read', threadId=session_id, includeTurns=False)
        row = _thread(response.get('thread') or {}, info.get('codexHome'))
    if not row or row['id'] != session_id:
        raise CatalogError('Локальная сессия Codex не подтверждена')
    if path_key(row['cwd']) != path_key(project):
        raise CatalogError('Рабочая папка сессии Codex не совпадает с проектом исполнителя')
    if row['writer'] != 'free':
        raise CatalogError('Сессия Codex занята другим окном или процессом' if row['writer'] == 'busy'
                           else 'Не удалось проверить владельца записи сессии Codex')
    return row


def create_session(project, title):
    workspace = Path(project).resolve()
    if not workspace.is_dir():
        raise CatalogError('Рабочая папка проекта Codex недоступна')
    with app_server(find_codex_exe(), client='bridge_session_catalog') as (request, info):
        response = request('thread/start', cwd=str(workspace), ephemeral=False)
        row = _thread(response.get('thread'), info.get('codexHome'))
        if not row or path_key(row['cwd']) != path_key(workspace):
            raise CatalogError('Codex не подтвердил создание сессии для проекта')
        # Setting a name materializes the empty thread on disk before the app-server exits.
        request('thread/name/set', threadId=row['id'], name=title)
    return row['id']
