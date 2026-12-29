"""BRIDGE.M0 — production storage root, safe backup and two-source migration.

These tests run on isolated temporary trees only. They never touch the live
runtime, Native Messaging, the extension or the real bindings.
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from cli_dispatcher.storage_root import (
    MARKER_NAME,
    REPLACE_JOURNAL_NAME,
    StorageError,
    backup,
    backup_bundle,
    compare_snapshots,
    copy_sqlite,
    count_uncertain,
    detect_writers,
    discard_staging,
    ensure_production_root,
    entity_snapshot,
    inspect_root,
    is_production,
    migrate,
    migrate_bundle,
    plan_migration,
    production_root,
    recover_interrupted_replace,
    recreation_plan,
    refuse_same_environment,
    rollback,
    sha256_file,
    snapshot_problems,
    verify_migration,
)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


def _make_state(root: Path) -> Path:
    """Bridge data root (what lives in %TEMP%)."""
    state = root / 'state'
    _write_json(state / 'multi_agent' / 'agents.json', {'agents': {
        'BridgeCursor': {'executor': 'cursor_cli', 'repo': r'C:\Dev\DS\ChatGPT_Cursor_Bridge',
                         'cursor_acp': True, 'acp_session_id': 'aaaa-1'},
        'Codex': {'executor': 'codex', 'repo': r'C:\Dev\DS\ChatGPT_Cursor_Bridge'},
    }, 'default_alias': 'BridgeCursor'})
    _write_json(state / 'multi_agent' / 'lanes_queue.json',
                {'version': 1, 'lanes': {'BridgeCursor': {'queue': []}}})
    _write_json(state / 'multi_agent' / 'results' / 'BridgeCursor' / 't1.json',
                {'task_id': 't1', 'status': 'sent'})
    _write_json(state / 'multi_agent' / 'activity' / 'index.json',
                {'order': ['t1'], 'meta': {'t1': {'alias': 'BridgeCursor'}}})
    _write_json(state / 'multi_agent' / 'contexts' / 'BridgeCursor.json',
                {'project_id': 'BridgeCursor', 'tasks': [], 'results': []})
    _write_json(state / 'gpt_return' / 'queue.json', {'items': [
        {'item_id': 'a', 'status': 'sent'},
        {'item_id': 'b', 'status': 'uncertain'},
        {'item_id': 'c', 'status': 'uncertain'},
        {'item_id': 'd', 'status': 'not_attempted'},
    ], 'sent_digests': ['d1']})
    _write_json(state / 'transfer_mode_prefs.json', {'auto_send': True, 'auto_return': True})
    _write_json(state / 'notifications.json', {'mode': 'all'})
    _write_json(state / 'delivery_seen.json', {'version': 1, 'pins': {'p1': ['x', 'y']}})
    _write_json(state / 'cursor_cli_session.json', {'session_id': 's1', 'cwd': r'C:\Dev\DS\Search_JF'})
    _write_json(state / 'project_catalog.json', {'version': 1, 'extras': []})
    (state / 'desktop_events.jsonl').write_text(
        '{"ts":1,"event":"ui_ready"}\n{"ts":2,"event":"task_done"}\n', encoding='utf-8')
    return root


def _make_inbox(root: Path) -> Path:
    """Native Messaging directory (what lives in work/chrome-handoff-install)."""
    root.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(root / 'experimental-inbox.sqlite3'))
    try:
        con.executescript('''
          CREATE TABLE source(id INTEGER PRIMARY KEY CHECK(id=1), pin TEXT, doc TEXT, lease TEXT);
          CREATE TABLE events(id INTEGER PRIMARY KEY, pin TEXT, response_id TEXT, state TEXT);
        ''')
        con.execute("INSERT INTO source VALUES(1,'pin-1','doc-1','lease-1')")
        con.execute("INSERT INTO events VALUES(1,'pin-1','resp-1','pending')")
        con.commit()
    finally:
        con.close()
    _write_json(root / 'config.json', {
        'extension_id': 'onmcilbboaceckohhpdkmhjlhndcdjea',
        'pin': '0000c006-0000-4000-8000-00000000c006',
        'inbox': str(root / 'experimental-inbox.sqlite3'),
        'binding_id': '1cec271ef440456897b704c0ba6112c4',
    })
    _write_json(root / 'return-endpoint.json', {'port': 51123, 'key': 'k', 'pid': 1})
    return root


def _make_source(root: Path) -> Path:
    """Legacy single-root source: state + inbox in one directory."""
    _make_state(root)
    return _make_inbox(root)


def _make_two_sources(base: Path) -> tuple[Path, Path]:
    state_root = _make_state(base / 'sandbox')
    inbox_root = _make_inbox(base / 'install')
    return state_root, inbox_root


# ---------------- storage root ----------------

def test_production_root_uses_localappdata(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'Local'))
    root = production_root()
    assert root == tmp_path / 'Local' / 'Bridge'
    assert root.name == 'Bridge'


def test_production_root_refuses_without_localappdata(monkeypatch):
    monkeypatch.delenv('LOCALAPPDATA', raising=False)
    with pytest.raises(StorageError, match='localappdata_missing'):
        production_root()


def test_ensure_production_root_writes_marker(tmp_path):
    root = ensure_production_root(tmp_path / 'Bridge')
    assert (root / MARKER_NAME).is_file()
    assert is_production(root)
    before = (root / MARKER_NAME).read_text(encoding='utf-8')
    ensure_production_root(root)
    assert (root / MARKER_NAME).read_text(encoding='utf-8') == before


def test_environments_must_differ(tmp_path):
    same = tmp_path / 'one'
    same.mkdir()
    with pytest.raises(StorageError, match='same_environment'):
        refuse_same_environment(same, same)
    inner = same / 'child'
    with pytest.raises(StorageError, match='target_inside_source'):
        refuse_same_environment(same, inner)


# ---------------- SQLite ----------------

def test_sqlite_copied_via_backup_api_while_open(tmp_path):
    src = _make_source(tmp_path / 'src')
    db = src / 'experimental-inbox.sqlite3'
    live = sqlite3.connect(str(db))
    try:
        live.execute("INSERT INTO events VALUES(2,'pin-1','resp-2','pending')")
        live.commit()
        info = copy_sqlite(db, tmp_path / 'out.sqlite3')
    finally:
        live.close()
    assert info['tables'] == ['events', 'source']
    con = sqlite3.connect(str(tmp_path / 'out.sqlite3'))
    try:
        assert con.execute('select count(*) from events').fetchone()[0] == 2
        assert con.execute('select pin from source').fetchone()[0] == 'pin-1'
    finally:
        con.close()


def test_sqlite_missing_is_refused(tmp_path):
    with pytest.raises(StorageError, match='sqlite_missing'):
        copy_sqlite(tmp_path / 'nope.sqlite3', tmp_path / 'out.sqlite3')


# ---------------- uncertain protection ----------------

def test_uncertain_counted_without_mutation(tmp_path):
    src = _make_source(tmp_path / 'src')
    queue = src / 'state' / 'gpt_return' / 'queue.json'
    before = queue.read_bytes()
    info = count_uncertain(queue)
    assert info['uncertain'] == 2
    assert info['total'] == 4
    assert queue.read_bytes() == before, 'counting must not rewrite the queue'


def test_missing_queue_is_not_an_error(tmp_path):
    info = count_uncertain(tmp_path / 'absent.json')
    assert info == dict(present=False, total=0, uncertain=0)


def test_uncertain_count_follows_the_actual_snapshot(tmp_path):
    """No fixed number anywhere: the count is whatever the queue holds now."""
    src = _make_source(tmp_path / 'src')
    queue = src / 'state' / 'gpt_return' / 'queue.json'
    data = json.loads(queue.read_text(encoding='utf-8'))
    data['items'].extend({'item_id': f'u{i}', 'status': 'uncertain'} for i in range(5))
    _write_json(queue, data)
    plan = plan_migration(src, tmp_path / 'prod')
    assert plan.uncertain_before == 7          # 2 original + 5 added
    assert plan.entities['queue']['uncertain'] == 7


# ---------------- plan ----------------

def test_plan_lists_data_and_counts_uncertain(tmp_path):
    src = _make_source(tmp_path / 'src')
    plan = plan_migration(src, tmp_path / 'dst')
    assert 'multi_agent' in plan.json_dirs
    assert 'gpt_return' in plan.json_dirs
    assert 'experimental-inbox.sqlite3' in plan.sqlite_files
    assert 'delivery_seen.json' in plan.json_files
    assert plan.uncertain_before == 2
    assert plan.as_dict()['ready'] is True


def test_plan_reports_archive_and_recreated_files(tmp_path):
    src = _make_source(tmp_path / 'src')
    plan = plan_migration(src, tmp_path / 'dst')
    assert 'desktop_events.jsonl' in plan.archive_files
    assert 'config.json' in plan.recreated
    assert 'return-endpoint.json' in plan.recreated
    assert 'config.json' not in plan.json_files
    assert 'return-endpoint.json' not in plan.json_files


def test_plan_refuses_empty_source(tmp_path):
    empty = tmp_path / 'empty'
    empty.mkdir()
    plan = plan_migration(empty, tmp_path / 'dst')
    assert 'nothing_to_copy' in plan.blockers
    assert plan.as_dict()['ready'] is False


def test_plan_is_read_only(tmp_path):
    src = _make_source(tmp_path / 'src')
    snapshot = {p: p.read_bytes() for p in src.rglob('*') if p.is_file()}
    plan_migration(src, tmp_path / 'dst')
    for path, content in snapshot.items():
        assert path.read_bytes() == content, f'{path} changed during planning'
    assert not (tmp_path / 'dst').exists()


# ---------------- two sources ----------------

def test_two_sources_plan_sees_both_roots(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    plan = plan_migration(state_root, tmp_path / 'prod', inbox=inbox_root)
    assert plan.inbox_source == inbox_root
    assert plan.sqlite_files == ['experimental-inbox.sqlite3']
    assert 'multi_agent' in plan.json_dirs
    assert plan.as_dict()['ready'] is True


def test_missing_inbox_is_a_blocker_not_a_silent_skip(tmp_path):
    state_root, _ = _make_two_sources(tmp_path)
    absent = tmp_path / 'no-install'
    plan = plan_migration(state_root, tmp_path / 'prod', inbox=absent)
    assert 'missing_required:experimental-inbox.sqlite3' in plan.blockers
    assert 'missing_required:config.json' in plan.blockers
    assert plan.as_dict()['ready'] is False
    with pytest.raises(StorageError, match='missing_required'):
        migrate_bundle(state_root, absent, tmp_path / 'prod')


def test_missing_registry_is_a_blocker(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    (state_root / 'state' / 'multi_agent' / 'agents.json').unlink()
    plan = plan_migration(state_root, tmp_path / 'prod', inbox=inbox_root)
    assert 'missing_required:multi_agent/agents.json' in plan.blockers


def test_missing_queue_is_a_blocker(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    (state_root / 'state' / 'gpt_return' / 'queue.json').unlink()
    plan = plan_migration(state_root, tmp_path / 'prod', inbox=inbox_root)
    assert 'missing_required:gpt_return/queue.json' in plan.blockers


def test_absent_optional_file_is_reported_not_hidden(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    (state_root / 'state' / 'delivery_seen.json').unlink()
    plan = plan_migration(state_root, tmp_path / 'prod', inbox=inbox_root)
    assert 'absent_optional:delivery_seen.json' in plan.warnings
    assert plan.as_dict()['ready'] is True


def test_two_source_migration_copies_inbox_and_state(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    manifest = migrate_bundle(state_root, inbox_root, dst)

    assert (dst / 'state' / 'multi_agent' / 'agents.json').is_file()
    assert (dst / 'state' / 'gpt_return' / 'queue.json').is_file()
    assert (dst / 'experimental-inbox.sqlite3').is_file()
    assert manifest['inbox_source'] == str(inbox_root)
    assert manifest['status'] == 'complete'
    # Bindings are recreated, never copied.
    assert not (dst / 'config.json').exists()
    # Source untouched.
    assert (state_root / 'state' / 'multi_agent' / 'agents.json').is_file()
    assert (inbox_root / 'experimental-inbox.sqlite3').is_file()


# ---------------- target protection ----------------

def test_existing_target_is_refused(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    dst.mkdir()
    (dst / 'keep.txt').write_text('live', encoding='utf-8')
    plan = plan_migration(state_root, dst, inbox=inbox_root)
    assert 'target_not_empty' in plan.blockers
    with pytest.raises(StorageError, match='target_not_empty'):
        migrate_bundle(state_root, inbox_root, dst)
    assert (dst / 'keep.txt').read_text(encoding='utf-8') == 'live'


def test_replace_moves_existing_target_aside(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    dst.mkdir()
    (dst / 'old.txt').write_text('old', encoding='utf-8')
    manifest = migrate_bundle(state_root, inbox_root, dst, replace=True)
    aside = Path(manifest['moved_aside'])
    assert aside.is_dir() and (aside / 'old.txt').read_text(encoding='utf-8') == 'old'
    assert (dst / 'state' / 'multi_agent' / 'agents.json').is_file()


# ---------------- interruption, partial copy, restart ----------------

def test_failed_copy_leaves_no_target_and_no_staging(tmp_path, monkeypatch):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'

    import cli_dispatcher.storage_root as storage

    def boom(*args, **kwargs):
        raise StorageError('simulated_interruption')

    monkeypatch.setattr(storage, 'copy_sqlite', boom)
    with pytest.raises(StorageError, match='simulated_interruption'):
        migrate_bundle(state_root, inbox_root, dst)
    assert not dst.exists(), 'target must not appear after an interruption'
    assert not (tmp_path / f'.prod{storage.STAGING_SUFFIX}').exists()


def test_interrupted_run_keeps_previous_target(tmp_path, monkeypatch):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    migrate_bundle(state_root, inbox_root, dst)
    before = (dst / 'state' / 'multi_agent' / 'agents.json').read_bytes()

    import cli_dispatcher.storage_root as storage

    def boom(*args, **kwargs):
        raise StorageError('simulated_interruption')

    monkeypatch.setattr(storage, 'copy_sqlite', boom)
    with pytest.raises(StorageError, match='simulated_interruption'):
        migrate_bundle(state_root, inbox_root, dst, replace=True)
    assert (dst / 'state' / 'multi_agent' / 'agents.json').read_bytes() == before


def test_stale_staging_is_discarded_on_rerun(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    import cli_dispatcher.storage_root as storage

    stale = tmp_path / f'.prod{storage.STAGING_SUFFIX}'
    stale.mkdir()
    (stale / 'junk.txt').write_text('partial', encoding='utf-8')
    assert discard_staging(dst) is True
    assert not stale.exists()
    migrate_bundle(state_root, inbox_root, dst)
    assert verify_migration(dst)['ok'] is True


def test_rerun_from_same_sources_is_stable(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    first = migrate_bundle(state_root, inbox_root, dst)
    second = migrate_bundle(state_root, inbox_root, dst, replace=True)
    assert first['uncertain_after'] == second['uncertain_after']
    assert verify_migration(dst)['ok'] is True


# ---------------- rollback ----------------

def test_rollback_removes_only_manifest_content(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    migrate_bundle(state_root, inbox_root, dst)
    result = rollback(dst)
    assert not dst.exists()
    assert result['source_preserved'] is True
    assert (state_root / 'state' / 'multi_agent' / 'agents.json').is_file()


def test_rollback_refuses_when_target_gained_files(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    migrate_bundle(state_root, inbox_root, dst)
    (dst / 'live-queue.json').write_text('{}', encoding='utf-8')
    with pytest.raises(StorageError, match='target_modified'):
        rollback(dst)
    assert dst.is_dir()


def test_rollback_refuses_foreign_directory(tmp_path):
    plain = tmp_path / 'plain'
    plain.mkdir()
    with pytest.raises(StorageError, match='target_not_production'):
        rollback(plain)


# ---------------- identity checks ----------------

def test_snapshot_reports_duplicate_queue_ids(tmp_path):
    src = _make_source(tmp_path / 'src')
    queue = src / 'state' / 'gpt_return' / 'queue.json'
    data = json.loads(queue.read_text(encoding='utf-8'))
    data['items'].append({'item_id': 'a', 'status': 'sent'})
    _write_json(queue, data)
    snap = entity_snapshot(src, src)
    assert snap['queue']['duplicate_ids'] == 1
    assert 'duplicate_queue_item_ids' in snapshot_problems(snap)
    assert 'duplicate_queue_item_ids' in plan_migration(src, tmp_path / 'p').blockers


def test_compare_snapshots_detects_lost_agent(tmp_path):
    src = _make_source(tmp_path / 'src')
    before = entity_snapshot(src, src)
    agents = src / 'state' / 'multi_agent' / 'agents.json'
    data = json.loads(agents.read_text(encoding='utf-8'))
    data['agents'].pop('Codex')
    _write_json(agents, data)
    after = entity_snapshot(src, src)
    assert 'agents.count' in compare_snapshots(before, after)


def test_compare_snapshots_detects_lost_sqlite_row(tmp_path):
    src = _make_source(tmp_path / 'src')
    before = entity_snapshot(src, src)
    con = sqlite3.connect(str(src / 'experimental-inbox.sqlite3'))
    try:
        con.execute('delete from events')
        con.commit()
    finally:
        con.close()
    after = entity_snapshot(src, src)
    problems = compare_snapshots(before, after)
    assert any(p.startswith('sqlite.rows:') for p in problems)


def test_verify_detects_lost_queue_item(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    migrate(src, dst)
    queue = dst / 'state' / 'gpt_return' / 'queue.json'
    data = json.loads(queue.read_text(encoding='utf-8'))
    data['items'] = [i for i in data['items'] if i['item_id'] != 'd']
    _write_json(queue, data)
    problems = verify_migration(dst)['problems']
    assert 'queue.total' in problems
    assert 'queue.item_ids_sha256' in problems


# ---------------- migration basics ----------------

def test_migration_copies_every_entity_and_preserves_source(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    manifest = migrate(src, dst)

    assert (dst / 'state' / 'multi_agent' / 'agents.json').is_file()
    assert (dst / 'state' / 'multi_agent' / 'lanes_queue.json').is_file()
    assert (dst / 'state' / 'multi_agent' / 'results' / 'BridgeCursor' / 't1.json').is_file()
    assert (dst / 'state' / 'gpt_return' / 'queue.json').is_file()
    assert (dst / 'state' / 'transfer_mode_prefs.json').is_file()
    assert (dst / 'state' / 'notifications.json').is_file()
    assert (dst / 'state' / 'delivery_seen.json').is_file()
    assert (dst / 'state' / 'cursor_cli_session.json').is_file()
    assert (dst / 'state' / 'desktop_events.jsonl').is_file()
    assert (dst / 'experimental-inbox.sqlite3').is_file()
    assert not (dst / 'config.json').exists()
    assert not (dst / 'return-endpoint.json').exists()
    assert manifest['recreated'] == ['config.json', 'return-endpoint.json']

    assert sha256_file(src / 'state' / 'multi_agent' / 'agents.json') == \
        sha256_file(dst / 'state' / 'multi_agent' / 'agents.json')
    assert (src / 'state' / 'multi_agent' / 'agents.json').is_file()
    assert manifest['source_preserved'] is True


def test_migration_keeps_uncertain_verbatim(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    migrate(src, dst)
    before = json.loads((src / 'state' / 'gpt_return' / 'queue.json').read_text(encoding='utf-8'))
    after = json.loads((dst / 'state' / 'gpt_return' / 'queue.json').read_text(encoding='utf-8'))
    assert after == before, 'queue must be copied unchanged'
    assert [i['status'] for i in after['items']].count('uncertain') == 2


def test_migration_marks_production_root(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    migrate(src, dst)
    assert is_production(dst)


def test_dry_run_writes_nothing(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    result = migrate(src, dst, dry_run=True)
    assert result['dry_run'] is True
    assert result['copied'] == []
    assert not dst.exists()


def test_migration_refuses_same_environment(tmp_path):
    src = _make_source(tmp_path / 'src')
    with pytest.raises(StorageError, match='same_environment'):
        migrate(src, src)


def test_verify_migration_passes_then_detects_tampering(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    migrate(src, dst)
    assert verify_migration(dst)['ok'] is True

    agents = dst / 'state' / 'multi_agent' / 'agents.json'
    agents.write_text('{"agents":{}}', encoding='utf-8')
    result = verify_migration(dst)
    assert result['ok'] is False
    assert any('sha_mismatch' in p for p in result['problems'])


def test_verify_migration_detects_uncertain_change(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    migrate(src, dst)
    queue = dst / 'state' / 'gpt_return' / 'queue.json'
    data = json.loads(queue.read_text(encoding='utf-8'))
    data['items'][1]['status'] = 'sent'   # a forbidden silent retry
    _write_json(queue, data)
    result = verify_migration(dst)
    assert 'uncertain_changed' in result['problems']


# ---------------- append-only journal ----------------

def test_journal_copied_byte_for_byte(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    migrate(src, dst)
    assert sha256_file(src / 'state' / 'desktop_events.jsonl') == \
        sha256_file(dst / 'state' / 'desktop_events.jsonl')
    assert (dst / 'state' / 'desktop_events.jsonl').read_bytes().count(b'\n') == 2


# ---------------- read-only inspection ----------------

def test_inspect_root_reports_without_writing(tmp_path):
    src = _make_source(tmp_path / 'src')
    dst = tmp_path / 'prod'
    migrate(src, dst)
    before = {p: p.read_bytes() for p in dst.rglob('*') if p.is_file()}
    info = inspect_root(dst)
    assert info['marker'] is True
    assert info['state_present'] is True
    assert info['agents'] == ['BridgeCursor', 'Codex']
    assert info['queue']['uncertain'] == 2
    assert info['sqlite'][0]['integrity'] == 'ok'
    assert info['sqlite'][0]['tables'] == ['events', 'source']
    assert info['sqlite'][0]['rows'] == {'events': 1, 'source': 1}
    assert 'config.json' in info['recreated_missing']
    assert info['missing_required'] == []
    assert info['staging_present'] is False
    after = {p: p.read_bytes() for p in dst.rglob('*') if p.is_file()}
    assert after == before, 'inspection must be read-only'


def test_inspect_root_tolerates_absent_root(tmp_path):
    info = inspect_root(tmp_path / 'nothing')
    assert info['marker'] is False
    assert info['state_present'] is False
    assert info['agents'] is None
    assert info['queue']['uncertain'] == 0
    assert 'experimental-inbox.sqlite3' in info['missing_required']


def test_inspect_two_sources(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    info = inspect_root(state_root, inbox=inbox_root)
    assert info['inbox_source'] == str(inbox_root)
    assert info['sqlite'][0]['name'] == 'experimental-inbox.sqlite3'
    assert info['missing_required'] == []


# ---------------- recreation plan ----------------

def test_recreation_plan_keeps_pin_and_drops_binding(tmp_path):
    src = _make_source(tmp_path / 'src')
    plan = recreation_plan(src, tmp_path / 'prod')
    names = [row['name'] for row in plan['files']]
    assert names == ['config.json', 'return-endpoint.json']
    config = plan['files'][0]
    assert config['binding_dropped'] is True
    assert 'onmcilbboaceckohhpdkmhjlhndcdjea' in config['command']
    assert '0000c006-0000-4000-8000-00000000c006' in config['command']
    assert str(src / 'experimental-inbox.sqlite3') not in config['command']


def test_recreation_plan_reads_the_inbox_source(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    plan = recreation_plan(state_root, tmp_path / 'prod', inbox=inbox_root)
    assert plan['files'][0]['name'] == 'config.json'
    assert plan['files'][0]['binding_dropped'] is True


def test_recreation_plan_without_config(tmp_path):
    empty = tmp_path / 'empty'
    empty.mkdir()
    assert recreation_plan(empty, tmp_path / 'prod') == {
        'target': str(tmp_path / 'prod'), 'files': []}


# ---------------- backup ----------------

def test_backup_copies_root_and_leaves_source(tmp_path):
    src = _make_source(tmp_path / 'src')
    dest = tmp_path / 'backup-1'
    manifest = backup(src, dest)
    assert manifest['kind'] == 'backup'
    assert (dest / 'state' / 'multi_agent' / 'agents.json').is_file()
    assert (dest / 'experimental-inbox.sqlite3').is_file()
    assert (dest / 'backup-manifest.json').is_file()
    assert (src / 'state' / 'multi_agent' / 'agents.json').is_file()


def test_backup_refuses_non_empty_destination(tmp_path):
    src = _make_source(tmp_path / 'src')
    dest = tmp_path / 'backup-1'
    dest.mkdir()
    (dest / 'existing.txt').write_text('x', encoding='utf-8')
    with pytest.raises(StorageError, match='destination_not_empty'):
        backup(src, dest)


def test_backup_refuses_missing_root(tmp_path):
    with pytest.raises(StorageError, match='root_missing'):
        backup(tmp_path / 'absent', tmp_path / 'backup-1')


def test_backup_bundle_covers_both_sources(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dest = tmp_path / 'bundle'
    manifest = backup_bundle(state_root, inbox_root, dest)
    assert manifest['kind'] == 'backup-bundle'
    assert set(manifest['sources']) == {'state', 'inbox'}
    assert (dest / 'state' / 'state' / 'multi_agent' / 'agents.json').is_file()
    assert (dest / 'inbox' / 'experimental-inbox.sqlite3').is_file()
    assert (dest / 'backup-manifest.json').is_file()
    assert manifest['entities']['queue']['uncertain'] == 2
    # Sources intact.
    assert (state_root / 'state' / 'gpt_return' / 'queue.json').is_file()
    assert (inbox_root / 'config.json').is_file()


# ---------------- no re-execution ----------------

def test_migration_does_not_import_or_call_delivery(tmp_path):
    """The storage layer must stay offline: no dispatcher, no relay.

    The check is about *coupling*, not about words: the module may name a
    process it wants to detect (``detect_writers``), but it must never import
    the dispatcher/native-host modules or spawn/HTTP anything.
    """
    import inspect

    from cli_dispatcher import storage_root

    source = inspect.getsource(storage_root)
    for forbidden in ('gpt_return_protocol', 'desktop_service',
                      'subprocess', 'Popen', 'urlopen', 'requests.'):
        assert forbidden not in source, f'storage layer must not touch {forbidden}'
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(('import ', 'from ')):
            assert 'native_host' not in stripped, f'must not import: {stripped}'
            assert 'native_store' not in stripped, f'must not import: {stripped}'


def test_m0_2_mandatory_no_replay_on_production_launch(tmp_path):
    """MANDATORY for the future Production launch (M0.4).

    Migration must never execute a queued command or deliver a result. This test
    pins the contract: after a migration the queue is byte-identical, no dedup
    entry is added, the manifest records no delivery attempt, and rollback does
    not execute anything either.
    """
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'

    source_queue = (state_root / 'state' / 'gpt_return' / 'queue.json').read_bytes()
    source_seen = (state_root / 'state' / 'delivery_seen.json').read_bytes()
    source_inbox = sha256_file(inbox_root / 'experimental-inbox.sqlite3')

    manifest = migrate_bundle(state_root, inbox_root, dst)

    # 1. Queue copied byte-for-byte: no status was advanced, nothing replayed.
    assert (dst / 'state' / 'gpt_return' / 'queue.json').read_bytes() == source_queue
    statuses = count_uncertain(dst / 'state' / 'gpt_return' / 'queue.json')['statuses']
    assert statuses == {'sent': 1, 'uncertain': 2, 'not_attempted': 1}

    # 2. Dedup ledger unchanged: no delivery was recorded as seen.
    assert (dst / 'state' / 'delivery_seen.json').read_bytes() == source_seen

    # 3. Inbox copied consistently and not mutated by a delivery.
    assert sha256_file(inbox_root / 'experimental-inbox.sqlite3') == source_inbox
    assert (dst / 'experimental-inbox.sqlite3').is_file()

    # 4. The manifest describes a copy, not an execution.
    assert manifest['status'] == 'complete'
    for key in ('sent', 'delivered', 'executed', 'attempts'):
        assert key not in manifest
    assert manifest['uncertain_before'] == manifest['uncertain_after'] == 2

    # 5. Rollback removes the copy without touching the queue or the sources.
    rollback(dst)
    assert (state_root / 'state' / 'gpt_return' / 'queue.json').read_bytes() == source_queue
    assert (inbox_root / 'config.json').is_file()


# ---------------- M0.2 review fixes ----------------

def test_missing_inbox_is_a_blocker_when_required(tmp_path):
    """The production procedure must not accept a missing second source."""
    state_root, _ = _make_two_sources(tmp_path)
    plan = plan_migration(state_root, tmp_path / 'prod', require_inbox=True)
    assert 'inbox_not_specified' in plan.blockers
    assert plan.as_dict()['ready'] is False
    with pytest.raises(StorageError, match='inbox_not_specified'):
        migrate_bundle(state_root, None, tmp_path / 'prod', require_inbox=True)


def test_rollback_detects_changed_content_of_existing_file(tmp_path):
    """Content drift, not only new files, must block a rollback."""
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    migrate_bundle(state_root, inbox_root, dst)
    queue = dst / 'state' / 'gpt_return' / 'queue.json'
    data = json.loads(queue.read_text(encoding='utf-8'))
    data['items'][3]['status'] = 'sent'   # not_attempted -> sent: real drift
    _write_json(queue, data)
    with pytest.raises(StorageError, match='target_content_changed'):
        rollback(dst)
    assert dst.is_dir(), 'a used store must survive a refused rollback'


def test_interrupted_replace_restores_previous_target(tmp_path):
    """Death between rename-aside and publish must not lose the old store."""
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    migrate_bundle(state_root, inbox_root, dst)
    aside = tmp_path / 'prod.pre-migration-test'
    staged = tmp_path / '.prod.migration-partial'
    staged.mkdir()
    (staged / 'half.json').write_text('{}', encoding='utf-8')
    # Simulate: the journal was written, the rename happened, publish did not.
    os.replace(dst, aside)
    (tmp_path / REPLACE_JOURNAL_NAME).write_text(json.dumps(dict(
        kind='replace', target=str(dst), aside=str(aside), staged=str(staged))),
        encoding='utf-8')

    result = recover_interrupted_replace(dst)
    assert result['recovered'] is True
    assert result['reason'] == 'restored_previous_target'
    assert dst.is_dir(), 'the previous store must be back in place'
    assert (dst / 'state' / 'multi_agent' / 'agents.json').is_file()
    assert not staged.exists()
    assert not (tmp_path / REPLACE_JOURNAL_NAME).exists()
    assert aside.exists() is False, 'restored, so the aside copy is gone'


def test_replace_journal_is_cleared_after_successful_publish(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    dst = tmp_path / 'prod'
    dst.mkdir()
    (dst / 'old.txt').write_text('old', encoding='utf-8')
    migrate_bundle(state_root, inbox_root, dst, replace=True)
    assert not (tmp_path / REPLACE_JOURNAL_NAME).exists()
    assert recover_interrupted_replace(dst)['recovered'] is False


def test_recover_without_journal_is_a_noop(tmp_path):
    assert recover_interrupted_replace(tmp_path / 'nothing')['recovered'] is False


def test_detect_writers_reports_a_held_lock(tmp_path):
    state_root, inbox_root = _make_two_sources(tmp_path)
    # No lock held: sources are quiescent.
    assert detect_writers(state_root, inbox_root)['quiescent'] is True

    from cli_dispatcher.desktop_lock import InstanceLock
    lock = InstanceLock(state_root / 'state')
    try:
        result = detect_writers(state_root, inbox_root)
        assert result['quiescent'] is False
        assert any('lock_held' in f for f in result['findings'])
    finally:
        lock.close()
