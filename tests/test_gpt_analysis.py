"""Synthetic offline analysis. No actual Chrome/Cursor, CDP or process ARM."""
import hashlib
import json
import threading
from pathlib import Path

import pytest

from cli_dispatcher.gpt_analysis import (
    AnalysisBlocked, GptAnalysisOffline, OfflineAnalysisProvider, load_synthetic_snapshot,
)

PIN = '00000000-0000-4000-8000-000000000001'
OTHER_PIN = '00000000-0000-4000-8000-000000000002'
FIXTURE = Path(__file__).parent / 'fixtures/gpt_analysis/synthetic_snapshot.json'


@pytest.fixture
def setup(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp('ga')
    snapshots = tmp_path / 'snapshots'; snapshots.mkdir()
    shot = snapshots / 'fixture.json'; shot.write_bytes(FIXTURE.read_bytes())
    service = GptAnalysisOffline(tmp_path / 'state', snapshots)
    yield service, shot
    service.close()


def approved(s, shot, pin=PIN):
    preview = s.prepare(shot, pin)
    token = s.approve_offline(preview['operation_id'], pin, confirm=True)
    return preview, token


def test_exact_raw_hash_one_confirmation_one_offline_turn_and_separate_result(setup):
    s, shot = setup
    p = s.prepare(shot, PIN)
    assert p['sha256'] == hashlib.sha256(shot.read_bytes()).hexdigest()
    assert p['snapshot_id'] == 'synthetic-demo-001'
    assert s.provider.calls == []
    with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], 'no approval', PIN)
    with pytest.raises(AnalysisBlocked): s.approve_offline(p['operation_id'], PIN)
    grant = s.approve_offline(p['operation_id'], PIN, confirm=True)
    with pytest.raises(AnalysisBlocked): s.approve_offline(p['operation_id'], PIN, confirm=True)
    result = s.run_offline(p['operation_id'], grant, PIN)
    assert result['transport'] == 'offline'
    assert result['snapshot_sha256'] == p['sha256']
    assert result['pin'] == PIN
    assert len(s.provider.calls) == 1
    sent = s.provider.calls[0]
    assert sent['raw'].encode('utf-8') == shot.read_bytes()
    assert sent['payload_sha256'] == hashlib.sha256(sent['payload'].encode()).hexdigest()
    assert p['operation_id'] in sent['payload']
    assert s.get_result(p['operation_id']) == result
    with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], grant, PIN)
    with pytest.raises(AnalysisBlocked): s.prepare(shot, PIN)
    s.close()
    with_new_instance = GptAnalysisOffline(s.root.parent, s.snapshots)
    try:
        assert with_new_instance.get_result(p['operation_id']) == result
        with pytest.raises(AnalysisBlocked): with_new_instance.prepare(shot, PIN)
        assert with_new_instance.provider.calls == []
    finally: with_new_instance.close()


@pytest.mark.parametrize('when', ['approval', 'run', 'response'])
def test_pin_mismatch_never_counts_as_success(setup, when):
    s, shot = setup
    p = s.prepare(shot, PIN)
    if when == 'approval':
        with pytest.raises(AnalysisBlocked): s.approve_offline(p['operation_id'], OTHER_PIN, confirm=True)
    else:
        token = s.approve_offline(p['operation_id'], PIN, confirm=True)
        if when == 'run':
            with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, OTHER_PIN)
        else:
            s.provider.response_pin = OTHER_PIN
            assert s.run_offline(p['operation_id'], token, PIN)['state'] == 'uncertain'
            with pytest.raises(AnalysisBlocked): s.get_result(p['operation_id'])
    assert len(s.provider.calls) == (1 if when == 'response' else 0)


def test_file_change_including_whitespace_revokes_old_approval(setup):
    s, shot = setup
    p, token = approved(s, shot)
    original = shot.read_bytes(); shot.write_bytes(original + b'\n')
    with pytest.raises(AnalysisBlocked, match='изменилось'): s.run_offline(p['operation_id'], token, PIN)
    shot.write_bytes(original)
    with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, PIN)
    assert not s.provider.calls


def test_stop_before_dispatch_revokes_grant_without_turn(setup):
    s, shot = setup
    p, token = approved(s, shot)
    s.stop(p['operation_id'])
    with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, PIN)
    assert not s.provider.calls and not s.get_state()['journal']


def test_stop_inflight_is_persistently_uncertain_no_retry(setup):
    s, shot = setup
    s.provider.behavior = 'wait'
    p, token = approved(s, shot)
    results = []
    worker = threading.Thread(target=lambda: results.append(s.run_offline(p['operation_id'], token, PIN)))
    worker.start()
    try:
        assert s.provider.entered.wait(5)
        on_disk = json.loads(s.path.read_text(encoding='utf-8'))
        assert on_disk['journal'][PIN]['state'] == 'pending'
        with pytest.raises(AnalysisBlocked): s.prepare(shot, PIN)
        s.stop(p['operation_id']); worker.join(5)
        assert not worker.is_alive() and results[0]['state'] == 'stopped'
        assert s.get_state()['journal'][PIN]['state'] == 'uncertain'
        assert p['payload_sha256'] in s.get_state()['journal'][PIN]['blocked']
        with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, PIN)
        s.close()
        again = GptAnalysisOffline(s.root.parent, s.snapshots)
        try:
            with pytest.raises(AnalysisBlocked): again.prepare(shot, PIN)
            assert again.get_state()['journal'][PIN]['state'] == 'uncertain'
            assert again.provider.calls == []
        finally: again.close()
    finally:
        if worker.is_alive(): s.stop(p['operation_id']); worker.join(5)


@pytest.mark.parametrize('fault', ['uncertain', 'error', 'raise'])
def test_send_error_is_not_retried_or_accepted(setup, fault):
    s, shot = setup
    s.provider.behavior = fault
    p, token = approved(s, shot)
    result = s.run_offline(p['operation_id'], token, PIN)
    assert result['state'] == 'uncertain' and result['resend_forbidden']
    assert len(s.provider.calls) == 1
    assert not (s.root / 'analysis_results').exists()
    with pytest.raises(AnalysisBlocked): s.prepare(shot, PIN)
    with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, PIN)


def test_pending_restart_does_not_restore_approval_or_clear_guard(setup):
    s, shot = setup
    p, token = approved(s, shot)
    # Simulated crash checkpoint: persisted BEFORE provider entry, no real send.
    s.state['requests'][p['operation_id']] = dict(operation_id=p['operation_id'], pin=PIN,
        snapshot_id=p['snapshot_id'], sha256=p['sha256'], payload_sha256=p['payload_sha256'],
        state='pending', transport='offline')
    s.state['journal'][PIN] = dict(state='pending', digest=p['payload_sha256'], blocked=[], operation_id=p['operation_id'])
    s._save(); s.close()
    again = GptAnalysisOffline(s.root.parent, s.snapshots)
    try:
        assert again.get_state()['journal'][PIN]['state'] == 'pending'
        assert again.get_state()['requests'][p['operation_id']]['state'] == 'needs_user'
        with pytest.raises(AnalysisBlocked): again.run_offline(p['operation_id'], token, PIN)
        with pytest.raises(AnalysisBlocked): again.prepare(shot, PIN)
        assert not again.provider.calls
    finally: again.close()


@pytest.mark.parametrize('state', ['pending', 'uncertain'])
def test_shared_project_journal_is_respected_and_unchanged(tmp_path, state):
    journal = tmp_path / 'sessions.json'
    journal.write_text(json.dumps({'chrome_operations': {PIN: {'state': state, 'digest': 'a'*64, 'blocked': []}}}), encoding='utf-8')
    before = journal.read_bytes()
    s = GptAnalysisOffline(tmp_path / 'state', FIXTURE.parent, sessions_paths=[journal])
    try:
        with pytest.raises(AnalysisBlocked, match='существующий журнал'): s.prepare(FIXTURE, PIN)
        assert journal.read_bytes() == before
        assert not s.provider.calls
    finally: s.close()


def test_duplicate_previews_and_different_chat_cannot_replay_same_snapshot(setup):
    s, shot = setup
    a, grant_a = approved(s, shot)
    b, grant_b = approved(s, shot)
    assert s.run_offline(a['operation_id'], grant_a, PIN)['transport'] == 'offline'
    with pytest.raises(AnalysisBlocked): s.run_offline(b['operation_id'], grant_b, PIN)
    with pytest.raises(AnalysisBlocked): s.prepare(shot, OTHER_PIN)
    assert len(s.provider.calls) == 1


def test_second_process_cannot_share_same_analysis_ledger(setup):
    s, _ = setup
    with pytest.raises(RuntimeError): GptAnalysisOffline(s.root.parent, s.snapshots)


def test_real_provider_and_process_arm_are_not_an_offline_permission(setup, monkeypatch):
    from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider
    from bridge.host_send_gate import assert_granted_submit, HostSendDenied
    from cli_dispatcher.live_send_auth import is_live_send_armed
    s, shot = setup
    before = is_live_send_armed()
    real = ChromeGptProvider(pin=PIN)
    monkeypatch.setattr(real, 'send', lambda *a, **kw: pytest.fail('No real provider call'))
    with pytest.raises(AnalysisBlocked): GptAnalysisOffline(s.root.parent, s.snapshots, provider=real)
    p, token = approved(s, shot)
    with pytest.raises(HostSendDenied): assert_granted_submit('not authorized')
    offline = s.provider; s.provider = real
    try:
        with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, PIN)
    finally: s.provider = offline
    assert not s.provider.calls and is_live_send_armed() == before


@pytest.mark.parametrize('change', ['real', 'unknown', 'float', 'bool', 'range', 'duplicate', 'nonfinite', 'large'])
def test_input_rejects_real_or_invalid_snapshot(setup, change):
    s, shot = setup
    obj = json.loads(shot.read_text())
    if change == 'real': obj['synthetic'] = False
    if change == 'unknown': obj['payload']['api_key'] = 'not allowed'
    if change == 'float': obj['payload']['sample_count'] = 20.0
    if change == 'bool': obj['payload']['signal_count'] = True
    if change == 'range': obj['payload']['signal_count'] = 21
    raw = json.dumps(obj)
    if change == 'duplicate': raw = raw.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1')
    if change == 'nonfinite': raw = raw.replace('"sample_count": 20', '"sample_count": NaN')
    if change == 'large': raw += ' ' * 65536
    shot.write_text(raw, encoding='utf-8')
    with pytest.raises(AnalysisBlocked): s.prepare(shot, PIN)
    assert not s.provider.calls


def test_outside_file_and_corrupt_ledger_fail_closed(setup, tmp_path):
    s, shot = setup
    outside = tmp_path / 'outside.json'; outside.write_bytes(shot.read_bytes())
    with pytest.raises(AnalysisBlocked): s.prepare(outside, PIN)
    s.path.write_text('{broken', encoding='utf-8'); s.close()
    before = s.path.read_bytes()
    with pytest.raises(ValueError): GptAnalysisOffline(s.root.parent, s.snapshots)
    assert s.path.read_bytes() == before


def test_result_tamper_and_expired_approval_blocked(setup):
    s, shot = setup
    p, token = approved(s, shot)
    s.grants[p['operation_id']]['expires'] = 0
    with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, PIN)
    assert not s.provider.calls
    s.grants[p['operation_id']]['expires'] = float('inf')
    s.run_offline(p['operation_id'], token, PIN)
    (s.root / 'analysis_results' / (p['operation_id']+'.json')).write_text('{}', encoding='utf-8')
    with pytest.raises(AnalysisBlocked, match='изменился'): s.get_result(p['operation_id'])


def test_approval_dies_after_restart_before_any_dispatch(setup):
    s, shot = setup
    p, token = approved(s, shot)
    s.close()
    again = GptAnalysisOffline(s.root.parent, s.snapshots)
    try:
        with pytest.raises(AnalysisBlocked): again.run_offline(p['operation_id'], token, PIN)
        assert again.get_state()['requests'] == {} and not again.provider.calls
    finally: again.close()


def test_one_grant_cannot_be_used_for_a_different_snapshot(setup):
    s, shot = setup
    a, grant_a = approved(s, shot)
    data = json.loads(shot.read_text())
    data['snapshot_id'] = 'synthetic-demo-002'
    data['payload']['signal_count'] = 3
    other = shot.with_name('other.json'); other.write_text(json.dumps(data), encoding='utf-8')
    b, grant_b = approved(s, other)
    with pytest.raises(AnalysisBlocked): s.run_offline(b['operation_id'], grant_a, PIN)
    assert not s.provider.calls
    assert s.run_offline(a['operation_id'], grant_a, PIN)['snapshot_id'] == a['snapshot_id']


def test_singleton_guard_and_cursor_readiness_of_project_mode_unchanged(setup):
    from cli_dispatcher.task_authorization import infrastructure_ready
    s, shot = setup
    project_evidence = dict(backend_ok=True, cdp={'cdp_ok': True}, pin_open=True,
        chat={'authorized': True}, cursor_available=False, legacy_guard={'ok': True, 'blocked': False})
    assert not infrastructure_ready(project_evidence)  # Standard projects STILL require Cursor.
    p, token = approved(s, shot)
    assert s.run_offline(p['operation_id'], token, PIN)['transport'] == 'offline'
    assert s.get_state()['live_ready'] is False and s.get_state()['live_send_supported'] is False
    assert not infrastructure_ready(project_evidence)


def test_shared_guard_changed_after_approval_blocks_without_touching_it(setup):
    s, shot = setup
    shared = s.root.parent / 'shared_sessions.json'
    shared.write_text('{}', encoding='utf-8')
    s.sessions_paths = (shared,)
    p, token = approved(s, shot)
    shared.write_text(json.dumps({'chrome_operations': {PIN: {'state': 'uncertain', 'blocked': []}}}), encoding='utf-8')
    before = shared.read_bytes()
    with pytest.raises(AnalysisBlocked): s.run_offline(p['operation_id'], token, PIN)
    assert not s.provider.calls and shared.read_bytes() == before


def test_manually_checked_shared_journal_keeps_old_digest_blocked(setup):
    s, shot = setup
    p, token = approved(s, shot)
    shared = s.root.parent / 'checked_sessions.json'
    shared.write_text(json.dumps({'chrome_operations': {PIN: {'state': 'manually_checked',
        'blocked': [p['payload_sha256']]}}}), encoding='utf-8')
    s.sessions_paths = (shared,)
    before = shared.read_bytes()
    with pytest.raises(AnalysisBlocked, match='payload'): s.run_offline(p['operation_id'], token, PIN)
    assert not s.provider.calls and shared.read_bytes() == before


def test_missing_journal_record_after_crash_is_not_silently_accepted(setup):
    s, shot = setup
    p, token = approved(s, shot)
    s.run_offline(p['operation_id'], token, PIN)
    s.state['journal'].clear(); s._save(); s.close()
    before = s.path.read_bytes()
    with pytest.raises(AnalysisBlocked): GptAnalysisOffline(s.root.parent, s.snapshots)
    assert s.path.read_bytes() == before
