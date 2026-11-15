"""Offline GPT→ACP→GPT pair. Fake GPT endpoint + ACP mock only. No live clients."""
from copy import deepcopy
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from bridge.cdp.discover import ChatTarget
from bridge.host_send_gate import HostSendDenied, register_acp_pair_grant
from bridge.send_journal import SendJournal
from cli_dispatcher.acp_pair import ACP_PIN, AcpAutoTransfer
from cli_dispatcher.acp_cursor import AcpCursorClient
from cli_dispatcher.desktop_service import DesktopApi, DesktopService
from cli_dispatcher.observation_order import resolve_observation_window

MOCK = Path(__file__).resolve().parent / 'acp_mock_server.py'


def row(id, role, text, complete=True):
    return dict(id=id, role=role, text=text, complete=complete)


class FakeGpt:
    def __init__(self, target_id, pin, owner):
        self.target = SimpleNamespace(target_id=target_id)
        self.pin = pin
        self.owner = owner
        self.journal_identity = 'chatgpt|pin=' + pin
        self.messages = []
        self.deliveries = []
        self.fail = False
        self.data = dict(ok=True, pin=pin, streaming=False, draft='', rows=[
            row('a0', 'user', 'hi'),
            row('anchor', 'assistant', 'Old complete'),
        ])

    def read(self):
        return deepcopy(self.data)

    def deliver(self, text, delivery_id):
        from bridge.host_send_gate import bound_submit
        auth = self.owner.auth
        auth.leg, auth.return_payload = 'gpt', text
        with bound_submit(auth, payload=text):
            auth.consume(text, 'cdp_chatgpt.py')
            self.deliveries.append(text)
            if self.fail:
                raise TimeoutError('GPT return lost')
        self.data['rows'].append(row('ack-' + delivery_id, 'user', text))

    def close(self):
        return


def client_factory(directory):
    state = Path(directory) / 'mock.json'
    return AcpCursorClient([sys.executable, '-u', str(MOCK), str(state)], Path(directory) / 'ws',
                           session_path=Path(directory) / 'sess.json')


def write_baseline(directory, pin='main', anchor='anchor', seen=None, extra=None):
    directory.mkdir(parents=True, exist_ok=True)
    data = dict(version=1, state='stopped', seen=seen or ['a0', 'anchor'], used_payloads=[],
                recipient='', error='', history=[],
                observation_baselines=[dict(gpt_pin=pin, anchor_id=anchor, skipped_ids=['a0', 'anchor'])])
    if extra:
        data.update(extra)
    (directory / 'state.json').write_text(json.dumps(data), encoding='utf-8')
    return data


@pytest.fixture
def setup(tmp_path,monkeypatch):
    lane_dir = tmp_path / 'auto_transfer_cdp'
    write_baseline(lane_dir)
    (lane_dir / 'cursor_transport.json').write_text('{"mode":"acp"}', encoding='utf-8')
    journal = SendJournal(tmp_path / 'shared.sqlite3')
    monkeypatch.setattr('bridge.send_journal.get_journal_path',lambda:journal.path)
    service = DesktopService(tmp_path, [], lambda *_: pytest.fail('provider'), '', is_fixture=False,
                             chrome_session_id='main')
    service._acp_journal = journal

    def gpt_factory(target_id, pin, owner):
        return FakeGpt(target_id, pin, owner)

    service._acp_gpt_factory = gpt_factory
    service._acp_client_factory = client_factory
    service.auto_chat_catalog = SimpleNamespace(
        ensure_profile=lambda: None,
        open_gpt=lambda key, **kw: ('chatgpt:t', 'main'),
        view=lambda: dict(gpt=[], cursor=[], errors=[]),
        choose_cursor=lambda *_: pytest.fail('Cursor CDP must not run'),
    )
    api = DesktopApi(service)
    result = service.auto_connect_auto_transfer_chats('gpt:main:t', 'cursor-chat:stale:x')
    assert result.get('confirmed_gpt_pin') == 'main' or result.get('gpt_pin') == 'main'
    assert service.acp_pair and service.acp_pair.engine
    yield service, api, service.acp_pair
    service.busy = False
    if service.acp_pair:
        service.acp_pair.cancel.set()
        if service.acp_pair.auth:
            service.acp_pair.auth.revoke()
        if service.acp_pair.worker:
            service.acp_pair.worker.join(5)
    try:
        service.close()
    except Exception:
        pass


def wait(predicate, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError('timeout')


def preview_pair(service, lane, text='@Cursor\nExact ACP task'):
    lane.gpt.data['rows'].append(row('cmd1', 'assistant', text))
    service.get_auto_transfer_live_state()
    state = service.get_auto_transfer_live_state()
    assert state.get('preview'), state
    return state['preview']


def test_one_pair_exact_report_and_no_next_task(setup):
    service, api, lane = setup
    p = preview_pair(service, lane)
    assert p['cursor_pin'] == ACP_PIN and p['source_message_id'] == 'cmd1'
    assert p['sha256']
    assert not api.start_acp_pair_live(p['operation_id'], False, p['gpt_pin'], ACP_PIN)['ok']
    assert api.start_acp_pair_live(p['operation_id'], True, p['gpt_pin'], ACP_PIN)['ok']
    wait(lambda: not service.busy)
    assert lane.engine.data['state'] == 'complete'
    assert lane.cursor.deliveries == ['Exact ACP task']
    assert len(lane.gpt.deliveries) == 1
    assert 'Exact ACP task' in lane.gpt.deliveries[0]
    assert lane.auth.revoked
    lane.gpt.data['rows'].append(row('next', 'assistant', '@Cursor\nAnother'))
    service.get_auto_transfer_live_state()
    assert len(lane.cursor.deliveries) == 1
    assert not api.start_acp_pair_live(p['operation_id'], True, p['gpt_pin'], ACP_PIN)['ok']


@pytest.mark.parametrize('fault', ['streaming', 'nontext', 'preface', 'wrong_pin'])
def test_completed_strict_only(setup, fault):
    service, api, lane = setup
    if fault == 'streaming':
        lane.gpt.data['rows'].append(row('s', 'assistant', '@Cursor\nX', complete=False))
        lane.gpt.data['streaming'] = True
    elif fault == 'nontext':
        lane.gpt.data['rows'].append(dict(id='n', role='assistant', text='@Cursor\nX', complete=True, non_text=True))
    elif fault == 'preface':
        lane.gpt.data['rows'].append(row('p', 'assistant', 'Hi\n@Cursor\nX'))
    else:
        lane.gpt.data['pin'] = 'other'
    state = service.get_auto_transfer_live_state()
    service.get_auto_transfer_live_state()
    assert state.get('preview') is None or fault == 'wrong_pin'
    if fault == 'wrong_pin':
        assert state.get('error') or not state.get('live_available')


def test_duplicate_payload_and_restart_block(setup):
    service, api, lane = setup
    p = preview_pair(service, lane)
    assert api.start_acp_pair_live(p['operation_id'], True, p['gpt_pin'], ACP_PIN)['ok']
    wait(lambda: not service.busy)
    body = 'Exact ACP task'
    lane.gpt.data['rows'].append(row('cmd2', 'assistant', '@Cursor\n' + body))
    service.get_auto_transfer_live_state()
    service.get_auto_transfer_live_state()
    assert lane.engine.preview is None
    # Simulate restart mid-flight marker
    lane.engine.data['state'] = 'sending_cursor'
    lane.engine._save()
    lane.close()
    service.acp_pair = None
    with pytest.raises(ValueError,match='Незавершённая'):
        service.auto_connect_auto_transfer_chats('gpt:main:t', '')
    state = service.get_auto_transfer_live_state()
    assert state['state'] == 'paused_restart' or 'запрещ' in (state.get('error') or '').lower() or not state.get('live_available')


def test_stop_before_and_between_legs(setup):
    service, api, lane = setup
    p = preview_pair(service, lane)
    # Stop before start clears via cancel preparation path: revoke by not starting
    assert lane.engine.preview
    lane.engine.preview = None
    lane.command = None
    lane.gpt.data['rows']=[r for r in lane.gpt.data['rows'] if r['id']!='cmd1']
    p2 = preview_pair(service, lane, '@Cursor\nStop mid')
    assert api.start_acp_pair_live(p2['operation_id'], True, p2['gpt_pin'], ACP_PIN)['ok']
    # Stop immediately
    api.stop_acp_pair_live(p2['operation_id'])
    wait(lambda: not service.busy or lane.engine.data['state'] in ('stopped', 'uncertain', 'blocked'))
    assert lane.engine.grant is None
    assert len(lane.cursor.deliveries) <= 1


def test_gpt_return_timeout_uncertain_no_retry(setup):
    service, api, lane = setup
    p = preview_pair(service, lane)
    lane.gpt.fail = True
    assert api.start_acp_pair_live(p['operation_id'], True, p['gpt_pin'], ACP_PIN)['ok']
    wait(lambda: not service.busy)
    assert lane.engine.data['state'] == 'uncertain'
    assert lane.journal.find_blocking_operation() is not None
    assert not api.start_acp_pair_live(p['operation_id'], True, p['gpt_pin'], ACP_PIN)['ok']


def test_malformed_acp_and_tool_reject(setup, tmp_path):
    service, api, lane = setup
    # tool rejection is default mock path; malformed fail prompt
    p = preview_pair(service, lane, '@Cursor\nfail')
    assert api.start_acp_pair_live(p['operation_id'], True, p['gpt_pin'], ACP_PIN)['ok']
    wait(lambda: not service.busy)
    assert lane.engine.data['state'] in ('uncertain', 'blocked')
    assert not lane.gpt.deliveries


def test_cdp_start_refused_in_acp_mode(setup):
    service, api, lane = setup
    p = preview_pair(service, lane)
    assert not api.start_auto_transfer_live(p['operation_id'], True, p['gpt_pin'], ACP_PIN)['ok']


def test_register_acp_grant_not_global(setup):
    service, api, lane = setup
    p = preview_pair(service, lane)
    lane.authorize(p['operation_id'], True, p['gpt_pin'], ACP_PIN)
    with pytest.raises(HostSendDenied):
        register_acp_pair_grant(lane.auth)
    lane.auth.revoke()
    lane.engine.stop()


def test_selection_never_arms(setup):
    service, api, lane = setup
    assert lane.engine.grant is None
    assert not service.busy
    state = service.get_auto_transfer_live_state()
    assert state['acp_handoff_available'] is True
    assert state.get('permitted') is not True
    assert state['cursor_transport']=='acp'


def test_ordering_unproven_without_witness(tmp_path):
    saved = dict(version=1, state='idle', seen=['anchor'], used_payloads=[],
                 observation_baselines=[dict(gpt_pin='main', anchor_id='anchor', skipped_ids=['anchor'])])
    rows = [row('historic-unknown', 'assistant', 'old'), row('maybe-new', 'assistant', '@Cursor\nX')]
    window = resolve_observation_window(rows, saved, 'main')
    assert window['status'] == 'ordering_unproven'
    assert window['rows'] == []


def test_witness_chain_allows_detection(tmp_path):
    text = '@Cursor\nWitnessed'
    from cli_dispatcher.auto_transfer import sha
    saved = dict(version=1, state='idle', seen=['anchor', 'mid'], used_payloads=[],
                 observation_baselines=[dict(gpt_pin='main', anchor_id='anchor', skipped_ids=['anchor', 'mid'])],
                 order_witnesses=[dict(id='mid', sha256=sha('middle'), gpt_pin='main', after_anchor=True,anchor_id='anchor',receipt_id=None)])
    rows = [row('mid', 'assistant', 'middle'), row('cmd', 'assistant', text)]
    window = resolve_observation_window(rows, saved, 'main')
    assert window['status'] == 'witness_ready'
    assert [r['id'] for r in window['rows']] == ['mid','cmd']


def test_readiness_poll_never_uses_cursor_cdp(setup, monkeypatch):
    service, api, lane = setup
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.list_cursor_workbenches',
                        lambda *_: (_ for _ in ()).throw(AssertionError('Cursor CDP')))
    state = service.get_auto_transfer_live_state()
    assert state['cursor_cdp_status'] == 'not_required'
    assert state['acp_handoff_available'] is True


def test_witness_does_not_cross_a_newer_boundary(tmp_path):
    from cli_dispatcher.observation_order import record_order_witnesses
    saved=write_baseline(tmp_path)
    rows=[row('mid','assistant','Known post-boundary')]
    saved['order_witnesses']=record_order_witnesses(saved,'main',rows)
    saved['observation_baselines'].append(dict(id='later',gpt_pin='main',anchor_id='later-anchor'))
    window=resolve_observation_window(rows+[row('historical','assistant','@Cursor\nOld')],saved,'main')
    assert window['status']=='ordering_unproven' and not window['rows']


def test_witnessed_unconsumed_command_survives_anchor_virtualization(setup):
    service,api,lane=setup
    lane.gpt.data['rows'].append(row('new-task','assistant','@Cursor\nWitness task'))
    service.get_auto_transfer_live_state()  # stable first read persists ordering proof
    lane.gpt.data['rows']=lane.gpt.data['rows'][-1:]
    state=service.get_auto_transfer_live_state()
    p=state['preview'];assert p and p['source_message_id']=='new-task'
    assert api.start_acp_pair_live(p['operation_id'],True,'main',ACP_PIN)['ok']
    wait(lambda:not service.busy)
    assert lane.engine.data['state']=='complete' and len(lane.cursor.deliveries)==1


def test_virtual_window_overlaps_only_on_completed_user_turn(setup):
    service, _, lane = setup
    overlap = row('user-turn', 'user', 'context')
    lane.gpt.data['rows'].append(overlap)
    service.get_auto_transfer_live_state()
    lane.gpt.data['rows'] = [overlap, row('fresh', 'assistant', '@Cursor\nReview')]
    service.get_auto_transfer_live_state()
    assert service.get_auto_transfer_live_state()['preview']['source_message_id'] == 'fresh'
    for changed in (dict(role='assistant'), dict(text='edited'), dict(complete=False)):
        window = resolve_observation_window([dict(overlap, **changed)], lane.engine.data, 'main')
        assert window['status'] == 'ordering_unproven'
    assert not lane.cursor.deliveries


def test_reconnect_preserves_unconsumed_post_boundary_command(setup):
    service,api,old=setup
    old.close();service.acp_pair=None
    def factory(target_id,pin,owner):
        endpoint=FakeGpt(target_id,pin,owner)
        endpoint.data['rows'].append(row('restart-task','assistant','@Cursor\nAfter restart'))
        return endpoint
    service._acp_gpt_factory=factory
    service.auto_connect_auto_transfer_chats('gpt:main:t','')
    lane=service.acp_pair
    # The first polling frame after connection already lost the anchor.
    lane.gpt.data['rows'] = lane.gpt.data['rows'][-1:]
    service.get_auto_transfer_live_state();p=service.get_auto_transfer_live_state()['preview']
    assert p and api.start_acp_pair_live(p['operation_id'],True,'main',ACP_PIN)['ok']
    wait(lambda:not service.busy)
    assert lane.engine.data['state']=='complete' and lane.cursor.deliveries==['After restart']


def test_unproven_order_recovers_only_after_real_anchor_returns(setup):
    service,api,lane=setup
    original=deepcopy(lane.gpt.data['rows'])
    lane.gpt.data['rows']=[row('unknown','assistant','@Cursor\nCannot order')]
    state=service.get_auto_transfer_live_state()
    assert not state['live_available'] and not state.get('preview')
    lane.gpt.data['rows']=original+[row('after-proof','assistant','@Cursor\nProved')]
    service.get_auto_transfer_live_state();state=service.get_auto_transfer_live_state()
    assert state['preview'] and state['preview']['source_message_id']=='after-proof'
    assert not lane.cursor.deliveries and lane.auth is None


def test_acp_gpt_baseline_marks_old_tasks_and_checks_the_boundary(tmp_path):
    from cli_dispatcher.observation_order import candidate_commands
    journal = SendJournal(tmp_path / 'journal.sqlite3')
    lane = AcpAutoTransfer(
        tmp_path / 'auto_transfer_cdp', legacy_check=lambda _pin: True,
        gpt_factory=lambda *_args: None,
        client_factory=lambda _directory: (_ for _ in ()).throw(AssertionError('CLI')),
        journal=journal,
    )
    gpt = FakeGpt('target', 'main', lane)
    old = '@Cursor\nСтарое задание'
    gpt.data['rows'] = [row('user-1', 'user', 'hi'), row('old', 'assistant', old), row('tail', 'assistant', 'Готово')]
    snap = lane.connect(gpt)
    assert snap['baseline_required'] is True and snap['can_initialize_baseline'] is True
    with pytest.raises(ValueError, match='Подтвердите'):
        lane.initialize_gpt_baseline('main', False)
    done = lane.initialize_gpt_baseline('main', True)
    assert done['baseline_required'] is False and done['baseline_anchor'] == 'tail'
    assert done['ordering_status'] == 'ready' and lane.cursor.deliveries == []
    saved = json.loads((tmp_path / 'auto_transfer_cdp' / 'state.json').read_text(encoding='utf-8'))
    window = resolve_observation_window(gpt.read()['rows'], saved, 'main')
    assert window['status'] == 'ready' and window['anchor'] == 'tail' and window['rows'] == []
    assert candidate_commands([row('copy', 'assistant', old)], saved) == []
    assert [item['id'] for item in candidate_commands([row('new', 'assistant', '@Cursor\nНовое')], saved)] == ['new']
    lane.close()


def test_uncertain_journal_blocks_acp_baseline(tmp_path):
    from bridge.send_journal import SendResult
    journal = SendJournal(tmp_path / 'journal.sqlite3')
    source = SimpleNamespace(journal_identity='acp-live|bridge')
    target = SimpleNamespace(journal_identity='acp-live|cursor-cli')
    operation_id = journal.begin_send(
        source=source, recipient=target, raw_source_response='op\ntext', send_payload='text',
        operation_id='a' * 32,
    )
    journal.mark_unresolved(operation_id, result=SendResult.UNCERTAIN, exception_text='protocol')
    lane = AcpAutoTransfer(
        tmp_path / 'auto_transfer_cdp', legacy_check=lambda _pin: True,
        gpt_factory=lambda *_args: None, client_factory=lambda _directory: None, journal=journal,
    )
    with pytest.raises(ValueError, match='uncertain'):
        lane.connect(FakeGpt('target', 'main', lane))
    journal.close()


def test_active_pair_keeps_stop_available_without_starting_second_prompt(setup):
    service,api,lane=setup
    p=preview_pair(service,lane)
    assert api.start_acp_pair_live(p['operation_id'],True,'main',ACP_PIN)['ok']
    active=service.get_auto_transfer_live_state()
    assert active['permitted'] and active['operation_id']==p['operation_id']
    assert active['cursor_transport']=='acp'
    assert api.stop_acp_pair_live(p['operation_id'])['ok']
    wait(lambda:not service.busy)
    assert lane.auth.revoked and lane.engine.grant is None and len(lane.gpt.deliveries)==0
