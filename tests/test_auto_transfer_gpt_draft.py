"""Auto Transfer GPT return inserts into composer draft — never Send."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from bridge.adapters.base import AdapterAmbiguity
from bridge.host_send_gate import bound_submit
from bridge.send_journal import SendJournal
from cli_dispatcher.auto_transfer import GptReturnHeld, OfflineAutoTransfer, OfflineMailbox, Message, sha
from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
from cli_dispatcher.acp_pair import ACP_PIN
from cli_dispatcher.auto_transfer_cdp import CdpEndpoint


class _FakeAdapter:
    def __init__(self):
        self._cdp = object()
        self.calls = []
        self.draft = ''
        self.fail_confirm = False
        self.pinned_conversation_id = 'pin-main'

    def insert_composer_draft(self, text, *, cancel=None):
        from bridge import host_send_gate
        binding = host_send_gate._bound.get()
        if binding is None:
            raise RuntimeError('no bound grant')
        # Mirror ChatGPTCdpAdapter.insert_composer_draft consume file name.
        binding.authorization.consume(str(text), 'cdp_chatgpt.py')
        binding.used = True
        host_send_gate._opened.set(str(text))
        self.calls.append(('insert', text))
        if self.fail_confirm:
            raise TimeoutError('CDP result lost')
        self.draft = text
        return text

    def paste_and_send(self, text, **kwargs):
        self.calls.append(('send', text))
        raise AssertionError('paste_and_send must not run for GPT return')


def _endpoint(owner, adapter, pin='pin-main'):
    ep = CdpEndpoint.__new__(CdpEndpoint)
    ep.owner = owner
    ep.adapter = adapter
    ep.kind = 'chatgpt'
    ep.pin = pin
    ep.expected_pin = pin
    ep.target = SimpleNamespace(kind='chatgpt', target_id='t', port=9222, url=f'https://chatgpt.com/c/{pin}')
    ep.messages = []
    ep.ack = None
    ep.dispatch = None
    ep.gpt_return_status = None
    return ep


@pytest.fixture
def gpt_owner(tmp_path):
    journal = SendJournal(tmp_path / 'j.sqlite3')
    engine = SimpleNamespace(
        grant=dict(
            operation_id='op1', payload='BRIDGE_OK x', gpt_pin='pin-main',
            cursor_pin=ACP_PIN, source_chat_pin='pin-main', deadline=1e18,
        ),
        gpt=SimpleNamespace(target=SimpleNamespace(target_id='gpt-t'), pin='pin-main'),
        cursor=SimpleNamespace(target=SimpleNamespace(target_id='acp-hidden'), pin=ACP_PIN),
        data=dict(state='waiting_cursor'),
        lock=__import__('threading').RLock(),
        _require=lambda: engine.grant,
        _save=lambda: None,
    )
    auth = AcpPairAuthorization(engine, dict(
        gpt_pin='pin-main', cursor_pin=ACP_PIN, gpt_target='gpt-t', cursor_target='acp-hidden'))
    auth.consumed = {'cursor'}
    from bridge import host_send_gate
    host_send_gate._live_ids.add(id(auth))
    owner = SimpleNamespace(
        auth=auth, engine=engine, cancel=__import__('threading').Event(),
        command=dict(id='cmd1', text='@Cursor\nX'), check_legacy=lambda: None,
    )
    yield owner, auth, engine
    host_send_gate.forget_live_grant(auth)
    journal.close()


def test_gpt_return_inserts_draft_without_send(gpt_owner, monkeypatch):
    owner, auth, _engine = gpt_owner
    adapter = _FakeAdapter()
    ep = _endpoint(owner, adapter)
    monkeypatch.setattr(ep, 'read', lambda: dict(
        ok=True, pin='pin-main', streaming=False, draft=adapter.draft,
        rows=[dict(id='cmd1', role='assistant', text='@Cursor\nX', complete=True)],
    ))
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.background_page', lambda *_a, **_k: __import__('contextlib').nullcontext())
    auth.return_payload = None
    auth.leg = 'cursor'
    # require_payload needs return_payload set inside deliver
    ep.deliver('BRIDGE_OK x', 'd1')
    assert adapter.calls == [('insert', 'BRIDGE_OK x')]
    assert ep.gpt_return_status == 'draft_inserted'
    assert ep.ack is None
    assert 'gpt' in auth.consumed


def test_nonempty_draft_holds_answer_locally(gpt_owner, monkeypatch):
    owner, auth, _engine = gpt_owner
    adapter = _FakeAdapter()
    ep = _endpoint(owner, adapter)
    monkeypatch.setattr(ep, 'read', lambda: dict(
        ok=True, pin='pin-main', streaming=False, draft='user typing',
        rows=[dict(id='cmd1', role='assistant', text='@Cursor\nX', complete=True)],
    ))
    with pytest.raises(GptReturnHeld) as caught:
        ep.deliver('BRIDGE_OK x', 'd1')
    assert caught.value.status == 'awaiting_action'
    assert adapter.calls == []
    assert 'gpt' not in auth.consumed


def test_lost_cdp_after_insert_is_unconfirmed_not_resend(gpt_owner, monkeypatch):
    owner, auth, engine = gpt_owner
    adapter = _FakeAdapter()
    adapter.fail_confirm = True
    ep = _endpoint(owner, adapter)
    monkeypatch.setattr(ep, 'read', lambda: dict(
        ok=True, pin='pin-main', streaming=False, draft='',
        rows=[dict(id='cmd1', role='assistant', text='@Cursor\nX', complete=True)],
    ))
    monkeypatch.setattr('cli_dispatcher.auto_transfer_cdp.background_page', lambda *_a, **_k: __import__('contextlib').nullcontext())
    with pytest.raises(GptReturnHeld) as caught:
        ep.deliver('BRIDGE_OK x', 'd1')
    assert caught.value.status == 'unconfirmed'
    assert adapter.calls == [('insert', 'BRIDGE_OK x')]
    # Second deliver must not re-insert (grant already consumed on first attempt).
    with pytest.raises(Exception):
        ep.deliver('BRIDGE_OK x', 'd2')


def test_pin_mismatch_holds_without_insert(gpt_owner, monkeypatch):
    owner, auth, _engine = gpt_owner
    adapter = _FakeAdapter()
    ep = _endpoint(owner, adapter, pin='pin-main')
    monkeypatch.setattr(ep, 'read', lambda: dict(
        ok=True, pin='other', streaming=False, draft='',
        rows=[dict(id='cmd1', role='assistant', text='@Cursor\nX', complete=True)],
    ))
    with pytest.raises(GptReturnHeld) as caught:
        ep.deliver('BRIDGE_OK x', 'd1')
    assert caught.value.status == 'awaiting_action'
    assert adapter.calls == []


def test_engine_sending_gpt_held_completes_without_uncertain(tmp_path):
    directory = tmp_path / 'lane'
    gpt, cursor = OfflineMailbox('offline:gpt'), OfflineMailbox('offline:cursor')
    engine = OfflineAutoTransfer(directory, gpt, cursor)
    snap = engine.prepare('@Cursor\nTask')
    engine.allow(snap['preview']['operation_id'], True, gpt_pin='offline:gpt', cursor_pin='offline:cursor')
    gpt.messages.append(Message('offline:gpt', 'm1', 1, 'assistant', '@Cursor\nTask', True))
    # Force cursor reply path: mark watching consume via tick with offline mailbox send.
    body = 'Task'
    engine.data['seen'].append('m1')
    engine.data['command_id'] = 'm1'
    engine.data['command_sha256'] = sha(body)
    engine.data['dispatch'] = 'disp1'
    engine.data['state'] = 'waiting_cursor'
    engine.data['cli_launched_operation_id'] = engine.grant['operation_id']
    engine.data['used_payloads'].append(sha(body))
    cursor.messages.append(Message('offline:cursor', 'r1', 1, 'assistant', 'ANSWER', True, 'disp1'))

    def hold(text, delivery_id, on_adapter_start=None):
        if on_adapter_start:
            on_adapter_start()
        raise GptReturnHeld('awaiting_action', 'Черновик Main непустой; ответ сохранён в Bridge')

    gpt.deliver = hold
    # settle reply
    engine.tick()
    state = engine.tick()
    assert state['state'] == 'complete'
    assert state.get('gpt_return_status') == 'awaiting_action'
    assert state.get('return_text') == 'ANSWER'
    assert engine.journal.find_blocking_operation() is None
    engine.close()


def test_insert_composer_draft_never_clicks_send(monkeypatch):
    from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
    from bridge import host_send_gate
    from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
    import time

    calls = []

    class FakeCdp:
        def evaluate(self, expression, **kwargs):
            calls.append(expression)
            if 'BRIDGE_CG_PHASE=baseline' in expression:
                return dict(ok=True, turns=[dict(id='u1', text='hi')], href='https://chatgpt.com/c/pin', id='pin')
            if 'BRIDGE_CG_PHASE=insert' in expression:
                return dict(ok=True, phase='insert', href='https://chatgpt.com/c/pin', id='pin')
            if 'BRIDGE_CG_PHASE=click_send' in expression:
                raise AssertionError('click_send must not run')
            if 'BRIDGE_CG_PHASE=ack' in expression:
                raise AssertionError('ack must not run')
            return dict(ok=True)

    adapter = ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
    adapter._cdp = FakeCdp()
    adapter.pinned_conversation_id = 'pin'
    adapter._send_lock = __import__('threading').Lock()
    adapter._send_context = lambda: __import__('contextlib').nullcontext()
    adapter._page_state = lambda: dict(href='https://chatgpt.com/c/pin', id='pin', hasComposer=True, draft='HELLO')
    adapter.read_composer_draft = lambda: 'HELLO'
    adapter._assert_pin = lambda href, pin: None
    adapter._evaluate_send_phase = ChatGPTCdpAdapter._evaluate_send_phase.__get__(adapter, ChatGPTCdpAdapter)
    adapter._raise_if_cancelled = lambda cancel: None
    adapter._phase_cdp_budget = lambda phase, timeout: timeout

    engine = SimpleNamespace(
        grant=dict(operation_id='o', payload='HELLO', gpt_pin='g', cursor_pin=ACP_PIN, deadline=time.monotonic()+60),
        gpt=SimpleNamespace(target=SimpleNamespace(target_id='t'), pin='g'),
        cursor=SimpleNamespace(target=SimpleNamespace(target_id='acp-hidden'), pin=ACP_PIN),
        _require=lambda: engine.grant,
    )
    real = AcpPairAuthorization(engine, dict(gpt_pin='g', cursor_pin=ACP_PIN, gpt_target='t', cursor_target='acp-hidden'))
    real.leg, real.return_payload = 'gpt', 'HELLO'
    host_send_gate._live_ids.add(id(real))
    with bound_submit(real, payload='HELLO'):
        draft = adapter.insert_composer_draft('HELLO')
    assert draft == 'HELLO'
    joined = '\n'.join(calls)
    assert 'BRIDGE_CG_PHASE=insert' in joined
    assert 'BRIDGE_CG_PHASE=click_send' not in joined
    assert 'BRIDGE_CG_PHASE=ack' not in joined
    host_send_gate.forget_live_grant(real)
