"""No CDP connections: control-submit recovery and GUI orchestration with fakes."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bridge.adapters.base import AdapterSendUncertain, AgentRole
from bridge.cdp.discover import ChatTarget
from bridge.durable_submit import durable_paste_and_send
from bridge.engine import BridgeEngine
from bridge.fg_guard import FgSnapshot
from bridge.mock_journal import journal_for_bridge_start
from bridge.send_journal import JournalIOError, ManualOutcome, SendJournal, SendResult
from bridge import prep_pin_live as prep
from test_send_journal import _ChatGptSrc, _wait_paused

ROOT = Path(__file__).resolve().parents[1]
CG = ChatTarget(9222, 'cg-target', 'Bridge test', 'https://chatgpt.com/c/abc', 'ws://unused', 'chatgpt')
CURSOR = ChatTarget(9226, 'cursor-target', 'Cursor Agents', 'vscode-file://workbench', 'ws://unused', 'cursor')


@pytest.fixture(autouse=True)
def stable_foreground(monkeypatch):
    monkeypatch.setattr('bridge.fg_guard.foreground', lambda: FgSnapshot(1, 'offline test'))


class Recipient:
    def __init__(self, target=CURSOR, error=None):
        self.target = target
        self.name = target.title
        self.role = AgentRole.CURSOR
        self.sends = []
        self.error = error

    def paste_and_send(self, text):
        self.sends.append(text)  # accepted before a possible lost CDP response
        if self.error:
            raise self.error

    def is_generating(self):
        return False

    def read_composer_draft(self):
        return ''

    def copy_last_response(self):
        return ''

    def close(self):
        pass


def block(journal):
    recipient = Recipient(error=AdapterSendUncertain('recipient accepted; response lost'))
    out = durable_paste_and_send(recipient, 'seed', action='test.control', journal=journal)
    assert out.uncertain and len(recipient.sends) == 1
    return out.operation_id


def test_prep_loss_blocks_button_resume_start_and_process_restart(monkeypatch, isolated_send_journal):
    journal = SendJournal.open(isolated_send_journal)
    accepted, constructed = [], []

    class FakeCG(Recipient):
        pinned_conversation_id = 'abc'

        def __init__(self, target):
            super().__init__(target, AdapterSendUncertain('lost confirmation'))
            constructed.append(self)

        def _page_state(self):
            return {'body': '', 'hasComposer': True, 'streaming': False, 'draft': ''}

        def paste_and_send(self, text):
            accepted.append(text)
            super().paste_and_send(text)

    monkeypatch.setattr(prep, 'ChatGPTCdpAdapter', FakeCG)
    first = prep.ensure_chatgpt_bridge_seed(CG)
    assert first['reason'] == 'send_uncertain'
    assert prep.ensure_chatgpt_bridge_seed(CG)['reason'] == 'send_blocked'
    assert len(accepted) == len(constructed) == 1
    preserved = journal.find_blocking_operation()
    assert preserved.send_payload == prep.CHATGPT_SEED
    assert prep.CHATGPT_SEED in preserved.raw_source_response

    import app as gui_module
    gui = gui_module.BridgeApp.__new__(gui_module.BridgeApp)
    lines = []
    gui._append_log = lines.append
    gui.prep_status = SimpleNamespace(set=lambda text: lines.append(text))
    gui._apply_pin_preset = lambda: pytest.fail('blocked Prep must not refresh or navigate')
    monkeypatch.setattr(gui_module.messagebox, 'showwarning', lambda *args: None)
    gui._prep_pin_test()
    assert any('SEND_BLOCKED' in line for line in lines)
    monkeypatch.setattr(prep, 'diagnose_pin_prep', lambda **kwargs: pytest.fail('blocked direct Prep must not diagnose'))
    assert not prep.run_prep().ok

    src, dst = _ChatGptSrc(), Recipient()
    engine = BridgeEngine(src, dst, send_journal=journal)
    for _ in range(2):
        engine.start()
        _wait_paused(engine)
        engine.resume()
        _wait_paused(engine)
        engine.stop()
        engine.join(2)
    assert src.reads == 0 and dst.sends == [] and len(accepted) == 1
    assert engine.relays == 0

    child = r'''
import sys
from bridge import prep_pin_live as p
from bridge.cdp.discover import ChatTarget
p.ChatGPTCdpAdapter = lambda *a, **k: (_ for _ in ()).throw(AssertionError('constructor reached'))
p.diagnose_pin_prep = lambda **k: (_ for _ in ()).throw(AssertionError('diagnosis reached'))
t = ChatTarget(9222,'new','Bridge test','https://chatgpt.com/c/abc','ws://unused','chatgpt')
assert p.ensure_chatgpt_bridge_seed(t)['reason'] == 'send_blocked'
assert not p.run_prep().ok
print('blocked without adapter')
'''
    proc = subprocess.run([sys.executable, '-B', '-c', child], cwd=ROOT,
        env={**os.environ, 'BRIDGE_SEND_JOURNAL_PATH': str(isolated_send_journal)},
        capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == 'blocked without adapter'
    journal.close()


def test_optional_cursor_prep_loss_stops_before_chatgpt(monkeypatch, isolated_send_journal):
    cursor = Recipient(error=AdapterSendUncertain('cursor seed accepted, reply lost'))
    base = prep.PrepReport(ok=True, chrome_ok=True, cursor_cdp_ok=True,
        cursor_agent={'find': {'found': True}})
    monkeypatch.setattr(prep, 'diagnose_pin_prep', lambda **kwargs: base)
    monkeypatch.setattr(prep, 'list_cursor_workbenches', lambda *args: [CURSOR])
    monkeypatch.setattr(prep, 'CursorCdpAdapter', lambda target: cursor)
    monkeypatch.setattr(prep, 'select_cursor_agent_safe', lambda *args, **kwargs: {'ok': True, 'already': True})
    monkeypatch.setattr(prep, 'find_bridge_chatgpt', lambda *args: pytest.fail('must not prepare ChatGPT after uncertainty'))
    report = prep.run_prep(send_cursor_seed=True)
    assert not report.ok and len(cursor.sends) == 1
    report2 = prep.run_prep(send_cursor_seed=True)
    assert not report2.ok and len(cursor.sends) == 1
    journal = SendJournal.open(isolated_send_journal)
    assert journal.find_blocking_operation().send_payload == prep.CURSOR_SEED
    journal.close()


@pytest.mark.parametrize('entry', ['main', 'cursor', 'chatgpt', 'smoke', 'select'])
def test_all_auxiliary_entries_block_before_navigation(monkeypatch, isolated_send_journal, tmp_path, entry):
    from tools import run_live_test as runner
    from tools import smoke_send as smoke
    j = SendJournal.open(isolated_send_journal)
    block(j)
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    fail = lambda *a, **k: pytest.fail('unresolved send must block before CDP or navigation')
    monkeypatch.setattr(runner, 'list_chatgpt_home', fail)
    monkeypatch.setattr(runner, 'list_cursor_workbenches', fail)
    monkeypatch.setattr(runner, 'FgGuard', fail)
    monkeypatch.setattr(smoke, 'FgGuard', fail)
    if entry == 'main':
        with pytest.raises(SystemExit) as exc:
            runner.main()
        assert exc.value.code == 2
    elif entry == 'cursor':
        with pytest.raises(runner.LiveTestSetupError):
            runner.open_fresh_cursor()
    elif entry == 'chatgpt':
        with pytest.raises(runner.LiveTestSetupError):
            runner.open_fresh_chatgpt_home_ws()
    elif entry == 'smoke':
        with pytest.raises(SystemExit) as exc:
            smoke.main()
        assert exc.value.code == 2
    else:
        adapter = SimpleNamespace(_cdp=SimpleNamespace(evaluate=fail))
        assert prep.select_cursor_agent_safe(adapter)['reason'] == 'send_blocked'
    j.close()


@pytest.mark.parametrize('stage', ['cursor_seed', 'chatgpt_bootstrap'])
def test_runner_lost_confirmation_never_repeats_seed(monkeypatch, isolated_send_journal, tmp_path, stage):
    from tools import run_live_test as runner
    lost = AdapterSendUncertain('accepted, CDP lost response')
    cursor = Recipient(error=lost if stage == 'cursor_seed' else None)
    chatgpt = Recipient(CG, lost)
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    monkeypatch.setattr(runner, 'open_fresh_cursor', lambda: cursor)
    monkeypatch.setattr(runner, 'wait_cursor_seed_ready', lambda ad: {})
    def home():
        assert stage == 'chatgpt_bootstrap'
        return CG
    monkeypatch.setattr(runner, 'ensure_chatgpt_conversation', home)
    monkeypatch.setattr(runner, 'ChatGPTCdpAdapter', lambda *args, **kwargs: chatgpt)
    monkeypatch.setattr(runner, 'list_chatgpt_chats', lambda *args: [])
    for _ in range(2):
        with pytest.raises(SystemExit) as exc:
            runner.main()
        assert exc.value.code == 2
    assert len(cursor.sends) == 1
    assert len(chatgpt.sends) == (1 if stage == 'chatgpt_bootstrap' else 0)
    report = json.loads((tmp_path / 'tools/live_test_report.json').read_text(encoding='utf-8'))
    assert report['relays'] == 0 and report['ok'] is False
    journal = SendJournal.open(isolated_send_journal)
    rec = journal.find_blocking_operation()
    assert rec.result == 'uncertain' and rec.manual_outcome is None
    assert rec.send_payload == (runner.CURSOR_HINT if stage == 'cursor_seed' else runner.USER_BOOTSTRAP)
    journal.close()


@pytest.mark.parametrize('error', [RuntimeError('runtime result lost'), AdapterSendUncertain('CDP result lost')])
def test_control_errors_and_fg_finally_preserve_unknown(isolated_send_journal, error):
    class Guard:
        def __init__(self): self.calls = []
        def begin_action(self, step): self.calls.append('begin')
        def end_action(self, step): self.calls.append('end'); return True
    j = SendJournal.open(isolated_send_journal)
    recipient, guard = Recipient(error=error), Guard()
    first = durable_paste_and_send(recipient, 'payload', action='test', journal=j, fg_guard=guard)
    assert first.uncertain and guard.calls == ['begin', 'end']
    assert durable_paste_and_send(recipient, 'payload', action='test', journal=j, fg_guard=guard).blocked
    assert recipient.sends == ['payload'] and guard.calls == ['begin', 'end']
    j.close()


def test_control_manual_retirement_survives_cursor_target_restart(isolated_send_journal):
    j = SendJournal.open(isolated_send_journal)
    recipient = Recipient(error=AdapterSendUncertain('lost'))
    result = durable_paste_and_send(recipient, 'payload', action='prep.cursor_seed', journal=j)
    j.manual_resolve(result.operation_id, ManualOutcome.ABANDONED, 'manually checked; no retry')
    recipient.target = ChatTarget(9226, 'new-target', 'Renamed', CURSOR.url, 'ws://new', 'cursor')
    recipient.name = 'Renamed'
    again = durable_paste_and_send(recipient, 'payload', action='prep.cursor_seed', journal=j)
    assert again.blocked and recipient.sends == ['payload']
    j.close()


def test_completion_and_unknown_write_failures_still_block(isolated_send_journal, monkeypatch):
    j = SendJournal.open(isolated_send_journal)
    monkeypatch.setattr(j, 'complete_success', lambda op: (_ for _ in ()).throw(JournalIOError('disk failure')))
    monkeypatch.setattr(j, 'mark_unresolved', lambda *a, **k: (_ for _ in ()).throw(JournalIOError('cannot record unknown')))
    recipient = Recipient()
    result = durable_paste_and_send(recipient, 'payload', action='test', journal=j)
    assert result.uncertain and 'journal remains inflight' in result.message
    assert j.find_blocking_operation() is not None
    assert durable_paste_and_send(recipient, 'payload', action='test', journal=j).blocked
    assert recipient.sends == ['payload']
    j.close()


def test_mock_mode_cannot_isolate_live_adapters(isolated_send_journal):
    from bridge.adapters.cdp_cursor import CursorCdpAdapter
    # No constructor/socket; only verify the journal-selection boundary.
    cursor = CursorCdpAdapter.__new__(CursorCdpAdapter)
    assert journal_for_bridge_start(cursor, cursor, mode='test').path == isolated_send_journal


def test_no_production_direct_submit_callers_outside_gate():
    callers = []
    for folder in (ROOT / 'bridge', ROOT / 'tools'):
        for file in folder.rglob('*.py'):
            tree = ast.parse(file.read_text(encoding='utf-8-sig'))
            if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'paste_and_send' for n in ast.walk(tree)):
                callers.append(file.relative_to(ROOT).as_posix())
    assert sorted(callers) == ['bridge/durable_submit.py', 'bridge/engine.py']


@pytest.mark.parametrize('file', ['cdp_probe.py', 'cdp_probe_dom.py', 'debug_chatgpt_send_btn.py', 'debug_chatgpt_send_btn2.py'])
def test_diagnostic_scripts_do_not_mutate_composer(file):
    text = (ROOT / 'tools' / file).read_text(encoding='utf-8-sig')
    assert 'execCommand(' not in text and 'KeyboardEvent(' not in text
