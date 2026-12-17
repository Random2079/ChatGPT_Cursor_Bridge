"""Read-only projection of capture, dispatch, execution and return evidence."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from experiments.chrome_handoff.capture_trace import REASONS, identifier, read_trace
from experiments.chrome_handoff.native_store import event_result

STATUS_CODE = re.compile(r'[a-z][a-z0-9_]{0,79}\Z')
CONTROL_ID = re.compile(r'bridge-control-[a-f0-9]{32}\Z')
OUTCOMES = REASONS | frozenset('''
    captured pending sent expired stopped abandoned uncertain refused error unavailable duplicate
    disarmed completed answered delivered archived queued running sending not_attempted
    held_busy held_draft held_pin held_streaming held_editor
    budget_exhausted roster source_conflict_or_stop one_shot_required journal_unavailable
    journal_pending_or_uncertain already_seen_by_other_source source_or_content_changed event_expired
    invalid_command executor_retargeted control_unavailable unknown_target executor_busy visual_requires_codex
    model_requires_cli_target recipient_not_selected cursor_unverified cursor_retargeted
    cursor_cli_ready cursor_cli_missing queued_on_agent bridge_agent_control bridge_agent_control_refused
    bridge_agents_roster executor_interrupted_before_final_report preflight_draft_cleanup_unverified
    gpt_return_queued extension_receipt manually_delivered manual_delivery_unconfirmed return_bridge_busy
    return_connection_lost send_receipt_timeout matched_task_id user_prefix_changed user_turn_text_mismatch
    preflight_composer_text_mismatch draft_or_composition attachment_not_ready send_user_scroll
    attachment_upload_failed return_attempt_already_committed_or_unavailable
'''.split())


def _json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _code(value):
    return value if isinstance(value, str) and STATUS_CODE.fullmatch(value) else ''


def _outcome(value):
    return value if isinstance(value, str) and value in OUTCOMES else 'unclassified' if value else ''


def _task_id(value):
    if isinstance(value, str) and CONTROL_ID.fullmatch(value):
        return value
    return identifier(value)


def _control_id(pin, response):
    return 'bridge-control-' + hashlib.sha256(f'{pin}\0{response}'.encode()).hexdigest()[:32]


def _inbox_rows(path, key, *, by_number, document):
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=.25)) as db:
        db.row_factory = sqlite3.Row
        db.create_function('control_task', 2, _control_id, deterministic=True)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        found = []
        for table in ('events', 'events_archive'):
            if table not in tables:
                continue
            meta = "CASE WHEN json_valid(result) THEN result ELSE '{}' END"
            if by_number:
                condition = 'id = ?'
            elif document:
                condition = "json_extract(CASE WHEN json_valid(envelope) THEN envelope ELSE '{}' END, '$.document_id') = ?"
            elif CONTROL_ID.fullmatch(key):
                condition = f"json_extract({meta}, '$.reason') IN ('bridge_agent_control', 'bridge_agent_control_refused') AND control_task(pin,response_id) = ?"
            else:
                condition = f"(response_id = ?1 OR json_extract({meta}, '$.route_task_id') = ?1)"
            found.extend(db.execute(f'''SELECT id,pin,response_id,state,envelope,result FROM {table}
                                        WHERE {condition} ORDER BY id DESC LIMIT 50''', (key,)))
    return found


def _project_row(row):
    meta = event_result(row['result'])
    envelope = event_result(row['envelope'])
    response = identifier(row['response_id'])
    task = _task_id(meta.get('route_task_id'))
    if not task and meta.get('reason') in ('bridge_agent_control', 'bridge_agent_control_refused'):
        task = _control_id(row['pin'], row['response_id'])
    if not task and row['state'] == 'sent':
        task = response  # Legacy direct route.
    return dict(inbox_id=row['id'], response_id=response, task_id=task,
                document_id=identifier(envelope.get('document_id')),
                binding_id=identifier(envelope.get('binding_id') or meta.get('gpt_binding')),
                status=_outcome(row['state']),
                reason=_outcome(meta.get('reason')),
                dispatch_reason=_outcome(meta.get('dispatch_reason')),
                dispatch_refusals=[dict(at_ms=item.get('at_ms'), reason=_outcome(item.get('reason')))
                                   for item in meta.get('dispatch_refusals', [])[-32:]
                                   if isinstance(item, dict) and type(item.get('at_ms')) is int],
                stages_ms={key: value for source, keys in (
                    (envelope, ('completed_at_ms', 'detected_at_ms', 'native_received_at_ms')),
                    (meta, ('bridge_received_at_ms', 'delivery_returned_at_ms', 'expired_at_ms')))
                           for key in keys if type(value := source.get(key)) is int})


def capture_route(config_path, state_dir, selector=''):
    config = _json(Path(config_path))
    report = dict(events=[], inbox=[], tasks={}, returns=[])
    if not isinstance(config, dict) or not isinstance(config.get('inbox'), str):
        return dict(report, error='capture_config_unavailable')
    inbox, state = Path(config['inbox']), Path(state_dir)
    key = str(selector).strip().lower()[:100]
    document = key.startswith('doc:')
    number = re.fullmatch(r'#[1-9][0-9]{0,14}', key)
    value = int(key[1:]) if number else identifier(key[4:]) if document else _task_id(key)
    if key and not value:
        return dict(report, error='invalid_capture_selector')
    errors = []
    if value:
        try:
            report['inbox'] = [_project_row(row) for row in
                               _inbox_rows(inbox, value, by_number=bool(number), document=document)]
        except (OSError, ValueError, sqlite3.Error):
            errors.append('inbox_unavailable')
    try:
        if report['inbox'] and not document:
            seen = set()
            for row in report['inbox']:
                for event in read_trace(inbox, row['response_id'], document=row['document_id'],
                                        binding=row['binding_id'], inbox_id=row['inbox_id'], limit=512):
                    signature = tuple(event.values())
                    if signature not in seen:
                        seen.add(signature)
                        report['events'].append(event)
        elif number:
            report['events'] = read_trace(inbox, inbox_id=value, limit=512)
        elif not (key and CONTROL_ID.fullmatch(key)):
            report['events'] = read_trace(inbox, '' if document else value,
                                          document=value if document else '', limit=512 if key else 40)
        report['events'].sort(key=lambda row: row['at_ms'], reverse=not key)
    except (OSError, sqlite3.Error):
        errors.append('capture_trace_unavailable')
    ids = {row['task_id'] for row in report['inbox'] if row['task_id']}
    if value and not number and not document:
        ids.add(value)
    for task in sorted(ids):
        activity_path = state / 'multi_agent' / 'activity' / 'tasks' / (task + '.json')
        activity = _json(activity_path)
        ticks = [row['at_ms'] for row in (activity.get('items') or [])
                 if isinstance(row, dict) and type(row.get('at_ms')) is int] if isinstance(activity, dict) else []
        if ticks:
            report['tasks'][task] = dict(first_recorded_activity_ms=min(ticks), last_recorded_activity_ms=max(ticks))
        for path in (state / 'multi_agent' / 'results').glob('*/' + task + '.json'):
            data = _json(path)
            if isinstance(data, dict):
                report['tasks'].setdefault(task, {}).update(status=_outcome(data.get('status')),
                    reason=_outcome(data.get('detail')),
                    finished_at=data.get('stored_at') if type(data.get('stored_at')) in (int, float) else None)
                break
    if ids:
        queue = _json(state / 'gpt_return' / 'queue.json')
        for item in (queue or {}).get('items', []) if isinstance(queue, dict) else ():
            if isinstance(item, dict) and item.get('task_id') in ids:
                details = item.get('extension_diagnostics') or {}
                events = details.get('events') or {}
                report['returns'].append(dict(
                    task_id=item['task_id'], status=_outcome(item.get('status')), reason=_outcome(item.get('detail')),
                    queued_at=item.get('created_at') if type(item.get('created_at')) in (int, float) else None,
                    updated_at=item.get('updated_at') if type(item.get('updated_at')) in (int, float) else None,
                    stages_ms={_code(k): v for k, v in (item.get('extension_timing_ms') or {}).items()
                               if type(v) is int and _code(k)},
                    document_events={_code(k): dict(at_ms=event.get('at_ms'), reason=_outcome(event.get('reason')))
                                     for k, event in events.items() if _code(k) and isinstance(event, dict)
                                     and type(event.get('at_ms')) is int}))
    if errors:
        report['errors'] = errors
    return report


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('work/chrome-handoff-install/config.json'))
    parser.add_argument('--state', type=Path, required=True, help='Bridge runtime/state directory')
    parser.add_argument('selector', nargs='?', default='', help='response_id, task_id, #inbox_id or doc:document_id')
    args = parser.parse_args()
    print(json.dumps(capture_route(args.config, args.state, args.selector), ensure_ascii=False, indent=2))
