"""Recovery, failure boundaries, and process races. All recipients are offline fakes."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
from bridge.engine import BridgeEngine
from bridge.logging_util import BridgeLogger
from bridge.send_journal import (
    JournalError, JournalIOError, JournalLockError, ManualOutcome, SendJournal,
    SendJournalBlocked, SendResult, adapter_identity, synthetic_source_message_id,
)
from test_send_journal import _ChatGptSrc, _UncertainOnFirstSend, _engine, _wait_paused

ROOT = Path(__file__).resolve().parents[1]


def test_pinned_identity_survives_title_and_target_changes():
    src = _ChatGptSrc()
    before = synthetic_source_message_id('same reply', adapter_identity(src))
    src.name = 'Renamed chat'
    src.pinned_target_id = 'NEW-TARGET-AFTER-RESTART'
    assert synthetic_source_message_id('same reply', adapter_identity(src)) == before


def test_cursor_identity_survives_target_restart_conservatively():
    adapter = SimpleNamespace(name='Cursor old', target=SimpleNamespace(kind='cursor', port=9226, target_id='one'))
    before = synthetic_source_message_id('reply', adapter_identity(adapter))
    adapter.name = 'Cursor new'
    adapter.target.target_id = 'two'
    assert synthetic_source_message_id('reply', adapter_identity(adapter)) == before
    assert 'target=two' in adapter_identity(adapter)  # diagnostics still identify the current target


def test_resume_after_manual_resolution_still_cannot_submit_original(isolated_send_journal):
    src, dst = _ChatGptSrc(), _UncertainOnFirstSend()
    engine = _engine(src, dst, isolated_send_journal)
    engine.start()
    _wait_paused(engine)
    journal = SendJournal.open(isolated_send_journal)
    op = journal.find_blocking_operation()
    journal.manual_resolve(op.operation_id, ManualOutcome.ABANDONED, 'checked; retire without retry')
    engine.resume()
    _wait_paused(engine)
    engine.stop()
    engine.join(2)
    journal.close()
    assert dst.sends == 1 and engine.relays == 0


def test_resolver_refuses_adapter_still_running(isolated_send_journal):
    entered, release = threading.Event(), threading.Event()

    class BlockingRecipient(_UncertainOnFirstSend):
        def paste_and_send(self, text):
            self.sends += 1
            self.delivered.append(text)
            entered.set()
            assert release.wait(5)
            raise AdapterSendUncertain('accepted; CDP reply lost')

    src, dst = _ChatGptSrc(), BlockingRecipient()
    first = _engine(src, dst, isolated_send_journal)
    second_dst = _UncertainOnFirstSend()
    second = _engine(_ChatGptSrc(), second_dst, isolated_send_journal)
    first.start()
    try:
        assert entered.wait(3)
        journal = SendJournal.open(isolated_send_journal)
        record = journal.find_blocking_operation()
        assert record.result == SendResult.NONE.value  # opening/inspection did not invent a crash
        with pytest.raises(JournalLockError):
            journal.manual_resolve(record.operation_id, ManualOutcome.ABANDONED, 'must refuse while active')
        journal.close()
        second.start()
        _wait_paused(second)
        assert second_dst.sends == 0
    finally:
        release.set()
        _wait_paused(first)
        first.stop()
        second.stop()
        first.join(2)
        second.join(2)
    assert dst.sends == 1


@pytest.mark.parametrize('error', [RuntimeError('lost runtime result'), AdapterAmbiguity('Enter may have fired')])
def test_other_post_entry_errors_are_also_quarantined(isolated_send_journal, error):
    class Recipient(_UncertainOnFirstSend):
        def paste_and_send(self, text):
            self.sends += 1
            raise error

    dst = Recipient()
    eng = _engine(_ChatGptSrc(), dst, isolated_send_journal)
    eng.start()
    _wait_paused(eng)
    eng.resume()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)
    assert dst.sends == 1 and eng.relays == 0


@pytest.mark.parametrize('failure', ['corrupt', 'unwritable', 'invalid-status'])
def test_default_engine_blocks_with_readable_message_before_reading_source(isolated_send_journal, failure, tmp_path):
    path = isolated_send_journal
    if failure == 'corrupt':
        path.write_bytes(b'not sqlite')
    elif failure == 'unwritable':
        path.parent.joinpath('file').write_text('not a directory')
        path = path.parent / 'file' / 'journal.sqlite3'
    else:
        journal = SendJournal.open(path)
        op = journal.begin_send(source=_ChatGptSrc(), recipient=_UncertainOnFirstSend(), raw_source_response='x', send_payload='x')
        journal.close()
        with sqlite3.connect(path) as conn:
            conn.execute("UPDATE send_operations SET phase='invalid', result='invalid' WHERE operation_id=?", (op,))
    from bridge.send_journal import set_journal_path
    set_journal_path(path)
    src, dst, lines = _ChatGptSrc(), _UncertainOnFirstSend(), []
    eng = BridgeEngine(src, dst, logger=BridgeLogger(on_line=lines.append))
    eng.start()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)
    assert src.reads == dst.sends == 0
    assert any('SEND_BLOCKED' in line for line in lines)
    assert not any('| OK |' in line for line in lines)


def test_journal_completion_failure_never_announces_ok(isolated_send_journal, monkeypatch):
    class Accepted(_UncertainOnFirstSend):
        def paste_and_send(self, text):
            self.sends += 1
            self.delivered.append(text)

    journal = SendJournal.open(isolated_send_journal)
    monkeypatch.setattr(journal, 'complete_success', lambda op: (_ for _ in ()).throw(JournalIOError('disk full after adapter return')))
    dst, lines = Accepted(), []
    eng = BridgeEngine(_ChatGptSrc(), dst, send_journal=journal, logger=BridgeLogger(on_line=lines.append))
    eng.start()
    _wait_paused(eng)
    eng.resume()
    _wait_paused(eng)
    eng.stop()
    eng.join(2)
    fresh = _engine(_ChatGptSrc(), dst, isolated_send_journal)
    fresh.start()
    _wait_paused(fresh)
    fresh.stop()
    fresh.join(2)
    assert dst.sends == 1 and eng.relays == 0
    assert not any('| OK |' in line for line in lines)


def test_stop_after_journal_write_before_adapter_releases_unused_slot(isolated_send_journal, monkeypatch):
    journal = SendJournal.open(isolated_send_journal)
    dst = _UncertainOnFirstSend()
    eng = BridgeEngine(_ChatGptSrc(), dst, send_journal=journal)
    original = journal.mark_adapter_started

    def stop_during_journal_write(operation_id):
        original(operation_id)
        eng.stop('stop before adapter entry')

    monkeypatch.setattr(journal, 'mark_adapter_started', stop_during_journal_write)
    eng.start()
    eng.join(3)
    assert dst.sends == 0
    assert journal.find_blocking_operation() is None
    assert journal.inspect_operations()[0].result == 'not_attempted'
    journal.close()


def test_tombstone_rechecked_inside_reservation_transaction(isolated_send_journal, monkeypatch):
    first = SendJournal.open(isolated_send_journal)
    rival = SendJournal.open(isolated_send_journal)
    original = first.assert_send_allowed

    def resolve_between_precheck_and_reserve(message_id):
        original(message_id)
        op = rival.begin_send(source=_ChatGptSrc(), recipient=_UncertainOnFirstSend(), raw_source_response='same raw', send_payload='same payload')
        rival.mark_unresolved(op, result=SendResult.UNCERTAIN, exception_text='lost result')
        rival.manual_resolve(op, ManualOutcome.ABANDONED, 'checked before pending rival entered transaction')

    monkeypatch.setattr(first, 'assert_send_allowed', resolve_between_precheck_and_reserve)
    with pytest.raises(SendJournalBlocked):
        first.begin_send(source=_ChatGptSrc(), recipient=_UncertainOnFirstSend(), raw_source_response='same raw', send_payload='same payload')
    assert len(first.inspect_operations()) == 1
    first.close()
    rival.close()


def test_empty_manual_note_does_not_clear_blocker(isolated_send_journal):
    j = SendJournal.open(isolated_send_journal)
    op = j.begin_send(source=_ChatGptSrc(), recipient=_UncertainOnFirstSend(), raw_source_response='x', send_payload='x')
    j.mark_unresolved(op, result=SendResult.UNCERTAIN, exception_text='lost')
    with pytest.raises(JournalError):
        j.manual_resolve(op, ManualOutcome.ABANDONED, '   ')
    assert j.find_blocking_operation().operation_id == op
    j.close()


def test_inspect_json_preserves_exact_source_and_payload(isolated_send_journal):
    j = SendJournal.open(isolated_send_journal)
    raw = 'source\n  exact whitespace\n[[BRIDGE:SEND]]'
    op = j.begin_send(source=_ChatGptSrc(), recipient=_UncertainOnFirstSend(), raw_source_response=raw, send_payload='exact payload')
    j.mark_unresolved(op, result=SendResult.UNCERTAIN, exception_text='lost')
    j.close()
    proc = subprocess.run([sys.executable, '-m', 'bridge.send_journal', '--journal', str(isolated_send_journal), 'inspect', op, '--json'],
        cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    record = json.loads(proc.stdout)[0]
    assert record['raw_source_response'] == raw and record['send_payload'] == 'exact payload'


def test_real_crash_after_submit_and_two_process_restart_cannot_resubmit(isolated_send_journal, tmp_path):
    receipt = tmp_path / 'accepted.txt'
    script = r'''
import os, sys, time
sys.path.insert(0, 'tests')
from pathlib import Path
from test_send_journal import _ChatGptSrc, _UncertainOnFirstSend
from bridge.engine import BridgeEngine, BridgeState
from bridge.adapters.base import AdapterSendUncertain
from bridge.safety import SafetyConfig
class Recipient(_UncertainOnFirstSend):
    def paste_and_send(self, text):
        self.sends += 1
        with Path(sys.argv[1]).open('a') as out:
            out.write('accepted\n')
            out.flush()
            os.fsync(out.fileno())
        if sys.argv[2] == 'crash':
            os._exit(23)
        raise AdapterSendUncertain('recipient accepted; CDP result lost')
dst = Recipient()
eng = BridgeEngine(_ChatGptSrc(), dst, safety=SafetyConfig(settle_seconds=.01, poll_interval_seconds=.01))
eng.start()
end = time.monotonic() + 5
while eng.state != BridgeState.PAUSED and time.monotonic() < end:
    time.sleep(.02)
eng.stop()
eng.join(2)
print(dst.sends)
'''
    env = {**os.environ, 'BRIDGE_SEND_JOURNAL_PATH': str(isolated_send_journal)}
    crashed = subprocess.run([sys.executable, '-c', script, str(receipt), 'crash'], cwd=ROOT, env=env, capture_output=True, text=True, timeout=10)
    assert crashed.returncode == 23, crashed.stderr
    procs = [subprocess.Popen([sys.executable, '-c', script, str(receipt), 'normal'], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    for proc in procs:
        out, err = proc.communicate(timeout=15)
        assert proc.returncode == 0, err
        assert out.strip() == '0'
    assert receipt.read_text().splitlines() == ['accepted']


def test_two_processes_racing_first_submit_only_one_acceptance(isolated_send_journal, tmp_path):
    # Reuse a small shared fake recipient, keeping the first operation uncertain.
    receipt = tmp_path / 'race.txt'
    script = r'''
import sys, time
sys.path.insert(0, 'tests')
from pathlib import Path
from test_send_journal import _ChatGptSrc, _UncertainOnFirstSend
from bridge.engine import BridgeEngine, BridgeState
from bridge.adapters.base import AdapterSendUncertain
from bridge.safety import SafetyConfig
class Recipient(_UncertainOnFirstSend):
    def paste_and_send(self, text):
        self.sends += 1
        with Path(sys.argv[1]).open('a') as out:
            out.write('accepted\n')
        raise AdapterSendUncertain('accepted, lost response')
dst = Recipient()
eng = BridgeEngine(_ChatGptSrc(), dst, safety=SafetyConfig(settle_seconds=.01, poll_interval_seconds=.01))
eng.start()
end = time.monotonic() + 5
while eng.state != BridgeState.PAUSED and time.monotonic() < end:
    time.sleep(.02)
eng.stop()
eng.join(2)
print(dst.sends)
'''
    env = {**os.environ, 'BRIDGE_SEND_JOURNAL_PATH': str(isolated_send_journal)}
    procs = [subprocess.Popen([sys.executable, '-c', script, str(receipt)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    counts = []
    for proc in procs:
        out, err = proc.communicate(timeout=15)
        assert proc.returncode == 0, err
        counts.append(int(out.strip()))
    assert sorted(counts) == [0, 1]
    assert receipt.read_text().splitlines() == ['accepted']


def test_process_liveness_probe_never_terminates_owner():
    proc = subprocess.run([sys.executable, '-c', 'import os; from bridge.send_journal.store import _pid_alive; print(_pid_alive(os.getpid()))'],
        cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0 and proc.stdout.strip() == 'True', proc.stderr
