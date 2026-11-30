"""Owner-only closure of an uncertain incoming command, preserving its audit trail."""
import json
import sqlite3
import time
from pathlib import Path

from cli_dispatcher.delivery_dedupe import seen
from cli_dispatcher.extension_gpt_bind import read_config


def inbox_location(config_path):
    current = read_config(config_path)
    inbox = current.get('inbox')
    if not isinstance(inbox, str) or not Path(inbox).is_file():
        raise ValueError('Входящая очередь расширения недоступна')
    return Path(inbox).resolve(), current.get('pin')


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
