"""Owner-only closure of an uncertain incoming command, preserving its audit trail."""
import argparse
import json
from contextlib import closing
import hashlib
import os
import sqlite3
import time
from pathlib import Path

from cli_dispatcher.delivery_dedupe import remember, seen
from cli_dispatcher.extension_gpt_bind import read_config
from cli_dispatcher.process_identity import process_creation, process_identity_state
from experiments.chrome_handoff.native_store import event_result


def record_pending_execution(store, task_id, **fields):
    if 'executor_pid' in fields:
        fields['executor_created'] = process_creation(fields['executor_pid'])
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for row in db.execute("SELECT id,result FROM events WHERE state='pending'"):
            meta = event_result(row['result'])
            if (meta.get('route_task_id') == task_id and meta.get('owner_pid') == os.getpid()
                    and process_identity_state(meta['owner_pid'], meta.get('owner_created')) == 'alive'):
                db.execute('UPDATE events SET result=? WHERE id=?',
                           (json.dumps(dict(meta, **fields), ensure_ascii=False), row['id']))
                return
        raise RuntimeError('Pending task ownership not found')


def _capture_allowed(cfg, config_path, event, channel, *, pin=None):
    """One stamp check for a capture, per environment.

    Single channel keeps ``screen_capture`` against the live ``config.json``
    binding. Isolated mode has no single binding: the stamp belongs to the chat
    that produced it, so the verdict is read from that channel in the registry.
    """
    from cli_dispatcher.native_channel import screen_capture

    if cfg.get('gpt_channel_registry') != 'isolated':
        return screen_capture(event, channel)['allowed']
    from cli_dispatcher.gpt_channels import screen_channel_stamp

    return screen_channel_stamp(
        Path(config_path).resolve().parent, binding_id=event.get('binding_id'),
        binding_epoch=event.get('binding_epoch'), pin=pin)['allowed']


def admit_queued_capture(store, config_path, ledger, task):
    """Reconcile the exact Production capture before its newly claimed lane can execute."""
    from cli_dispatcher.native_channel import runtime_epoch
    from experiments.chrome_handoff.native_store import DISPATCH_AGE_MS, source_epoch_matches

    owner = os.getpid()
    created = process_creation(owner)
    if created is None:
        return 'inbox_owner_unverified'
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        cfg = read_config(config_path)
        channel = runtime_epoch(config_path, cfg, required=True)
        isolated = cfg.get('gpt_channel_registry') == 'isolated'
        row = db.execute('SELECT * FROM events WHERE id=?', (task.inbox_event_id,)).fetchone()
        if (row is None or row['response_id'] != task.source_id
                or row['state'] not in ('captured', 'pending')):
            return 'inbox_capture_unavailable'
        event = json.loads(row['envelope'])
        # Isolated: the store's single pin is not the identity of every chat. The
        # capture must instead carry the same pin as its own inbox row and as the
        # channel its binding names.
        same_origin = (event.get('chat_id') == row['pin'] and event.get('chat_id') == store.pin
                       if not isolated else event.get('chat_id') == row['pin'])
        if not same_origin:
            return 'inbox_capture_unavailable'
        if (not _capture_allowed(cfg, config_path, event, channel, pin=row['pin'])
                or event.get('binding_id') != task.gpt_binding
                or event.get('binding_epoch') != task.binding_epoch
                or event.get('native_received_at_ms') != task.received_at_ms
                or row['digest'] != hashlib.sha256(event['text'].encode('utf-8')).hexdigest()):
            return 'inbox_capture_changed'
        meta = event_result(row['result'])
        if row['state'] == 'pending':
            if (meta.get('route_task_id') != task.task_id
                    or meta.get('gpt_binding') != task.gpt_binding
                    or meta.get('binding_epoch') != task.binding_epoch
                    or meta.get('launching') or meta.get('executor_pid') or meta.get('unconfirmed_pid')):
                return 'inbox_execution_unverified'
            previous = (meta.get('owner_pid'), meta.get('owner_created'))
            if previous == (owner, created):
                return ''
            if process_identity_state(*previous) not in ('gone', 'reused'):
                return 'inbox_owner_unverified'
        else:
            if (abs(time.time() * 1000 - task.received_at_ms) > DISPATCH_AGE_MS
                    or not source_epoch_matches(db, event)):
                return 'inbox_capture_stale'
            meta.pop('dispatch_reason', None)
            meta['bridge_received_at_ms'] = time.time_ns() // 1_000_000
        # A queued task already passed the dispatcher. Complete its existing ledger/inbox handoff.
        remember(ledger, store.pin, task.source_id)
        meta.update(owner_pid=owner, owner_created=created, gpt_binding=task.gpt_binding,
                    binding_epoch=task.binding_epoch, project_id=task.project_id, chat_id=task.chat_id,
                    executor=task.executor, target=task.alias, route_task_id=task.task_id)
        db.execute("UPDATE events SET state='pending',result=? WHERE id=?",
                   (json.dumps(meta, ensure_ascii=False), row['id']))
    return ''


def recover_pending(store, hub, ledger, *, confirmed=None, queued=()):
    """Settle durable pending rows only when the previous execution is accounted for."""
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
            if process_identity_state(owner, meta.get('owner_created')) not in ('gone', 'reused'):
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
            if not (item or pid or meta.get('launching')) and (row['id'], row['response_id'], task_id) in queued:
                # The lane still owns an unstarted task. Its admission reconciles ownership.
                continue
            created = meta.get('executor_created') if pid == meta.get('executor_pid') else None
            if pid is not None and process_identity_state(pid, created) not in ('gone', 'reused'):
                continue
            terminal = status in ('answered', 'sent', 'refused', 'stopped', 'unavailable',
                                  'error', 'duplicate', 'quarantined', 'uncertain')
            queued_without_executor = (type(owner) is int and meta.get('executor') == 'codex'
                                       and not meta.get('launching'))
            if not (terminal or pid or queued_without_executor or evidence):
                continue
            if terminal:
                outcome = {'answered': 'sent', 'quarantined': 'uncertain'}.get(status, status)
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
        pid = meta.get('unconfirmed_pid') or meta.get('executor_pid')
        created = meta.get('executor_created') if pid == meta.get('executor_pid') else None
        if isinstance(task_id, str) and task_id and process_identity_state(pid, created) == 'alive':
            live.add(task_id)
    return live


def legacy_pending_tasks(config_path):
    """Find durable tasks whose previous inbox owner cannot be identified."""
    try:
        path, _ = inbox_location(config_path)
    except ValueError:
        return set()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
        rows = db.execute("SELECT result FROM events WHERE state='pending'").fetchall()
    return {task_id for (result,) in rows if (meta := event_result(result))
            and (task_id := meta.get('route_task_id')) and isinstance(task_id, str)
            and process_identity_state(meta.get('owner_pid'), meta.get('owner_created')) == 'unknown'}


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


def close_pending(config_path, ledger, event_id, response_id, *, reason, verify_inactive):
    """Close one unresolved pending row by explicit owner decision.

    The original envelope and result stay in the record. The row becomes
    ``abandoned`` and is never replayed or marked successful.
    """
    if type(event_id) is not int or event_id <= 0 or not isinstance(response_id, str) or not response_id:
        raise ValueError('Выберите точную запись входящей очереди')
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('Нужна явная причина закрытия')
    path, pin = inbox_location(config_path)
    with sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, timeout=3) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT pin,state,envelope,result FROM events WHERE id=? AND response_id=?',
                         (event_id, response_id)).fetchone()
        if row is None or row['state'] != 'pending':
            raise ValueError('Запись уже закрыта или изменилась. Обновите историю')
        event_pin = row['pin']
        if not isinstance(event_pin, str) or not event_pin:
            raise ValueError('Привязка записи или защита от повтора не подтверждена')
        original = _details(row)
        if 'manual_resolution' in original:
            raise ValueError('Нужно проверить исходную запись очереди')
        verify_inactive(original)
        if inbox_location(config_path) != (path, pin):
            raise ValueError('Привязка входящей очереди изменилась')
        saved = dict(original)
        saved['original_result'] = original
        saved['original_envelope'] = row['envelope']
        saved['manual_resolution'] = dict(outcome='abandoned', reason=reason.strip(),
                                          event_pin=event_pin, at_ms=time.time_ns()//1_000_000)
        db.execute("UPDATE events SET state='abandoned',result=? "
                   "WHERE id=? AND response_id=? AND state='pending'",
                   (json.dumps(saved, ensure_ascii=False), event_id, response_id))
    remember(ledger, event_pin, response_id)


def pending_verify_inactive(result):
    from bridge.send_journal.store import _pid_alive

    owner = result.get('owner_pid')
    if type(owner) is int and _pid_alive(owner):
        raise ValueError('Выход процесса владельца пока не подтверждён')
    pid = result.get('unconfirmed_pid') or result.get('executor_pid')
    if pid is not None and (type(pid) is not int or _pid_alive(pid)):
        raise ValueError('Выход процесса исполнителя пока не подтверждён')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=('close-pending',))
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--ledger', type=Path, required=True)
    parser.add_argument('--event-id', type=int, required=True)
    parser.add_argument('--response-id', required=True)
    parser.add_argument('--reason', required=True)
    parser.add_argument('--go', default='')
    args = parser.parse_args(argv)
    if args.go != 'OWNER-CLOSE-PENDING':
        parser.error('close_requires_explicit_owner_go:OWNER-CLOSE-PENDING')
    close_pending(args.config, args.ledger, args.event_id, args.response_id,
                  reason=args.reason, verify_inactive=pending_verify_inactive)
    print(json.dumps(dict(closed=args.event_id, state='abandoned', replay=False), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
