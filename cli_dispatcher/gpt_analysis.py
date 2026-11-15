"""Synthetic snapshot validation/persistence with a default OFFLINE-ONLY transport.

No Chrome/Cursor factory, live grant, process ARM, retry, or project runner here.
This is a separate testable boundary, not an alternative live permission path.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from cli_dispatcher.desktop_lock import InstanceLock
from cli_dispatcher.providers.base import TurnResult


class AnalysisBlocked(ValueError):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _pin(pin):
    try:
        valid = isinstance(pin, str) and str(uuid.UUID(pin)) == pin
    except ValueError:
        valid = False
    if not valid:
        raise AnalysisBlocked('Нужен точный UUID выбранного GPT-чата')
    return pin


def _json(raw):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise AnalysisBlocked('Повторяющиеся JSON-ключи запрещены')
            result[k] = v
        return result
    def constant(value):
        raise AnalysisBlocked('Нестандартное JSON-число запрещено')
    try:
        return json.loads(raw, object_pairs_hook=unique, parse_constant=constant)
    except json.JSONDecodeError as exc:
        raise AnalysisBlocked('Невалидный JSON; автоматическое исправление запрещено') from exc


def _within(path: Path, root: Path):
    if not path.resolve().is_relative_to(root.resolve()):
        raise AnalysisBlocked('Снимок или результат находится вне разрешённой папки')
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise AnalysisBlocked('Ссылки в пути снимка или результата запрещены')
        if part == root:
            break


def load_synthetic_snapshot(path: Path, root: Path) -> dict:
    path, root = Path(path).absolute(), Path(root).absolute()
    _within(path, root)
    if path.suffix != '.json' or not path.is_file():
        raise AnalysisBlocked('Нужен JSON-файл искусственного снимка')
    with path.open('rb') as file:
        raw = file.read(65537)
    if not raw or len(raw) > 65536:
        raise AnalysisBlocked('Снимок должен занимать от 1 до 65536 байт')
    try:
        value = _json(raw.decode('utf-8'))
    except UnicodeDecodeError as exc:
        raise AnalysisBlocked('Снимок должен быть JSON в UTF-8') from exc
    if isinstance(value, dict) and value.get('schema') == 'btc_market_snapshot.v1':
        from cli_dispatcher.analysis_btc_snapshot import snapshot_id_for, validate_btc_snapshot
        metadata = validate_btc_snapshot(value)
        digest = _sha(raw)
        sidecar = Path(str(path) + '.sha256')
        if sidecar.exists():
            _within(sidecar, root)
            with sidecar.open('rb') as file:
                expected = file.read(129).strip()
            if expected != digest.encode('ascii'):
                raise AnalysisBlocked('SHA-256 BTC-снимка не совпадает с sidecar')
        return dict(path=str(path.resolve()), snapshot_id=snapshot_id_for(metadata['source'], digest),
                    sha256=digest, size_bytes=len(raw), raw=raw.decode('utf-8'), metadata=metadata)
    if (not isinstance(value, dict) or set(value) != {'schema_version', 'synthetic', 'snapshot_id', 'payload'}
            or type(value['schema_version']) is not int or value['schema_version'] != 1
            or value['synthetic'] is not True
            or not isinstance(value['snapshot_id'], str)
            or not re.fullmatch(r'synthetic-[a-z0-9-]{1,64}', value['snapshot_id'])):
        raise AnalysisBlocked('Разрешена только synthetic-схема v1; реальные снимки не подключены')
    data = value['payload']
    if (not isinstance(data, dict) or set(data) != {'sample_count', 'signal_count'}
            or any(type(data[k]) is not int for k in data)
            or not 0 <= data['signal_count'] <= data['sample_count'] <= 1000000):
        raise AnalysisBlocked('Нужны только искусственные sample_count и signal_count')
    return dict(path=str(path.resolve()), snapshot_id=value['snapshot_id'], sha256=_sha(raw),
                size_bytes=len(raw), raw=raw.decode('utf-8'))


class OfflineAnalysisProvider:
    """Deterministic test double. It has no adapter, network or executor."""
    def __init__(self, *, behavior='ok', response_pin=None):
        if behavior not in ('ok', 'uncertain', 'error', 'raise', 'wait'):
            raise ValueError('Unknown offline behavior')
        self.behavior, self.response_pin = behavior, response_pin
        self.calls = []
        self.entered = threading.Event()
        self.stopped = threading.Event()

    def send(self, request, *, should_stop):
        self.stopped.clear()
        self.calls.append(deepcopy(request))
        self.entered.set()
        if self.behavior == 'wait':
            end = time.monotonic() + 5
            while not should_stop() and not self.stopped.is_set() and time.monotonic() < end:
                self.stopped.wait(.02)
        if should_stop() or self.stopped.is_set():
            return TurnResult('', session_id=request['pin'], stopped=True, outcome='stopped')
        if self.behavior == 'raise':
            raise RuntimeError('OFFLINE simulated delivery failure')
        if self.behavior in ('uncertain', 'error'):
            return TurnResult('', session_id=request['pin'], error='OFFLINE simulated send error', outcome=self.behavior)
        answer = dict(operation_id=request['operation_id'], snapshot_id=request['snapshot_id'],
            snapshot_sha256=request['sha256'], synthetic=True,
            analysis='OFFLINE fixture response. No market data or trading decisions.')
        return TurnResult(json.dumps(answer), session_id=self.response_pin or request['pin'])

    def stop(self):
        self.stopped.set()


class GptAnalysisOffline:
    """One preview, one explicit OFFLINE grant, one simulated GPT turn.

    The exact concrete offline provider is required. Real providers remain behind
    the existing host_send_gate, which this module neither registers nor changes.
    """
    def __init__(self, data_dir: Path, snapshots_dir: Path, *, provider=None, sessions_paths=(), _bridge_store=False):
        if provider is not None and type(provider) is not OfflineAnalysisProvider:
            raise AnalysisBlocked('Первый этап допускает только OfflineAnalysisProvider; Live Send не реализован')
        self.provider = provider if provider is not None else OfflineAnalysisProvider()
        self.root = Path(data_dir) / ('gpt_analysis' if _bridge_store else 'gpt_analysis_offline')
        self.store_transport = 'analysis' if _bridge_store else 'offline'
        self.snapshots = Path(snapshots_dir).absolute()
        self.sessions_paths = tuple(Path(p) for p in sessions_paths)
        self.lock = threading.RLock()
        self.instance = InstanceLock(self.root)
        self.path = self.root / 'analysis_state.json'
        self.previews, self.grants = {}, {}
        self.active = None
        self.closed = False
        try:
            self.state = _json(self.path.read_text(encoding='utf-8')) if self.path.exists() else dict(
                version=1, transport=self.store_transport, requests={}, journal={})
            self._validate_state()
            recovered = False
            for rec in self.state['requests'].values():
                if rec['state'] == 'pending':
                    rec.update(state='needs_user', recovered=True, detail='Restart: no grant restored; no resend')
                    recovered = True
            if recovered:
                self._save()  # Only our isolated ledger; pending/uncertain journal is retained.
        except Exception:
            self.instance.close()
            raise

    def _validate_state(self):
        s = self.state
        if (not isinstance(s, dict) or s.get('version') != 1 or s.get('transport') != self.store_transport
                or not isinstance(s.get('requests'), dict) or not isinstance(s.get('journal'), dict)):
            raise AnalysisBlocked('Журнал GPT Analysis повреждён; автоматический сброс запрещён')
        for key, rec in s['requests'].items():
            if (not isinstance(rec, dict) or rec.get('operation_id') != key
                    or rec.get('state') not in ('pending', 'needs_user', 'uncertain', 'stopped', 'complete')
                    or not re.fullmatch(r'(?:synthetic|tvbot)-[a-f0-9]{64}|synthetic-[a-z0-9-]{1,64}',
                                        str(rec.get('snapshot_id', '')))
                    or not re.fullmatch(r'[a-f0-9]{64}', str(rec.get('sha256', '')))
                    or not re.fullmatch(r'[a-f0-9]{64}', str(rec.get('payload_sha256', '')))
                    or rec.get('transport') not in ('offline', 'chrome')
                    or (rec['state'] == 'complete' and not re.fullmatch(r'[a-f0-9]{64}', str(rec.get('result_sha256', ''))))):
                raise AnalysisBlocked('Запись GPT Analysis повреждена')
            if str(uuid.UUID(key)) != key:
                raise AnalysisBlocked('Неверный ID операции')
            _pin(rec.get('pin'))
        for pin, op in s['journal'].items():
            _pin(pin)
            if (not isinstance(op, dict) or op.get('state') not in ('pending', 'uncertain', 'ok')
                    or not isinstance(op.get('blocked'), list)
                    or not all(re.fullmatch(r'[a-f0-9]{64}', str(x)) for x in op['blocked'])):
                raise AnalysisBlocked('Журнал доставки GPT Analysis повреждён')
            rec = s['requests'].get(op.get('operation_id'))
            if not rec or rec['pin'] != pin or rec['payload_sha256'] != op.get('digest'):
                raise AnalysisBlocked('Журнал доставки не соответствует операции')
        for rec in s['requests'].values():
            if rec['pin'] not in s['journal']:
                raise AnalysisBlocked('Отсутствует журнал доставки; запуск заблокирован')

    def _save(self):
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding='utf-8')
        # Windows scanners may briefly hold the destination. Retry only the local
        # atomic rename, NEVER the provider call. Permanent failure still raises;
        # an already durable pending record remains blocking after restart.
        for attempt in range(5):
            try:
                temp.replace(self.path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(.02 * (attempt + 1))

    def _guard(self, pin, digest):
        if self.closed:
            raise AnalysisBlocked('GPT Analysis закрыт')
        if self.active:
            raise AnalysisBlocked('Другая исследовательская операция ещё выполняется')
        op = self.state['journal'].get(pin, {})
        if op.get('state') in ('pending', 'uncertain') or digest in op.get('blocked', []):
            raise AnalysisBlocked('SEND_UNCERTAIN: повтор запрещён; требуется проверка доставки')
        # Consult shared journals read-only, without chrome_checked or new sessions.
        from cli_dispatcher.desktop_r2 import inspect_legacy_chrome_guard
        for path in self.sessions_paths:
            guard = inspect_legacy_chrome_guard(pin, sessions_path=path)
            if not guard['ok'] or guard['blocked']:
                raise AnalysisBlocked('SEND_UNCERTAIN: существующий журнал Bridge блокирует этот чат')
            if path.exists():
                raw = _json(path.read_text(encoding='utf-8'))
                blocked = (((raw.get('chrome_operations') or {}).get(pin) or {}).get('blocked') or [])
                if digest in blocked:
                    raise AnalysisBlocked('SEND_UNCERTAIN: исходный payload остаётся заблокирован')

    def prepare(self, input_file: Path, selected_pin: str):
        with self.lock:
            pin = _pin(selected_pin)
            shot = load_synthetic_snapshot(input_file, self.snapshots)
            if shot.get('metadata', {}).get('schema') == 'btc_market_snapshot.v1':
                from cli_dispatcher.analysis_btc_snapshot import require_verified_for_send
                require_verified_for_send(shot['metadata'])
            operation = str(uuid.uuid4())
            source = (shot.get('metadata') or {}).get('source') or 'synthetic'
            payload = ('GPT Analysis / RESEARCH SNAPSHOT\n'
                f'operation_id={operation}\n'
                f'snapshot_id={shot["snapshot_id"]}\nsha256={shot["sha256"]}\n'
                f'source={source}\n'
                f'target_pin={pin}\n'
                'Research only. No executor, code changes or trades. Return exactly one JSON object '
                'with operation_id and snapshot_id from above, snapshot_sha256 equal to sha256, '
                'synthetic=true and a non-empty analysis string. Never return executor instructions.\n' + shot['raw'])
            if shot.get('metadata', {}).get('schema') == 'btc_market_snapshot.v1':
                payload = ('BTC RESEARCH. Treat only bars with verified=true as final '
                    'under the exporter contract. unconfirmed are NOT verified or final. '
                    'Never infer data later than cut_time_utc.\n' + payload)
            digest = _sha(payload.encode('utf-8'))
            self._guard(pin, digest)
            if any(r['snapshot_id'] == shot['snapshot_id'] or r['sha256'] == shot['sha256']
                   for r in self.state['requests'].values()):
                raise AnalysisBlocked('Этот снимок уже использован. Повтор не создаётся.')
            preview = dict(operation_id=operation, pin=pin, **shot, payload_sha256=digest, payload=payload)
            self.previews[operation] = preview
            return {k: v for k, v in preview.items() if k not in ('raw', 'payload')}

    def approve_offline(self, operation_id, selected_pin, *, confirm=False):
        with self.lock:
            if confirm is not True:
                raise AnalysisBlocked('Нужно явное подтверждение только офлайн-прогона')
            preview = self.previews.get(operation_id)
            if not preview or preview['pin'] != _pin(selected_pin):
                raise AnalysisBlocked('Preview отсутствует или выбран другой чат')
            self._guard(preview['pin'], preview['payload_sha256'])
            if operation_id in self.grants:
                raise AnalysisBlocked('Разрешение уже выдано; второго разрешения нет')
            token = str(uuid.uuid4())
            self.grants[operation_id] = dict(token=token, expires=time.monotonic()+300, consumed=False)
            return token

    def run_offline(self, operation_id, token, selected_pin):
        with self.lock:
            if type(self.provider) is not OfflineAnalysisProvider:
                raise AnalysisBlocked('Live Send не поддержан: требуется только офлайн-провайдер')
            preview, grant = self.previews.get(operation_id), self.grants.get(operation_id)
            if (not preview or not grant or token != grant['token'] or grant['consumed']
                    or time.monotonic() >= grant['expires']):
                raise AnalysisBlocked('Нет действующего одноразового офлайн-разрешения')
            try:
                if _pin(selected_pin) != preview['pin']:
                    raise AnalysisBlocked('Выбранный чат изменился')
                current = load_synthetic_snapshot(Path(preview['path']), self.snapshots)
                if current['sha256'] != preview['sha256']:
                    raise AnalysisBlocked('Содержимое снимка изменилось после preview')
                self._guard(preview['pin'], preview['payload_sha256'])
                if any(r['snapshot_id'] == preview['snapshot_id'] or r['sha256'] == preview['sha256']
                       for r in self.state['requests'].values()):
                    raise AnalysisBlocked('Этот снимок уже использован; повтор запрещён')
            except Exception:
                grant['consumed'] = True
                raise
            grant['consumed'] = True
            rec = {k: preview[k] for k in ('operation_id', 'snapshot_id', 'sha256', 'payload_sha256', 'pin')}
            rec.update(state='pending', created_at=_now(), transport=getattr(self, 'transport', 'offline'), result_sha256=None)
            old = self.state['journal'].get(preview['pin'], {})
            self.state['requests'][operation_id] = rec
            self.state['journal'][preview['pin']] = dict(state='pending', digest=preview['payload_sha256'],
                blocked=list(old.get('blocked', [])), operation_id=operation_id)
            self._save()  # Pending is durable BEFORE even a simulated send.
            cancel = threading.Event()
            self.active = (operation_id, cancel)
        try:
            if cancel.is_set():
                raise AnalysisBlocked('Остановлено до ответа')
            reply = self._dispatch(preview, cancel)
            with self.lock:
                if cancel.is_set() or reply.stopped:
                    raise AnalysisBlocked('Stop: результат доставки не подтверждён')
                if reply.outcome != 'ok' or reply.error or reply.session_id != preview['pin']:
                    raise AnalysisBlocked('Ответ или точный pin не подтверждены')
                from cli_dispatcher.analysis_response import parse_analysis_response
                answer = parse_analysis_response(reply.text, preview)
                result = dict(transport=getattr(self, 'transport', 'offline'), operation_id=operation_id, snapshot_id=preview['snapshot_id'],
                    snapshot_sha256=preview['sha256'], pin=preview['pin'], response=answer)
                data = json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8')
                out = self.root / 'analysis_results'
                out.mkdir(exist_ok=True)
                path = out / (operation_id + '.json')
                temp = path.with_suffix('.tmp'); temp.write_bytes(data); temp.replace(path)
                rec.update(state='complete', result_sha256=_sha(data), finished_at=_now())
                self.state['journal'][preview['pin']]['state'] = 'ok'
                self._save()
                return deepcopy(result)
        except Exception as exc:
            with self.lock:
                rec.update(state='stopped' if cancel.is_set() else 'uncertain', detail=str(exc), finished_at=_now())
                journal = self.state['journal'][preview['pin']]
                journal['state'] = 'uncertain'
                if preview['payload_sha256'] not in journal['blocked']:
                    journal['blocked'].append(preview['payload_sha256'])
                self._save()
            return dict(operation_id=operation_id, state=rec['state'], error=str(exc), resend_forbidden=True)
        finally:
            with self.lock:
                self.active = None

    def _dispatch(self, preview, cancel):
        return self.provider.send(deepcopy(preview), should_stop=cancel.is_set)

    def stop(self, operation_id):
        with self.lock:
            if operation_id not in self.previews:
                raise AnalysisBlocked('Неизвестная исследовательская операция')
            self.grants.pop(operation_id, None)
            if self.active and self.active[0] == operation_id:
                self.active[1].set()
                self.provider.stop()
            else:
                self.previews.pop(operation_id, None)

    def get_state(self):
        with self.lock:
            return dict(mode='GPT Analysis', transport='offline', live_ready=False, live_send_supported=False,
                requests=deepcopy(self.state['requests']), journal=deepcopy(self.state['journal']))

    def get_result(self, operation_id):
        with self.lock:
            rec = self.state['requests'].get(operation_id)
            if not rec or rec['state'] != 'complete':
                raise AnalysisBlocked('Нет подтверждённого исследовательского результата')
            path = self.root / 'analysis_results' / (operation_id + '.json')
            _within(path, self.root)
            raw = path.read_bytes()
            if _sha(raw) != rec['result_sha256']:
                raise AnalysisBlocked('Сохранённый результат изменился')
            return _json(raw.decode('utf-8'))

    def close(self):
        with self.lock:
            if self.active:
                raise AnalysisBlocked('Сначала Stop и дождитесь остановки офлайн-операции')
            self.closed = True
            self.grants.clear(); self.previews.clear()
            self.instance.close()
