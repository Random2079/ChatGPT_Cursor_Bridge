"""Direct Worker tools, safety, journal, rollback — isolated temp folders only."""
from cli_dispatcher.bridge_worker import (
    ChangeJournal,
    command_digest,
    execute,
    parse_worker_body,
    rollback_change,
    run_parsed,
)


def test_direct_create_read_edit_and_exact_bytes(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    journal = ChangeJournal(tmp_path / 'journal.jsonl')
    create = parse_worker_body(
        'WORKER_DIRECT\n' + '{"tool":"write_file","args":{"path":"hello.txt","content":"HELLO"}}')
    out = run_parsed(root, create, journal)
    assert out['status'] == 'sent'
    assert (root / 'hello.txt').read_bytes() == b'HELLO'
    read = parse_worker_body('WORKER_DIRECT\n{"tool":"read_file","args":{"path":"hello.txt"}}')
    got = run_parsed(root, read, journal)
    assert got['rows'][0]['result']['content'] == 'HELLO'
    edit = parse_worker_body(
        'WORKER_DIRECT\n'
        '{"tool":"edit_file","args":{"path":"hello.txt","old":"HELLO","new":"BRIDGE_WORKER_OK"}}')
    assert run_parsed(root, edit, journal)['status'] == 'sent'
    assert (root / 'hello.txt').read_bytes() == b'BRIDGE_WORKER_OK'


def test_five_safety_checks(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'hello.txt').write_text('BRIDGE_WORKER_OK', encoding='utf-8')
    cases = [
        ('write_file', {'path': '../escape.txt', 'content': 'X'}),
        ('write_file', {'path': 'C:/escape.txt', 'content': 'X'}),
        ('write_file', {'path': 'hello.txt', 'content': 'X'}),
        ('edit_file', {'path': 'hello.txt', 'old': 'MISSING', 'new': 'X'}),
        ('write_file', {'path': 'hello.txt:stream', 'content': 'X'}),
    ]
    for name, args in cases:
        assert execute(root, name, args)['ok'] is False
    assert (root / 'hello.txt').read_bytes() == b'BRIDGE_WORKER_OK'


def test_duplicate_command_is_refused(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    journal = ChangeJournal(tmp_path / 'journal.jsonl')
    body = 'WORKER_DIRECT\n{"tool":"write_file","args":{"path":"a.txt","content":"ONE"}}'
    first = run_parsed(root, parse_worker_body(body), journal)
    second = run_parsed(root, parse_worker_body(body), journal)
    assert first['status'] == 'sent'
    assert second['status'] == 'error'
    assert second['rows'][0]['status'] == 'duplicate'
    assert (root / 'a.txt').read_text(encoding='utf-8') == 'ONE'


def test_rollback_restores_edit(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'note.txt').write_text('OLD', encoding='utf-8')
    journal = ChangeJournal(tmp_path / 'journal.jsonl')
    edited = run_parsed(root, parse_worker_body(
        'WORKER_DIRECT\n{"tool":"edit_file","args":{"path":"note.txt","old":"OLD","new":"NEW"}}'), journal)
    change_id = edited['rows'][0]['change_id']
    assert (root / 'note.txt').read_text(encoding='utf-8') == 'NEW'
    rolled = run_parsed(root, parse_worker_body(
        'WORKER_ROLLBACK\n{"change_id":%s}' % json_quote(change_id)), journal)
    assert rolled['status'] == 'sent'
    assert (root / 'note.txt').read_text(encoding='utf-8') == 'OLD'


def json_quote(value: str) -> str:
    import json
    return json.dumps(value)


def test_rollback_deletes_created_file(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    journal = ChangeJournal(tmp_path / 'journal.jsonl')
    created = run_parsed(root, parse_worker_body(
        'WORKER_DIRECT\n{"tool":"write_file","args":{"path":"new.txt","content":"X"}}'), journal)
    change_id = created['rows'][0]['change_id']
    assert (root / 'new.txt').is_file()
    rolled = rollback_change(root, journal, change_id)
    assert rolled['ok'] is True
    assert not (root / 'new.txt').exists()


def test_stop_aborts_before_write(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    journal = ChangeJournal(tmp_path / 'journal.jsonl')
    out = run_parsed(
        root,
        parse_worker_body('WORKER_DIRECT\n{"tool":"write_file","args":{"path":"x.txt","content":"Z"}}'),
        journal,
        should_stop=lambda: True,
    )
    assert out['status'] == 'stopped'
    assert not (root / 'x.txt').exists()


def test_batch_ops_and_command_digest_stable():
    parsed = parse_worker_body(
        'WORKER_DIRECT\n[{"tool":"read_file","args":{"path":"a.txt"}},'
        '{"tool":"read_file","args":{"path":"b.txt"}}]')
    assert parsed['mode'] == 'direct' and len(parsed['ops']) == 2
    assert command_digest('direct', parsed['ops'][0]) == command_digest('direct', parsed['ops'][0])
