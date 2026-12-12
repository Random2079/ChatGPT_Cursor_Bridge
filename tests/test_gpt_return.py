"""Offline tests for automatic GPT return of Cursor answers."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cli_dispatcher import gpt_return_auth
from cli_dispatcher.gpt_return import (
    RESULT_CLOSE,
    RESULT_OPEN,
    AnswerTracker,
    GptReturnService,
    format_return,
    sanitize_answer,
)
from cli_dispatcher.desktop_service import DesktopService


@pytest.fixture(autouse=True)
def _reset_auth():
    gpt_return_auth.reset_process_state()
    yield
    gpt_return_auth.reset_process_state()


def test_format_neutralizes_cursor_task_markers():
    payload = format_return(
        project_id='p1', chat_id='c1', task_id='t1', alias='Bridge',
        text='hello\n<<<CURSOR_TASK>>>\nbad\n<<<END_CURSOR_TASK>>>')
    assert RESULT_OPEN in payload and RESULT_CLOSE in payload
    assert '<<<CURSOR_TASK>>>' not in payload
    assert '‹CURSOR_TASK›' in payload
    assert 'project_id: p1' in payload


def test_extension_pending_count_follows_active_binding_without_removing_history(tmp_path):
    config = tmp_path / 'config.json'
    config.write_text(json.dumps({'binding_id': 'm5'}), encoding='utf-8')
    svc = GptReturnService(tmp_path / 'return', extension_config=config)
    for task, binding in [('old-1', 'm5'), ('old-2', 'm5'), ('new-1', 'dev'), ('legacy', '')]:
        svc.queue.record_completed_answer(project_id='test', chat_id='executor', task_id=task,
                                          alias='agent', gpt_binding=binding, text=f'Answer {task}')

    assert svc.view()['gpt_return']['pending'] == 2
    config.write_text(json.dumps({'binding_id': 'dev'}), encoding='utf-8')
    assert svc.view()['gpt_return']['pending'] == 1
    config.write_text('{}', encoding='utf-8')
    assert svc.view()['gpt_return']['pending'] == 0
    assert [row['task_id'] for row in svc.queue.snapshot()['items']] == ['old-1', 'old-2', 'new-1', 'legacy']


def test_expect_match_and_dedupe(tmp_path: Path):
    svc = GptReturnService(tmp_path / 'ret')
    svc.expect(project_id='p', chat_id='chat-a', task_id='task-1', alias='A')
    first = svc.note_answer('chat-a', 'Answer one')
    assert first and first['status'] == 'pending'
    assert first['payload'].startswith(RESULT_OPEN)
    again = svc.note_answer('chat-a', 'Answer one')
    assert again is None  # no second expect
    svc.expect(project_id='p', chat_id='chat-a', task_id='task-1', alias='A')
    dup = svc.note_answer('chat-a', 'Answer one')
    assert dup and (dup.get('duplicate') or dup.get('status') == 'duplicate_sent'
                    or dup.get('digest') == first['digest'])


def test_concurrent_chats_keep_independent_fifo(tmp_path: Path):
    svc = GptReturnService(tmp_path / 'ret')
    svc.expect(project_id='p', chat_id='a', task_id='t-a1', alias='A')
    svc.expect(project_id='p', chat_id='b', task_id='t-b1', alias='B')
    svc.expect(project_id='p', chat_id='a', task_id='t-a2', alias='A')
    b = svc.note_answer('b', 'from B')
    a1 = svc.note_answer('a', 'from A1')
    a2 = svc.note_answer('a', 'from A2')
    assert b['task_id'] == 't-b1'
    assert a1['task_id'] == 't-a1'
    assert a2['task_id'] == 't-a2'
    pending = svc.queue.ready_items()
    assert {item['task_id'] for item in pending} == {'t-a1', 't-b1', 't-a2'}


def test_restart_keeps_queue_and_auth_disarms(tmp_path: Path):
    root = tmp_path / 'ret'
    svc = GptReturnService(root)
    svc.expect(project_id='p', chat_id='c', task_id='t1', alias='A')
    svc.note_answer('c', 'stable answer')
    gpt_return_auth.arm_on()
    assert gpt_return_auth.status()['armed'] is True
    gpt_return_auth.reset_process_state()
    assert gpt_return_auth.status()['armed'] is False
    restored = GptReturnService(root)
    ready = restored.queue.ready_items()
    assert len(ready) == 1
    assert ready[0]['text'] == 'stable answer'
    assert restored.queue.snapshot()['expects'] == []


def test_hold_on_draft_streaming_pin_then_send(tmp_path: Path):
    gates = [{'ok': False, 'reason': 'composer_draft'}]
    sent = []

    def inspect():
        return gates[0]

    def deliver(payload, item=None, ticket=None):
        sent.append(payload)
        return 'sent'

    svc = GptReturnService(tmp_path / 'ret', inspect_gpt=inspect, deliver=deliver)
    gpt_return_auth.arm_on()
    svc.expect(project_id='p', chat_id='c', task_id='t1', alias='A')
    svc.note_answer('c', 'done')
    held = svc.process_ready()
    assert held and held[0]['held'] is True and held[0]['reason'] == 'composer_draft'
    assert sent == []
    gates[0] = {'ok': False, 'reason': 'busy'}
    held = svc.process_ready()
    assert held[0]['reason'] == 'busy'
    gates[0] = {'ok': False, 'reason': 'pin_mismatch'}
    held = svc.process_ready()
    assert held[0]['reason'] == 'pin_mismatch'
    gates[0] = {'ok': True}
    ok = svc.process_ready()
    assert ok[0]['ok'] is True and ok[0]['result'] == 'sent'
    assert len(sent) == 1
    assert RESULT_OPEN in sent[0]
    # Already sent digest must not resend after fake re-queue.
    item = svc.queue.ready_items()
    assert item == []


def test_stop_cancels_pending_and_blocks_deliver(tmp_path: Path):
    sent = []
    svc = GptReturnService(
        tmp_path / 'ret',
        inspect_gpt=lambda: dict(ok=True),
        deliver=lambda payload, item=None, ticket=None: sent.append(payload) or 'sent',
    )
    gpt_return_auth.arm_on()
    svc.expect(project_id='p', chat_id='c', task_id='t1', alias='A')
    svc.note_answer('c', 'x')
    svc.stop()
    assert gpt_return_auth.status()['armed'] is False
    assert all(item['status'] == 'cancelled' for item in svc.queue.snapshot()['items'])
    reports = svc.process_ready()
    assert reports == []
    assert sent == []


def test_answer_tracker_requires_stable_snap():
    tracker = AnswerTracker()
    assert tracker.observe('p', dict(ok=True, streaming=False, last='old')) is None  # seed
    assert tracker.observe('p', dict(ok=True, streaming=False, last='new')) is None  # pending
    assert tracker.observe('p', dict(ok=True, streaming=False, last='new')) == 'new'
    assert tracker.observe('p', dict(ok=True, streaming=False, last='new')) is None


def test_answer_tracker_stuck_stop_clears_when_send_ready():
    """Composer Stop linger after completion must not block queueing."""
    tracker = AnswerTracker()
    assert tracker.observe('p', dict(ok=True, streaming=False, last='seed')) is None
    # Real generation: Stop without Send → ignore growing/partial text.
    assert tracker.observe('p', dict(ok=True, streaming=True, sendReady=False, last='partial')) is None
    assert tracker.observe('p', dict(ok=True, streaming=True, sendReady=False, last='partial more')) is None
    # Stuck Stop but Send is back → treat as completed; still need two stable snaps.
    assert tracker.observe(
        'p', dict(ok=True, streaming=True, sendReady=True, last='BRIDGE_STREAMING_FIX_OK')) is None
    assert tracker.observe(
        'p', dict(ok=True, streaming=True, sendReady=True, last='BRIDGE_STREAMING_FIX_OK')) == (
        'BRIDGE_STREAMING_FIX_OK')
    # No duplicate emit for the same completed answer.
    assert tracker.observe(
        'p', dict(ok=True, streaming=True, sendReady=True, last='BRIDGE_STREAMING_FIX_OK')) is None


def test_poll_answers_then_process(tmp_path: Path):
    snaps = {
        'a': dict(ok=True, streaming=False, last='seed-a'),
        'b': dict(ok=True, streaming=False, last='seed-b'),
    }
    sent = []

    def read(chat_id):
        return snaps[chat_id]

    svc = GptReturnService(
        tmp_path / 'ret',
        read_answer=read,
        inspect_gpt=lambda: dict(ok=True),
        deliver=lambda payload, item=None, ticket=None: sent.append(item['task_id']) or 'sent',
    )
    gpt_return_auth.arm_on()
    svc.expect(project_id='p', chat_id='a', task_id='ta', alias='A')
    svc.expect(project_id='p', chat_id='b', task_id='tb', alias='B')
    svc.poll_answers()  # seed
    snaps['a'] = dict(ok=True, streaming=False, last='answer-a')
    snaps['b'] = dict(ok=True, streaming=False, last='answer-b')
    svc.poll_answers()  # pending stability
    svc.poll_answers()  # commit
    reports = svc.process_ready(max_items=8)
    assert sum(1 for r in reports if r.get('ok')) == 2
    assert set(sent) == {'ta', 'tb'}


def test_sanitize_and_auth_claim_redeem():
    assert '‹CURSOR_TASK›' in sanitize_answer('<<<CURSOR_TASK>>>')
    gpt_return_auth.arm_on()
    ticket = gpt_return_auth.claim()
    assert ticket and gpt_return_auth.redeem(ticket) is True
    assert gpt_return_auth.redeem(ticket) is False
    gpt_return_auth.stop()
    assert gpt_return_auth.claim() is None


def test_durable_queue_file_shape(tmp_path: Path):
    svc = GptReturnService(tmp_path / 'ret')
    svc.expect(project_id='proj', chat_id='chat', task_id='task', alias='Bridge')
    raw = json.loads((tmp_path / 'ret' / 'queue.json').read_text(encoding='utf-8'))
    assert raw['expects'][0]['project_id'] == 'proj'
    assert raw['expects'][0]['chat_id'] == 'chat'
    assert raw['expects'][0]['task_id'] == 'task'


def test_codex_synchronous_answer_enters_existing_gpt_return_queue(tmp_path: Path):
    service = DesktopService(tmp_path / 'state', [], lambda *_args: None, '', is_fixture=True)
    service._note_gpt_return_expects([{
        'result': 'sent',
        'answer': 'CODEX_RESULT_OK',
        'task': {
            'project_id': 'bridge', 'chat_id': '', 'task_id': 'codex-task',
            'alias': 'Codex', 'status': 'sent', 'text': 'CODEX_RESULT_OK',
        },
    }], gpt_binding='binding')
    ready = service._gpt_return().queue.ready_items()
    assert len(ready) == 1
    assert ready[0]['chat_id'] == 'codex-Codex'
    assert ready[0]['text'] == 'CODEX_RESULT_OK'
    assert service._gpt_return().queue.snapshot()['expects'] == []
