"""Owner-only closure of an uncertain incoming command, preserving its audit trail."""
import json
import os
import sqlite3
import time
from pathlib import Path

from cli_dispatcher.delivery_dedupe import seen
from cli_dispatcher.extension_gpt_bind import read_config
from experiments.chrome_handoff.native_store import event_result


def record_pending_execution(store, task_id, **fields):
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for row in db.execute("SELECT id,result FROM events WHERE state='pending'"):
            meta = event_result(row['result'])
            if meta.get('route_task_id') == task_id and meta.get('owner_pid') == os.getpid():
                db.execute('UPDATE events SET result=? WHERE id=?',
                           (json.dumps(dict(meta, **fields), ensure_ascii=False), row['id']))
                return
        raise RuntimeError('Pending task ownership not found')


def recover_pending(store, hub, ledger, *, confirmed=None):
    """Settle durable pending rows only when the previous execution is accounted for."""
    from bridge.send_journal.store import _pid_alive
    from cli_dispatcher.auto_transfer import parse_addressed_command

    recovered = []
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for row in db.execute("SELECT * FROM events WHERE state='pending'"):
            meta = event_result(row['result'])
            task_id = meta.get('route_task_id')
            alias = meta.get('target')
            if not task_id or not alias or not seen(ledger, row['pin'], row['response_id']):
                continue
            owner = meta.get('owner_pid')
            if type(owner) is int and owner > 0 and _pid_alive(owner):
                continue
            identity = (row['id'], row['response_id'], task_id)
            if confirmed is not None and identity not in confirmed:
                continue
            evidence = (confirmed or {}).get(identity)
            try:
                agent = hub.registry.get(alias)
            except KeyError:
                agent = None
            project_id = meta.get('project_id') or (agent.project_id if agent else '')
            if not project_id:
                continue
            item = hub.results.get(project_id, task_id) or {}
            status = item.get('status')
            pid = meta.get('unconfirmed_pid') or item.get('unconfirmed_pid') or meta.get('executor_pid')
            if pid is not None and (type(pid) is not int or pid <= 0 or _pid_alive(pid)):
                continue
            terminal = status in ('answered', 'sent', 'refused', 'stopped', 'unavailable', 'error', 'duplicate')
            queued_without_executor = (type(owner) is int and meta.get('executor') == 'codex'
                                       and not meta.get('launching'))
            if not (terminal or pid or queued_without_executor or evidence):
                continue
            if terminal:
                outcome = 'sent' if status == 'answered' else status
                reason = item.get('detail') or 'recovered_saved_result'
            else:
                outcome, reason = 'abandoned', 'executor_interrupted_before_final_report'
                try:
                    text = json.loads(row['envelope'])['text']
                    parsed = parse_addressed_command(text)
                    request_text = parsed.body if parsed else text
                except (KeyError, ValueError, TypeError):
                    request_text = ''
                evidence = evidence or {}
                hub.results.store(project_id=project_id, chat_id=meta.get('chat_id', ''),
                                  task_id=task_id, alias=alias, status=outcome, detail=reason,
                                  text=item.get('text') or evidence.get('text', ''),
                                  session_id=item.get('session_id') or evidence.get('session_id', ''),
                                  request_text=request_text, delivery=outcome)
                hub.contexts.note_result(project_id, task_id, outcome)
            meta.update(result=outcome, reason=reason, recovered_at_ms=time.time_ns()//1_000_000)
            if evidence:
                meta['recovery_evidence'] = evidence.get('reason', '')
                meta['session_id'] = evidence.get('session_id', '')
            db.execute("UPDATE events SET state=?, result=? WHERE id=? AND state='pending'",
                       (outcome, json.dumps(meta, ensure_ascii=False), row['id']))
            recovered.append(row['id'])
    return recovered


def inbox_location(config_path):
    current = read_config(config_path)
    inbox = current.get('inbox')
    if not isinstance(inbox, str) or not Path(inbox).is_file():
        raise ValueError('Входящая очередь расширения недоступна')
    return Path(inbox).resolve(), current.get('pin')


def live_executor_tasks(config_path):
    """Read evidence of executor processes that may have survived their Bridge owner."""
    from bridge.send_journal.store import _pid_alive

    try:
        path, _ = inbox_location(config_path)
    except ValueError:
        return set()
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1) as db:
        rows = db.execute("SELECT result FROM events WHERE state IN ('pending','uncertain')").fetchall()
    live = set()
    for (result,) in rows:
        meta = event_result(result)
        task_id = meta.get('route_task_id')
        pids = (meta.get('executor_pid'), meta.get('unconfirmed_pid'))
        if isinstance(task_id, str) and task_id and any(type(pid) is int and pid > 0 and _pid_alive(pid) for pid in pids):
            live.add(task_id)
    return live


def _details(row):
    try:
        data = json.loads(row['result'] or '{}')
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def recovery_history(config_path):
    try:
        path, _ = inbox_location(config_path)
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=2) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT id,response_id,state,result FROM events "
                              "WHERE state IN ('uncertain','abandoned') ORDER BY id DESC").fetchall()
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events_archive'").fetchone():
                rows += db.execute("SELECT id,response_id,state,result FROM events_archive "
                                   "WHERE state='abandoned'").fetchall()
    except (ValueError, sqlite3.Error):
        return [], set()
    unresolved, closed = [], set()
    for row in rows:
        result = _details(row)
        task_id = result.get('route_task_id')
        if row['state'] == 'uncertain':
            unresolved.append(dict(id=row['id'], response_id=row['response_id'], task_id=task_id,
                                  target=result.get('target'), reason=result.get('reason') or 'Исход исполнения неизвестен'))
        elif task_id:
            closed.add(task_id)
    return unresolved, closed


def close_uncertain(config_path, ledger, event_id, response_id, *, verify_inactive):
    if type(event_id) is not int or event_id <= 0 or not isinstance(response_id, str) or not response_id:
        raise ValueError('Выберите точную запись входящей очереди')
    path, pin = inbox_location(config_path)
    with sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, timeout=3) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT pin,state,result FROM events WHERE id=? AND response_id=?',
                         (event_id, response_id)).fetchone()
        if row is None or row['state'] != 'uncertain':
            raise ValueError('Запись уже закрыта или изменилась. Обновите историю')
        if row['pin'] != pin or not seen(ledger, pin, response_id):
            raise ValueError('Привязка записи или защита от повтора не подтверждена')
        result = _details(row)
        if result.get('result') != 'uncertain' or 'manual_resolution' in result:
            raise ValueError('Нужно проверить исходную запись очереди')
        verify_inactive(result)
        if inbox_location(config_path) != (path, pin):
            raise ValueError('Привязка входящей очереди изменилась')
        result['manual_resolution'] = dict(outcome='abandoned', reason='owner_closed_without_retry',
                                           at_ms=time.time_ns()//1_000_000)
        db.execute("UPDATE events SET state='abandoned',result=? "
                   "WHERE id=? AND response_id=? AND state='uncertain'",
                   (json.dumps(result, ensure_ascii=False), event_id, response_id))
