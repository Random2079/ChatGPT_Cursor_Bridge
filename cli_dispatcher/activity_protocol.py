"""Allowlisted activity fields from executor protocols, before UI projection."""

_ITEM_EVENTS = {'item.started', 'item.updated', 'item.completed'}
_CODEX_OPERATIONS = {
    'command_execution', 'file_change', 'mcp_tool_call', 'web_search',
    'tool_call', 'dynamic_tool_call', 'collab_tool_call',
}
_STATES = {'pending', 'in_progress', 'completed', 'failed', 'declined',
           'cancelled', 'interrupted', 'unconfirmed'}


def _objects(value):
    if isinstance(value, list):
        return (entry for entry in value[:32] if isinstance(entry, dict))
    return ()


def _strings(row, *fields):
    return {key: row[key] for key in fields if isinstance(row.get(key), str) and row[key].strip()}


def codex_item_activity(event):
    if event.get('type') not in _ITEM_EVENTS:
        return None
    item = event.get('item')
    if not isinstance(item, dict):
        return None
    kind, identifier = item.get('type'), item.get('id')
    if not isinstance(kind, str) or not valid_id(identifier):
        return None
    base = dict(protocol='codex_jsonl', type=kind, operation_id=identifier)
    if kind in _CODEX_OPERATIONS:
        status = item.get('status')
        # A terminal frame denotes an outcome; rich items report its exact status.
        if not isinstance(status, str) or status not in _STATES:
            status = 'unconfirmed' if event['type'] == 'item.completed' else 'in_progress'
        row = dict(base, state=status, **_strings(item, 'command', 'query', 'tool', 'server'))
        if type(item.get('exit_code')) is int:
            row['exit_code'] = item['exit_code']
        changes = [_strings(entry, 'path', 'kind') for entry in _objects(item.get('changes'))]
        changes = [entry for entry in changes if 'path' in entry]
        if changes:
            row.update(changes=changes, paths=[entry['path'] for entry in changes])
        return row
    if kind == 'todo_list' and isinstance(item.get('items'), list):
        steps = [dict(text=step['text'], state='completed' if step.get('completed') is True else 'pending')
                 for step in _objects(item['items']) if isinstance(step.get('text'), str)]
        return dict(base, type='plan', steps=steps)
    if kind in ('agent_message', 'reasoning', 'error'):
        # Codex exec reasoning.text is the published summary. Never keep other fields.
        field = 'message' if kind == 'error' else 'text'
        if isinstance(item.get(field), str) and item[field].strip():
            return dict(base, type={'reasoning': 'reasoning_summary', 'agent_message': 'message',
                                    'error': 'error'}[kind], text=item[field],
                        **_strings(item, 'phase'))
    return None


def valid_id(value):
    return isinstance(value, str) and 0 < len(value) <= 256


def acp_update_activity(update):
    kind = update.get('sessionUpdate')
    base = dict(protocol='cursor_acp')
    if kind == 'agent_message_chunk':
        content = update.get('content')
        if isinstance(content, dict) and (fields := _strings(content, 'text')):
            return dict(base, type='message', **fields)
    if kind == 'plan' and isinstance(update.get('entries'), list):
        steps = []
        for entry in _objects(update['entries']):
            text = entry.get('content')
            if isinstance(text, str):
                steps.append(dict(text=text, state=entry.get('status')
                                  if entry.get('status') in ('pending', 'in_progress', 'completed')
                                  else 'unknown', **_strings(entry, 'priority')))
        return dict(base, type='plan', steps=steps)
    if kind not in ('tool_call', 'tool_call_update') or not valid_id(update.get('toolCallId')):
        return None
    row = dict(base, type='tool', operation_id=update['toolCallId'], **_strings(update, 'title', 'kind'))
    status = update.get('status')
    if isinstance(status, str) and status in _STATES:
        row['state'] = status
    elif kind == 'tool_call':
        row['state'] = 'pending'
    paths = [entry['path'] for entry in _objects(update.get('locations')) if _strings(entry, 'path')]
    raw = update.get('rawInput')
    if isinstance(raw, dict):
        command = next(iter(_strings(raw, 'command', 'cmd', 'script').values()), '')
        if command:
            row['command'] = command
        if not paths and _strings(raw, 'path'):
            paths = [raw['path']]
    if paths:
        row['paths'] = paths
    return row
