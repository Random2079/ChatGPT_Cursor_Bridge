"""B-IMG.6: notification modes — pure policy plus a no-focus Windows boundary."""
from __future__ import annotations

import base64
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher import delivery_notify as dn


# ---------------- pure policy ----------------

@pytest.mark.parametrize('mode,important,intermediate,expected', [
    ('all', False, False, True),
    ('all', True, False, True),
    ('all', False, True, False),        # interim is never announced
    ('all', True, True, False),
    ('important', False, False, False),  # only important
    ('important', True, False, True),
    ('important', True, True, False),
    ('off', True, False, False),        # off is off
    ('off', False, False, False),
])
def test_should_notify_matrix(mode, important, intermediate, expected):
    assert dn.should_notify(mode, important=important, intermediate=intermediate) is expected


def test_default_mode_is_important(tmp_path: Path):
    assert dn.load_mode(tmp_path) == 'important'


def test_mode_roundtrip(tmp_path: Path):
    assert dn.save_mode(tmp_path, 'all') == 'all'
    assert dn.load_mode(tmp_path) == 'all'
    assert dn.save_mode(tmp_path, 'off') == 'off'
    assert dn.load_mode(tmp_path) == 'off'


def test_unknown_mode_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match='unknown_notification_mode'):
        dn.save_mode(tmp_path, 'sometimes')


def test_mode_and_important_aliases_coexist(tmp_path: Path):
    dn.save_mode(tmp_path, 'all')
    dn.save_important_aliases(tmp_path, ['Codex', 'SubRipper'])
    assert dn.load_mode(tmp_path) == 'all'
    assert dn.is_important(tmp_path, 'codex') is True
    assert dn.is_important(tmp_path, 'other') is False
    # changing mode must not wipe the alias list
    dn.save_mode(tmp_path, 'off')
    assert dn.is_important(tmp_path, 'Codex') is True


def test_important_defaults_to_empty(tmp_path: Path):
    assert dn.load_important_aliases(tmp_path) == set()
    assert dn.is_important(tmp_path, 'anything') is False


def test_corrupt_state_falls_back_to_default(tmp_path: Path):
    (tmp_path / dn.STATE_FILE).write_text('{not json', encoding='utf-8')
    assert dn.load_mode(tmp_path) == 'important'


def test_unknown_stored_mode_falls_back(tmp_path: Path):
    (tmp_path / dn.STATE_FILE).write_text('{"mode":"loud"}', encoding='utf-8')
    assert dn.load_mode(tmp_path) == 'important'


# ---------------- delivery hook ----------------

def test_delivery_skips_when_off(tmp_path: Path, monkeypatch):
    dn.save_mode(tmp_path, 'off')
    called = []
    monkeypatch.setattr(dn, 'notify', lambda *_a, **_k: called.append(1))
    out = dn.on_answer_delivered(tmp_path, alias='Codex', event='uncertain')
    assert out['status'] == 'skipped'
    assert out['important'] is True      # the EVENT is important, the mode still says no
    assert called == []


def test_delivery_submits_in_all_mode(tmp_path: Path, monkeypatch):
    dn.save_mode(tmp_path, 'all')
    called = []
    monkeypatch.setattr(dn, 'notify', lambda title, **_k: called.append(title))
    out = dn.on_answer_delivered(tmp_path, alias='Codex', event='sent')
    assert out['status'] == 'submitted'
    assert out['important'] is False
    assert called and 'доставлен' in called[0]


def test_important_mode_uses_event_not_alias(tmp_path: Path, monkeypatch):
    """A successful 'sent' from an 'important' alias must NOT wake the owner."""
    dn.save_mode(tmp_path, 'important')
    dn.save_important_aliases(tmp_path, ['Codex'])
    called = []
    monkeypatch.setattr(dn, 'notify', lambda *_a, **_k: called.append(1))

    out = dn.on_answer_delivered(tmp_path, alias='Codex', event='sent')
    assert out['status'] == 'skipped', 'alias must not define importance'
    assert called == []

    out = dn.on_answer_delivered(tmp_path, alias='Codex', event='uncertain')
    assert out['status'] == 'submitted', 'a failure event is important regardless of alias'
    assert called == [1]


def test_delivery_never_raises(tmp_path: Path, monkeypatch):
    dn.save_mode(tmp_path, 'all')

    def boom(*_a, **_k):
        raise OSError('no tray')

    monkeypatch.setattr(dn, 'notify', boom)
    out = dn.on_answer_delivered(tmp_path, alias='Codex')
    assert out['status'] == 'error'
    assert out['error'] == 'OSError'


def test_intermediate_not_notified_even_in_all_mode(tmp_path: Path, monkeypatch):
    dn.save_mode(tmp_path, 'all')
    called = []
    monkeypatch.setattr(dn, 'notify', lambda *_a, **_k: called.append(1))
    out = dn.on_answer_delivered(tmp_path, alias='Codex', intermediate=True)
    assert out['status'] == 'skipped'
    assert called == []


# ---------------- Windows boundary: no focus ----------------

def test_notify_helper_never_activates_a_window(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(dn.os, 'name', 'nt')
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stderr=b'', stdout=b'BRIDGE_BALLOON_SHOWN\r\n')

    monkeypatch.setattr(dn.subprocess, 'run', run)
    dn.notify('Ответ доставлен')

    args, kwargs = calls[0]
    script = base64.b64decode(args[-1]).decode('utf-16-le')
    assert 'ShowBalloonTip' in script
    assert 'BalloonTipShown' in script
    assert 'Ответ доставлен' in script
    for forbidden in ('SendKeys', '.Activate(', 'AppActivate', 'SetForegroundWindow',
                      'TopMost'):
        assert forbidden not in script, f'must not steal focus: {forbidden}'
    assert 'Hidden' in args
    assert kwargs['creationflags'] == 0x08000000


def test_notify_failure_is_reported_not_swallowed(monkeypatch):
    monkeypatch.setattr(dn.os, 'name', 'nt')
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.setattr(dn.subprocess, 'run',
                        lambda *a, **kw: SimpleNamespace(returncode=1, stderr=b'boom'))
    with pytest.raises(RuntimeError, match='notification_failed'):
        dn.notify('x')


def test_windows_submission_without_confirmed_show_is_reported(monkeypatch):
    monkeypatch.setattr(dn.os, 'name', 'nt')
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.setattr(dn.subprocess, 'run',
                        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=b'', stderr=b''))
    assert dn.test_notification()['status'] == 'unconfirmed'


def test_task_and_receipt_are_distinct_notifications_and_each_is_deduplicated(tmp_path, monkeypatch):
    dn.save_mode(tmp_path, 'all')
    monkeypatch.setattr(dn, 'notify', lambda _title: None)
    events = []
    ready = threading.Event()

    def report(event, key, result):
        events.append((event, key, result['status']))
        if len(events) == 3:
            ready.set()

    notifier = dn.NotificationDispatcher(tmp_path, report=report)
    done = dict(result='sent', answer='private answer', task=dict(task_id='task-1', alias='Codex'))
    receipt = dict(item_id='result-1', task_id='task-1', alias='Codex')
    for _ in range(2):
        notifier.task(done)
        notifier.delivery('sent', receipt)
    notifier.task(dict(result='error', task=dict(task_id='task-2', alias='CursorCLI')))
    notifier.delivery('pending', dict(item_id='other'))
    notifier.task(dict(result='sent', answer='interim', task=dict(task_id='unused', intermediate=True)))
    assert ready.wait(2)
    assert [row[0] for row in events] == ['task_completed', 'delivered', 'task_failed']


def test_queue_emits_only_durable_terminal_delivery_transitions(tmp_path):
    from cli_dispatcher.gpt_return import GptReturnQueue

    delivered = []
    queue = GptReturnQueue(tmp_path, extension=True, on_delivery=lambda event, item:
                           delivered.append((event, item['task_id'])))
    for number in (1, 2):
        item = queue.record_completed_answer(project_id='p', chat_id='c', task_id=f't{number}',
                                            alias='Codex', gpt_binding='b', text=f'result{number}')
        identity = dict(binding_id='b', grant=f'g{number}')
        assert queue.reserve_extension_insert(item['item_id'], identity, {})
        if number == 1:
            assert queue.begin_extension_attempt(item['item_id'], identity, {})
            assert queue.finish_extension_attempt(item['item_id'], identity, 'sent', 'turn')
            assert queue.finish_extension_attempt(item['item_id'], identity, 'sent', 'turn')
        else:
            assert queue.note_extension_failure(item['item_id'], identity, 'insert_draft_present', {}) == 'deferred'
            assert queue.reserve_extension_insert(item['item_id'], identity, {})
            assert queue.note_extension_failure(item['item_id'], identity, 'insert_attachment_input_missing', {}) == 'recorded'
            assert queue.note_extension_failure(item['item_id'], identity, 'insert_attachment_input_missing', {}) == 'recorded'
    assert delivered == [('sent', 't1'), ('not_attempted', 't2')]


def test_mini_snapshot_exposes_the_same_persisted_mode_as_the_notifier(tmp_path):
    from cli_dispatcher.desktop_service import DesktopApi, DesktopService

    service = object.__new__(DesktopService)
    service.data_dir = tmp_path
    service.events = SimpleNamespace(append=lambda *args, **kwargs: None)
    service._multi_agent = lambda: SimpleNamespace(registry=SimpleNamespace(cursor_acp_budget_s=1800))
    api = object.__new__(DesktopApi)
    api._service = service
    api._window_call = lambda _name: {'ok': True, 'data': {}}
    for mode in ('all', 'off', 'important'):
        assert service.set_notification_mode(mode)['notifications']['mode'] == mode
        assert api.get_transfer_window_state()['data']['notifications']['mode'] == dn.load_mode(tmp_path) == mode
