"""Local file Worker: Direct structured tools and optional Ollama tool calls.

No shell. All paths stay under a chosen project root. Changes are journaled for
rollback. Paid APIs are never used.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path, PureWindowsPath
import tempfile

MAX_BYTES = 128 * 1024
MODEL = 'qwen3:4b-instruct'
OLLAMA_URL = 'http://127.0.0.1:11434/api/chat'
DIRECT_MARKERS = ('WORKER_DIRECT', 'BRIDGE_WORKER_DIRECT')
AI_MARKERS = ('WORKER_AI', 'BRIDGE_WORKER_AI')
ROLLBACK_MARKERS = ('WORKER_ROLLBACK', 'BRIDGE_WORKER_ROLLBACK')
_REQUIRED = {
    'read_file': {'path'},
    'write_file': {'path', 'content'},
    'edit_file': {'path', 'old', 'new'},
}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def safe_path(root, name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        raise ValueError('Use a relative path with forward slashes')
    parts = name.split('/')
    if any(
        p in ('', '.', '..') or p.endswith((' ', '.'))
        or PureWindowsPath(p).is_reserved()
        or any(ord(c) < 32 or c in '<>"|?*' for c in p)
        for p in parts
    ):
        raise ValueError('Unsafe path')
    root = Path(root).resolve(strict=True)
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise ValueError('Links are not allowed')
    if not path.resolve().is_relative_to(root) or '.git' in [p.lower() for p in parts]:
        raise ValueError('Path outside workspace or protected directory')
    return path


def read_text(path: Path) -> str:
    with path.open('rb') as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('File exceeds size limit')
    return data.decode('utf-8')


def execute(root, name, args):
    """Return a structured result; reject unknown or malformed requests."""
    try:
        if (
            name not in _REQUIRED
            or not isinstance(args, dict)
            or set(args) != _REQUIRED[name]
            or not all(isinstance(value, str) for value in args.values())
        ):
            raise ValueError('Unknown tool or invalid arguments')
        path = safe_path(root, args['path'])
        if name == 'read_file':
            content = read_text(path)
            return {'ok': True, 'tool': name, 'path': args['path'], 'content': content, 'sha256': digest(content)}
        if name == 'write_file':
            data = args['content'].encode('utf-8')
            if len(data) > MAX_BYTES:
                raise ValueError('Content exceeds size limit')
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as handle:
                handle.write(data)
            return {'ok': True, 'tool': name, 'path': args['path'], 'sha256': digest(args['content']), 'created': True}
        old, new = args['old'], args['new']
        original = read_text(path)
        if not old or original.count(old) != 1:
            raise ValueError('Old text must occur exactly once')
        updated = original.replace(old, new, 1)
        data = updated.encode('utf-8')
        if len(data) > MAX_BYTES:
            raise ValueError('Result exceeds size limit')
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            tmp = Path(handle.name)
            try:
                handle.write(data)
            except BaseException:
                handle.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            if read_text(path) != original:
                raise ValueError('File changed during edit')
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return {
            'ok': True, 'tool': name, 'path': args['path'], 'sha256': digest(updated),
            'before_sha256': digest(original),
        }
    except (OSError, ValueError, TypeError) as exc:
        return {'ok': False, 'tool': name, 'error': str(exc)}


def tool(name, description, fields):
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': description,
            'parameters': {
                'type': 'object',
                'properties': {key: {'type': 'string', 'description': value} for key, value in fields.items()},
                'required': list(fields),
            },
        },
    }


TOOLS = [
    tool('read_file', 'Read a UTF-8 file', {'path': 'Relative file path'}),
    tool('write_file', 'Create a new UTF-8 file; fails if it exists', {
        'path': 'Relative file path', 'content': 'Exact file contents'}),
    tool('edit_file', 'Replace exactly one occurrence of old text', {
        'path': 'Relative file path', 'old': 'Exact old text', 'new': 'Exact replacement'}),
]


def _first_marker(body: str):
    lines = body.splitlines()
    for index, raw in enumerate(lines):
        line = raw.strip()
        upper = line.upper()
        for marker in DIRECT_MARKERS:
            if upper == marker or upper.startswith(marker + ' '):
                return 'direct', index, lines
        for marker in AI_MARKERS:
            if upper == marker or upper.startswith(marker + ' '):
                return 'ai', index, lines
        for marker in ROLLBACK_MARKERS:
            if upper == marker or upper.startswith(marker + ' '):
                return 'rollback', index, lines
    return None, -1, lines


def parse_worker_body(body: str, *, default_mode: str = 'direct'):
    """Parse a CURSOR_TASK body into Worker mode + payload."""
    if not isinstance(body, str) or not body.strip():
        raise ValueError('Пустое задание Worker')
    mode, index, lines = _first_marker(body)
    if mode is None:
        mode = default_mode
        payload = body.strip()
    else:
        payload = '\n'.join(lines[index + 1:]).strip()
    if mode == 'rollback':
        if not payload:
            raise ValueError('WORKER_ROLLBACK требует change_id')
        try:
            data = json.loads(payload)
        except ValueError as exc:
            raise ValueError('WORKER_ROLLBACK: нужен JSON с change_id') from exc
        change_id = data.get('change_id') if isinstance(data, dict) else None
        if not isinstance(change_id, str) or not change_id.strip():
            raise ValueError('WORKER_ROLLBACK: нужен change_id')
        return dict(mode='rollback', change_id=change_id.strip(), ops=[], prompt='')
    if mode == 'ai':
        if not payload:
            raise ValueError('WORKER_AI требует текстовый запрос')
        return dict(mode='ai', prompt=payload, ops=[], change_id='')
    if not payload:
        raise ValueError('WORKER_DIRECT требует JSON tool call')
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise ValueError('WORKER_DIRECT: ожидается JSON tool call') from exc
    ops = data if isinstance(data, list) else [data]
    if not ops or len(ops) > 8:
        raise ValueError('WORKER_DIRECT: от 1 до 8 операций')
    normalized = []
    for item in ops:
        if not isinstance(item, dict):
            raise ValueError('Каждая операция должна быть объектом')
        name = item.get('tool') or item.get('name')
        args = item.get('args') if 'args' in item else item.get('arguments')
        if not isinstance(name, str) or not isinstance(args, dict):
            raise ValueError('Нужны tool и args')
        normalized.append(dict(tool=name, args=args))
    return dict(mode='direct', ops=normalized, prompt='', change_id='')


def command_digest(mode: str, payload) -> str:
    return digest(mode + '\0' + json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')))


class ChangeJournal:
    """Append-only file change journal with exact-content rollback."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._seen: set[str] = set()
        self._load_seen()

    def _load_seen(self):
        if not self.path.is_file():
            return
        try:
            for line in self.path.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                if isinstance(row, dict) and isinstance(row.get('command_digest'), str):
                    if row.get('status') in ('applied', 'duplicate'):
                        self._seen.add(row['command_digest'])
        except (OSError, ValueError, TypeError):
            self._seen = set()

    def seen(self, digest_value: str) -> bool:
        with self._lock:
            return digest_value in self._seen

    def _append(self, row: dict):
        with self.path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')

    def record_applied(self, *, command_digest: str, change_id: str, root: str, op: dict,
                       before: str | None, after: str | None, result: dict):
        with self._lock:
            row = dict(
                kind='change', status='applied', change_id=change_id,
                command_digest=command_digest, root=root, op=op,
                before=before, after=after, result=result,
                at_ms=int(time.time() * 1000),
            )
            self._append(row)
            self._seen.add(command_digest)
            return row

    def record_duplicate(self, command_digest: str):
        with self._lock:
            row = dict(kind='duplicate', status='duplicate', command_digest=command_digest,
                       at_ms=int(time.time() * 1000))
            self._append(row)
            self._seen.add(command_digest)
            return row

    def find_change(self, change_id: str):
        if not self.path.is_file():
            return None
        with self._lock:
            try:
                lines = self.path.read_text(encoding='utf-8').splitlines()
            except OSError:
                return None
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get('change_id') == change_id and row.get('kind') == 'change':
                return row
        return None

    def record_rollback(self, *, change_id: str, result: dict):
        with self._lock:
            row = dict(kind='rollback', status=result.get('status') or 'rolled_back',
                       change_id=change_id, result=result, at_ms=int(time.time() * 1000))
            self._append(row)
            return row


def apply_op(root, op, journal: ChangeJournal, *, command_digest: str, should_stop=None):
    if should_stop and should_stop():
        return dict(ok=False, status='stopped', error='stopped')
    name = op['tool']
    args = op['args']
    mutating = name in ('write_file', 'edit_file')
    if mutating and journal.seen(command_digest):
        journal.record_duplicate(command_digest)
        return dict(ok=False, status='duplicate', error='command_already_applied')
    before = None
    rel = args.get('path') if isinstance(args, dict) else None
    if mutating and isinstance(rel, str):
        try:
            path = safe_path(root, rel)
            if path.is_file():
                before = read_text(path)
        except (OSError, ValueError):
            before = None
    result = execute(root, name, args)
    if not result.get('ok'):
        return dict(ok=False, status='error', result=result, error=result.get('error') or 'failed')
    if not mutating:
        return dict(ok=True, status='read', result=result)
    after = None
    if isinstance(rel, str):
        try:
            after = read_text(safe_path(root, rel))
        except (OSError, ValueError) as exc:
            return dict(ok=False, status='error', error=str(exc), result=result)
    change_id = digest(command_digest + '\0' + str(time.time_ns()))
    journal.record_applied(
        command_digest=command_digest, change_id=change_id, root=str(Path(root).resolve()),
        op=dict(tool=name, args={
            key: (value if key not in ('content', 'new') else f'<len:{len(value)}>')
            for key, value in args.items()
        }),
        before=before if name != 'write_file' else None,
        after=after,
        result={key: result[key] for key in result if key != 'content'},
    )
    return dict(ok=True, status='applied', change_id=change_id, result=result)


def rollback_change(root, journal: ChangeJournal, change_id: str, *, should_stop=None):
    if should_stop and should_stop():
        return dict(ok=False, status='stopped', error='stopped')
    row = journal.find_change(change_id)
    if row is None:
        return dict(ok=False, status='error', error='change_not_found')
    op = row.get('op') or {}
    name = op.get('tool')
    args = op.get('args') or {}
    rel = args.get('path')
    if not isinstance(rel, str):
        return dict(ok=False, status='error', error='missing_path')
    try:
        path = safe_path(root, rel)
    except ValueError as exc:
        return dict(ok=False, status='error', error=str(exc))
    try:
        if name == 'write_file':
            if path.is_file():
                path.unlink()
            result = dict(ok=True, status='rolled_back', action='deleted', path=rel)
        elif name == 'edit_file':
            before = row.get('before')
            if not isinstance(before, str):
                return dict(ok=False, status='error', error='no_before_snapshot')
            current = read_text(path) if path.is_file() else None
            expected = row.get('after')
            if expected is not None and current != expected:
                return dict(ok=False, status='error', error='file_changed_since_edit')
            data = before.encode('utf-8')
            if len(data) > MAX_BYTES:
                return dict(ok=False, status='error', error='before_too_large')
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                tmp = Path(handle.name)
                handle.write(data)
            try:
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
            result = dict(ok=True, status='rolled_back', action='restored', path=rel, sha256=digest(before))
        else:
            return dict(ok=False, status='error', error='read_only_or_unsupported')
    except (OSError, ValueError) as exc:
        return dict(ok=False, status='error', error=str(exc))
    journal.record_rollback(change_id=change_id, result=result)
    return result


def ollama_call(prompt: str, *, model: str = MODEL, timeout: float = 120):
    body = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': 'You are a file worker. Call exactly one provided tool. Do not explain.'},
            {'role': 'user', 'content': prompt},
        ],
        'tools': TOOLS,
        'think': False,
        'stream': False,
        'options': {'temperature': 0, 'num_predict': 256, 'num_ctx': 4096},
    }
    request = urllib.request.Request(
        OLLAMA_URL, data=json.dumps(body).encode('utf-8'),
        headers={'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            result = json.load(response)
    except (urllib.error.URLError, TimeoutError, ValueError, TypeError) as exc:
        raise ValueError('ollama_unavailable: ' + type(exc).__name__) from exc
    calls = result.get('message', {}).get('tool_calls', [])
    if len(calls) != 1:
        raise ValueError('Expected one tool call, got: ' + json.dumps(result.get('message', {}), ensure_ascii=False)[:400])
    fn = calls[0]['function']
    args = fn.get('arguments')
    if isinstance(args, str):
        args = json.loads(args)
    if not isinstance(args, dict):
        raise ValueError('Invalid tool arguments')
    return fn['name'], args


def probe_ollama(*, timeout: float = 3.0) -> dict:
    request = urllib.request.Request('http://127.0.0.1:11434/api/tags')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            data = json.load(response)
    except (urllib.error.URLError, TimeoutError, ValueError, TypeError):
        return dict(available=False, detail='ollama_unavailable')
    names = []
    for item in data.get('models') or []:
        if isinstance(item, dict) and isinstance(item.get('name'), str):
            names.append(item['name'])
    if any(name == MODEL or name.startswith(MODEL.split(':')[0] + ':') for name in names):
        return dict(available=True, detail='ollama_ready', models=names)
    return dict(available=False, detail='model_missing', models=names)


def format_worker_report(rows: list[dict]) -> str:
    return '<<<BRIDGE_RESULT>>>\n' + json.dumps({'worker': rows}, ensure_ascii=False, indent=2) + '\n<<<END_BRIDGE_RESULT>>>'


def run_parsed(root, parsed: dict, journal: ChangeJournal, *, should_stop=None, model: str = MODEL):
    root = Path(root).resolve(strict=True)
    if parsed['mode'] == 'rollback':
        result = rollback_change(root, journal, parsed['change_id'], should_stop=should_stop)
        return dict(status='sent' if result.get('ok') else 'error', text=format_worker_report([result]),
                    detail=result.get('error') or result.get('status') or '', rows=[result])
    ops = list(parsed.get('ops') or [])
    if parsed['mode'] == 'ai':
        if should_stop and should_stop():
            return dict(status='stopped', text='', detail='stopped', rows=[])
        name, args = ollama_call(parsed['prompt'], model=model)
        ops = [dict(tool=name, args=args)]
    rows = []
    for index, op in enumerate(ops):
        if should_stop and should_stop():
            rows.append(dict(ok=False, status='stopped', error='stopped'))
            break
        op_digest = command_digest(parsed['mode'], dict(index=index, op=op, prompt=parsed.get('prompt') or ''))
        rows.append(apply_op(root, op, journal, command_digest=op_digest, should_stop=should_stop))
    ok = bool(rows) and all(row.get('ok') for row in rows)
    return dict(
        status='sent' if ok else ('stopped' if any(row.get('status') == 'stopped' for row in rows) else 'error'),
        text=format_worker_report(rows),
        detail='' if ok else (rows[-1].get('error') if rows else 'empty'),
        rows=rows,
    )
