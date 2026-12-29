"""Compaction counters in the BRIDGE_RESULT header for CursorCLI tasks."""
from pathlib import Path

from cli_dispatcher.cursor_acp_store import compaction_metrics
from cli_dispatcher.gpt_return import RESULT_CLOSE, RESULT_OPEN, GptReturnQueue, format_return


def _observed(count, *, reliability='observed', reason='format_unverified'):
    return dict(count=count, reliability=reliability, reason=reason, available=True,
                session_id='a0000000-0000-4000-8000-000000000001', last_at=None)


def _confirmed(count):
    return _observed(count, reliability='confirmed', reason='')


def test_no_compactions_is_a_known_zero_not_unknown():
    metrics = compaction_metrics(_observed(0), _observed(0))
    assert metrics['total'] == 0 and metrics['during_task'] == 0
    # The zero keeps its own caveat instead of pretending to be proof.
    assert metrics['reason'] == 'format_unverified'


def test_counter_growth_is_the_difference_of_the_same_session():
    metrics = compaction_metrics(_confirmed(5), _confirmed(6))
    assert (metrics['total'], metrics['during_task']) == (6, 1)
    assert metrics['reason'] == ''


def test_unreadable_baseline_leaves_only_the_delta_unknown():
    metrics = compaction_metrics(None, _confirmed(6))
    assert metrics['total'] == 6 and metrics['during_task'] is None
    assert metrics['reason'] == 'baseline_missing'


def test_partial_reliability_is_not_presented_as_a_count():
    metrics = compaction_metrics(_observed(5, reliability='partial', reason='archive_mismatch'),
                                 _observed(6, reliability='partial', reason='archive_mismatch'))
    assert metrics['total'] == 6 and metrics['during_task'] == 1
    assert metrics['reliability'] == 'partial'


def test_unavailable_after_record_has_no_total():
    metrics = compaction_metrics(_confirmed(5), dict(available=False, count=None, reason='store_unavailable'))
    assert metrics['total'] is None and metrics['during_task'] is None
    assert metrics['reason'] == 'store_unavailable'


def test_session_change_keeps_total_and_drops_the_delta():
    metrics = compaction_metrics(_confirmed(5), _confirmed(2), same_session=False)
    assert metrics['total'] == 2 and metrics['during_task'] is None
    assert metrics['reason'] == 'session_changed'


def test_replaced_session_makes_both_fields_unknown():
    metrics = compaction_metrics(_confirmed(5), _confirmed(2), same_session=False, session_replaced=True)
    assert metrics['total'] is None and metrics['during_task'] is None
    assert metrics['reason'] == 'session_changed'


def test_decreasing_count_is_never_a_negative_delta():
    assert compaction_metrics(_confirmed(5), _confirmed(4))['during_task'] is None


def test_header_carries_both_fields_for_cursor_cli():
    payload = format_return(project_id='p', chat_id='c', task_id='t', alias='BridgeCursor',
                            text='ok', compactions=dict(total=6, during_task=1))
    assert payload.startswith(RESULT_OPEN) and payload.endswith(RESULT_CLOSE)
    assert 'context_compactions: 6' in payload
    assert 'compactions_during_task: 1' in payload
    assert 'compactions_note' not in payload
    # Identity lines stay byte-compatible with the installed extension receipt.
    header = payload.split('---\n', 1)[0]
    assert header == (f'{RESULT_OPEN}\nproject_id: p\nchat_id: c\ntask_id: t\nalias: BridgeCursor\n')
    assert 'context_compactions' not in header


def test_header_states_unknown_instead_of_a_fake_zero():
    payload = format_return(project_id='p', chat_id='c', task_id='t', alias='BridgeCursor',
                            text='ok', compactions=dict(total=None, during_task=None,
                                                        reason='baseline_missing'))
    assert 'context_compactions: unknown' in payload
    assert 'compactions_during_task: unknown' in payload
    assert 'compactions_note: baseline_missing' in payload


def test_detected_zero_is_printed_as_zero_with_its_caveat():
    payload = format_return(project_id='p', chat_id='c', task_id='t', alias='BridgeCursor',
                            text='ok', compactions=dict(total=0, during_task=0,
                                                        reason='format_unverified'))
    assert 'context_compactions: 0' in payload
    assert 'compactions_during_task: 0' in payload
    assert 'compactions_note: format_unverified' in payload


def test_other_executors_keep_the_previous_envelope():
    payload = format_return(project_id='p', chat_id='c', task_id='t', alias='Codex', text='ok')
    assert 'context_compactions' not in payload and 'compactions_during_task' not in payload


def test_queue_stores_the_counters_only_when_given(tmp_path: Path):
    queue = GptReturnQueue(tmp_path / 'ret')
    item = queue.record_completed_answer(project_id='p', chat_id='c', task_id='t1', alias='BridgeCursor',
                                         gpt_binding='b', text='ok',
                                         compactions=dict(total=6, during_task=1))
    assert item['payload'].count('context_compactions: 6') == 1
    plain = queue.record_completed_answer(project_id='p', chat_id='c', task_id='t2', alias='Codex',
                                          gpt_binding='b', text='ok')
    assert 'context_compactions' not in plain['payload']


def test_old_stored_result_without_note_stays_readable(tmp_path: Path):
    """Historical payloads keep their exact two lines; nothing is rewritten."""
    queue = GptReturnQueue(tmp_path / 'ret')
    item = queue.record_completed_answer(project_id='p', chat_id='c', task_id='old', alias='BridgeCursor',
                                         gpt_binding='b', text='old answer',
                                         compactions=dict(total=3, during_task=None))
    assert 'context_compactions: 3' in item['payload']
    assert 'compactions_during_task: unknown' in item['payload']
    assert 'compactions_note' not in item['payload']
