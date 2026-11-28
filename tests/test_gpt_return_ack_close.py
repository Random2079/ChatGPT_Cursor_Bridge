"""Audited GPT-return ACK timeout close. Temporary journals only; no live files."""
import json
import sqlite3

import pytest

from test_auto_transfer_close import setup as base, record, lane
from cli_dispatcher import auto_transfer_close as module
from cli_dispatcher.auto_transfer import OfflineAutoTransfer, OfflineMailbox, sha
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.desktop_service import DesktopService, DesktopApi


RETURN_TEXT = 'BRIDGE_OK c47e29b801f64aa5b3d09c728ef1456a'
COMMAND = 'Ответь ровно одной строкой:\n\n' + RETURN_TEXT
PIN = '6af2fef3-3c7c-83ed-80c8-b1e374a3d37f'
ACK = 'ChatGPT phase=ack: CDP result lost (budget=2.00s); refuse retry (Uncaught)'


@pytest.fixture
def gpt(base, monkeypatch):
    s = base
    cursor_id = 'cursor-' + s.op[:16]
    case = dict(
        attempt_id=s.op, task_id=s.task, message_id='native-message',
        cursor_attempt_id=cursor_id, payload=RETURN_TEXT, payload_sha256=sha(RETURN_TEXT),
        source_identity='acp:bridge|hidden',
        recipient_identity='chatgpt|pin=' + PIN,
        exception_prefix='ChatGPT phase=ack: CDP result lost',
    )
    monkeypatch.setattr(module, 'GPT_RETURN_ACK_CASE', case)
    with sqlite3.connect(s.journal) as db:
        db.row_factory = sqlite3.Row
        row = dict(db.execute('SELECT * FROM send_operations WHERE operation_id=?', (s.op,)).fetchone())
        db.execute(
            'UPDATE send_operations SET source_identity=?, recipient_identity=?, send_payload=?, '
            'raw_source_response=?, exception_text=?, result=?, phase=? WHERE operation_id=?',
            (case['source_identity'], case['recipient_identity'], RETURN_TEXT,
             'acp-' + cursor_id + '\n' + RETURN_TEXT, ACK, 'uncertain', 'inflight', s.op))
        row.update(operation_id=cursor_id, phase='resolved', result='ok', manual_outcome=None,
                   send_payload=COMMAND, raw_source_response='native-message\n@Cursor\n' + COMMAND,
                   source_identity='chatgpt|pin=' + PIN, recipient_identity='acp:bridge|hidden',
                   exception_text='', source_message_id='cursor-native')
        db.execute('INSERT INTO send_operations (' + ','.join(row) + ') VALUES ('
                   + ','.join('?' for _ in row) + ')', list(row.values()))
    data = lane(s)
    data.update(recipient='GPT', dispatch=cursor_id, cli_launched_operation_id=s.task,
                command_sha256=sha(COMMAND), error='',
                used_payloads=[sha(COMMAND)],
                history=[dict(event='owner_consent', operation_id=s.task),
                         dict(event='consume', message_id='native-message'),
                         dict(event='sending_cursor', attempt=cursor_id)],
                unsent_resolution=dict(task_id='other-old-task', attempt_id='other-attempt',
                                       payload_sha256='dead', journal_note='stale'),
                blocked_resolution=dict(task_id='other-old-task'))
    write_state(s.path, json.dumps(data))
    s.cursor_id = cursor_id
    s.command = COMMAND
    s.return_text = RETURN_TEXT
    s.cursor_before = _row(s.journal, cursor_id)
    s.new = lambda: module.UnsentClosure(
        s.path, s.journal, lambda: pytest.fail('No chat selection'),
        lambda *_: pytest.fail('No CDP'), s.close.guard, gpt_return_attempt_id=s.op)
    s.close = s.new()
    monkeypatch.setattr('subprocess.Popen', lambda *_a, **_k: pytest.fail('No CLI'))
    return s


def _row(journal, op):
    db = sqlite3.connect(journal); db.row_factory = sqlite3.Row
    try:
        return dict(db.execute('SELECT * FROM send_operations WHERE operation_id=?', (op,)).fetchone())
    finally:
        db.close()


def test_prepare_readonly_confirm_keeps_result_and_unblocks(gpt):
    s = gpt
    before = (s.path.read_bytes(), s.journal.read_bytes())
    original = record(s)
    preview = s.close.prepare()
    assert before == (s.path.read_bytes(), s.journal.read_bytes())
    assert preview['kind'] == 'gpt_return_ack' and preview['result_text'] == RETURN_TEXT
    assert 'не был нажат' not in preview['summary'].lower()
    with pytest.raises(ValueError):
        s.close.confirm(preview['preview_id'], False)
    assert before == (s.path.read_bytes(), s.journal.read_bytes())
    result = s.close.confirm(preview['preview_id'], True)
    data = lane(s); rec = record(s)
    assert result['closure_outcome'] == 'abandoned' and rec['result'] == 'abandoned'
    assert rec['manual_outcome'] == 'abandoned' and rec['result'] != 'not_attempted'
    assert rec['manual_note'].startswith('auto_transfer_gpt_return_ack_v1:')
    assert rec['send_payload'] == original['send_payload'] == RETURN_TEXT
    assert rec['exception_text'] == original['exception_text']
    assert data['return_text'] == RETURN_TEXT and data['gpt_return_status'] == 'unconfirmed'
    assert data['state'] == 'stopped' and {s.task, s.op} <= set(data['abandoned_operation_ids'])
    assert s.cursor_id not in data['abandoned_operation_ids']
    assert sha(RETURN_TEXT) in data['used_payloads'] and sha(s.command) in data['used_payloads']
    assert data['history'][:3] == [
        dict(event='owner_consent', operation_id=s.task),
        dict(event='consume', message_id='native-message'),
        dict(event='sending_cursor', attempt=s.cursor_id)]
    assert any(h.get('event') == 'owner_closed_unconfirmed_gpt_return' for h in data['history'])
    assert _row(s.journal, s.cursor_id) == s.cursor_before
    engine = OfflineAutoTransfer(s.path.parent, OfflineMailbox('offline:gpt'), OfflineMailbox('offline:cursor'))
    try:
        with pytest.raises(ValueError):
            engine.prepare('@Cursor\n' + s.command)
        snap = engine.prepare('@Cursor\nindependent new task')
        assert snap['preview'] and snap['state'] == 'stopped'
        assert engine.journal.find_blocking_operation() is None
    finally:
        engine.close()


@pytest.mark.parametrize('change', ['wrong_id', 'task', 'cursor_result', 'dispatch', 'history', 'payload', 'not_attempted'])
def test_mismatch_or_false_not_attempted_keeps_uncertain(gpt, change):
    s = gpt; data = lane(s)
    if change == 'wrong_id':
        s.close.gpt_return_attempt_id = 'different'
    if change == 'task':
        data['operation_id'] = 'other'
    if change == 'dispatch':
        data['dispatch'] = 'other-cursor'
    if change == 'history':
        data['history'] = [h for h in data['history'] if h.get('event') != 'sending_cursor']
    if change == 'payload':
        with sqlite3.connect(s.journal) as db:
            db.execute('UPDATE send_operations SET send_payload=? WHERE operation_id=?', ('other', s.op))
    if change == 'not_attempted':
        with sqlite3.connect(s.journal) as db:
            db.execute('UPDATE send_operations SET result=? WHERE operation_id=?', ('not_attempted', s.op))
    if change == 'cursor_result':
        with sqlite3.connect(s.journal) as db:
            db.execute('UPDATE send_operations SET result=? WHERE operation_id=?', ('uncertain', s.cursor_id))
    write_state(s.path, json.dumps(data))
    before = (s.path.read_bytes(), s.journal.read_bytes())
    with pytest.raises(ValueError):
        s.close.prepare()
    assert before == (s.path.read_bytes(), s.journal.read_bytes())
    assert record(s)['result'] in ('uncertain', 'not_attempted')


def test_service_rpc_requires_consent_and_does_not_send(gpt, monkeypatch):
    s = gpt
    monkeypatch.setattr('bridge.cdp.launch.list_cursor_processes', lambda: [])
    service = DesktopService(s.path.parent.parent, [], lambda *_: pytest.fail('No provider'), '',
                             is_fixture=False, chrome_session_id='gpt')
    monkeypatch.setattr(service, '_extension_config', lambda: None)
    service.auto_unsent_close = s.close
    s.close.guard = service._unsent_close_guard
    api = DesktopApi(service)
    try:
        state = api.get_auto_transfer_live_state()['data']
        assert state['transfer_source'] == 'extension'
        assert 'unsent_close_kind' not in state  # The old CDP record is not part of the extension queue.
        p = api.prepare_auto_transfer_unsent(); assert p['ok'], p
        assert p['data']['kind'] == 'gpt_return_ack'
        assert record(s)['result'] == 'uncertain'
        assert not api.finish_auto_transfer_unsent(p['data']['preview_id'], False)['ok']
        assert record(s)['result'] == 'uncertain'
        result = api.finish_auto_transfer_unsent(p['data']['preview_id'], True)
        assert result['ok'], result
        assert lane(s)['state'] == 'stopped' and record(s)['result'] == 'abandoned'
        assert lane(s)['return_text'] == RETURN_TEXT
        assert _row(s.journal, s.cursor_id)['result'] == 'ok'
    finally:
        service.close()
