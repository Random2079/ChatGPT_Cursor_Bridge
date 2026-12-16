"""Artificial mailboxes only. No CDP, processes or model calls."""
from dataclasses import replace
import json
import time

import pytest

from cli_dispatcher.auto_transfer import Message, OfflineAutoTransfer, OfflineMailbox, addressed_command

TEXT = '@Cursor\n  Точный текст\r\nБез перефразирования.\n'


@pytest.fixture
def pair(tmp_path):
    a, b = OfflineMailbox('offline:gpt'), OfflineMailbox('offline:cursor')
    engine = OfflineAutoTransfer(tmp_path / 'relay', a, b)
    yield engine, a, b
    engine.close()


def allow(e, text=TEXT):
    p = e.prepare(text)['preview']
    e.allow(p['operation_id'], True, gpt_pin='offline:gpt', cursor_pin='offline:cursor')


def command(a, text=TEXT, **kwargs):
    m = Message(a.pin, 'new-command', 2, 'assistant', text, True)
    a.messages.append(replace(m, **kwargs))


def send_command(e, a):
    command(a)
    e.tick()
    return e.tick()


def reply(e, b, **kwargs):
    m = Message(b.pin, 'report', 4, 'assistant', '@Cursor\nТекст отчёта не является новой командой.',
                True, e.data['dispatch'])
    b.messages.append(replace(m, **kwargs))


def test_exact_payload_and_one_pair_only(pair):
    e,a,b=pair
    allow(e)
    assert not b.deliveries
    send_command(e,a)
    assert b.deliveries[0][1] == TEXT.partition('\n')[2]
    reply(e,b)
    e.tick()
    assert not a.deliveries
    assert e.tick()['state']=='complete'
    assert a.deliveries[0][1]==b.messages[0].text
    assert e.grant is None
    a.messages.append(Message(a.pin,'next',5,'assistant','@Cursor\nAnother independent task',True))
    for _ in range(5):e.tick()
    assert len(b.deliveries)==len(a.deliveries)==1
    assert len(e.journal.inspect_operations())==2


@pytest.mark.parametrize('text',['Обсудим @Cursor','```\n@Cursor\nDo X\n```','> @Cursor\nDo X','Обычный ответ GPT'])
def test_ordinary_discussion_does_not_route(pair,text):
    e,a,b=pair;allow(e);command(a,text)
    e.tick();e.tick()
    assert not b.deliveries and e.data['state']=='watching'
    assert addressed_command(text) is None


@pytest.mark.parametrize('text',['@Sol\nDo X','@Cursor do X','@Cursor\n','@Cursor\nDo X\n@Sol\nDo Y'])
def test_unsupported_or_ambiguous_address_rejected(text):
    with pytest.raises(ValueError):addressed_command(text)


@pytest.mark.parametrize('header', ['@Cursor', '@cursor', '@CURSOR'])
def test_address_header_case_does_not_change_the_body(header):
    body = '  Exact Payload\nSecond line.  '
    assert addressed_command(header + '\r\n' + body) == body


def test_cursor_task_block_extracts_only_inner_content():
    text = ('Привет! Вот что надо сделать.\n\n<<<CURSOR_TASK>>>\n'
            'Открой src/app.py и добавь логирование.\nВторая строка.\n'
            '<<<END_CURSOR_TASK>>>\n\nУдачи!')
    assert addressed_command(text) == 'Открой src/app.py и добавь логирование.\nВторая строка.'


@pytest.mark.parametrize('text', [
    'Обычный разговор без блока.',
    'Просто упомянул END_CURSOR_TASK в тексте? Нет.',
    'В документации упомянут <<<CURSOR_TASK>>>.',
    'Описание <<<CURSOR_TASK>>> пример <<<END_CURSOR_TASK>>> в строке.',
])
def test_conversation_without_block_is_not_a_command(text):
    assert addressed_command(text) is None


@pytest.mark.parametrize('text', [
    '<<<CURSOR_TASK>>>\nНезакрытый блок',                                   # unclosed
    'конец без начала\n<<<END_CURSOR_TASK>>>',                             # no start
    '<<<CURSOR_TASK>>>\n\n   \n<<<END_CURSOR_TASK>>>',                      # empty
    '<<<CURSOR_TASK>>>a<<<CURSOR_TASK>>>b<<<END_CURSOR_TASK>>>',            # nested/duplicate start
    '<<<CURSOR_TASK>>>a<<<END_CURSOR_TASK>>>b<<<CURSOR_TASK>>>c<<<END_CURSOR_TASK>>>',  # two blocks
    '<<<END_CURSOR_TASK>>>a<<<CURSOR_TASK>>>',                              # out of order
])
def test_malformed_block_rejected(text):
    """RELEASE.2: the transport layer is the gate that must always refuse.

    addressed_command() parses the body and, since 9232a55, returns None instead of
    raising for an out-of-order marker pair. The delivery-level check
    _command_text_ok() must reject every case regardless, so a malformed block can
    never reach an executor. Both contracts are asserted here.
    """
    from experiments.chrome_handoff.native_store import _command_text_ok

    assert not _command_text_ok(text), 'malformed block must never be deliverable'
    try:
        result = addressed_command(text)
    except ValueError:
        return  # most cases refuse loudly
    assert result in (None, ''), f'malformed block must not yield a body: {result!r}'


def test_block_takes_precedence_over_at_cursor_prose():
    text = '@cursor в обсуждении\n<<<CURSOR_TASK>>>\nРеальное задание\n<<<END_CURSOR_TASK>>>'
    assert addressed_command(text) == 'Реальное задание'


def test_cursor_task_target_stripped_from_body():
    from cli_dispatcher.auto_transfer import parse_addressed_command
    text = '<<<CURSOR_TASK>>>\ntarget: alpha\nСделай файл\n<<<END_CURSOR_TASK>>>'
    parsed = parse_addressed_command(text)
    assert parsed.target == 'alpha'
    assert parsed.body == 'Сделай файл'
    assert addressed_command(text) == 'Сделай файл'


def test_bridge_command_parity_and_legacy_mentions():
    from cli_dispatcher.auto_transfer import parse_addressed_command
    from experiments.chrome_handoff.native_store import _command_text_ok

    valid = '@bridge\r\ntarget: codex\r\nmodel: model-id\r\nЗадание с упоминанием <<<CURSOR_TASK>>>.\r\n@endbridge'
    parsed = parse_addressed_command(valid)
    assert (parsed.target, parsed.model, parsed.body) == ('codex', 'model-id', 'Задание с упоминанием <<<CURSOR_TASK>>>.')
    assert _command_text_ok(valid)
    with pytest.raises(ValueError):
        addressed_command(valid)  # A body-only transport must not discard the recipient.
    for malformed in (valid.replace('@endbridge', ''), valid.replace('target: codex', 'codex'),
                      valid.replace('model: model-id', 'model: model-id\n@bridge')):
        with pytest.raises(ValueError):
            parse_addressed_command(malformed)
        assert not _command_text_ok(malformed)
    # RELEASE.2: prose AFTER @endbridge is an accepted contract (9232a55): the block
    # is closed and the tail never reaches the body. Assert that, not a rejection.
    trailing = parse_addressed_command(valid + '\nextra')
    assert trailing.body == 'Задание с упоминанием <<<CURSOR_TASK>>>.'
    assert 'extra' not in trailing.body
    legacy = '@cursor\nУпоминание <<<CURSOR_TASK>>> не отделено строкой.'
    assert parse_addressed_command(legacy).body.startswith('Упоминание') and _command_text_ok(legacy)


@pytest.mark.parametrize('role,complete',[('user',True),('assistant',False)])
def test_not_an_assistant_or_still_streaming(pair,role,complete):
    e,a,b=pair;allow(e);command(a,role=role,complete=complete)
    for _ in range(3):e.tick()
    assert not b.deliveries


def test_changed_completed_snapshot_must_settle_again(pair):
    e,a,b=pair;allow(e);command(a,'@Cursor\nIncomplete variant')
    e.tick();a.messages[0]=replace(a.messages[0],text=TEXT)
    e.tick();assert not b.deliveries
    e.tick();assert len(b.deliveries)==1


def test_old_turns_and_old_incomplete_turns_are_never_replayed(pair):
    e,a,b=pair;command(a,complete=False)
    allow(e)
    a.messages[0]=replace(a.messages[0],complete=True)
    for _ in range(3):e.tick()
    assert not b.deliveries


def test_exact_grant_wrong_pin_and_changed_text(pair):
    e,a,b=pair;p=e.prepare(TEXT)['preview']
    with pytest.raises(ValueError):e.allow(p['operation_id'],True,gpt_pin='other',cursor_pin=b.pin)
    with pytest.raises(ValueError):e.allow(p['operation_id'],False,gpt_pin=a.pin,cursor_pin=b.pin)
    e.allow(p['operation_id'],True,gpt_pin=a.pin,cursor_pin=b.pin)
    command(a,'@Cursor\nDifferent task');e.tick()
    assert e.tick()['state']=='blocked' and not b.deliveries


def test_pin_change_after_permission_blocks(pair):
    e,a,b=pair;allow(e);a.pin='other'
    assert e.tick()['state']=='blocked' and not b.deliveries


@pytest.mark.parametrize('stage',['before_command','after_command','streaming_report'])
def test_stop_revokes_and_never_returns_report(pair,stage):
    e,a,b=pair;allow(e)
    if stage!='before_command':send_command(e,a)
    if stage=='streaming_report':reply(e,b,complete=False)
    e.stop()
    for _ in range(3):e.tick()
    assert not a.deliveries and e.grant is None and e.data['state']=='stopped'


@pytest.mark.parametrize('field,value',[('complete',False),('reply_to','different-operation'),('role','user')])
def test_only_finished_correlated_cursor_report_can_return(pair,field,value):
    e,a,b=pair;allow(e);send_command(e,a);reply(e,b,**{field:value})
    for _ in range(3):e.tick()
    assert not a.deliveries


@pytest.mark.parametrize('leg',['cursor','gpt'])
def test_uncertain_no_retry_and_survives_reopen(pair,leg):
    e,a,b=pair;allow(e)
    if leg=='cursor':b.fail=True
    send_command(e,a)
    if leg=='gpt':
        a.fail=True;reply(e,b);e.tick();e.tick()
        # GPT return is draft-insert: lost confirm finishes complete/unconfirmed, no blocker.
        assert e.data['state']=='complete' and e.data.get('gpt_return_status')=='unconfirmed'
        assert e.data.get('return_text') and e.journal.find_blocking_operation() is None
        return
    assert e.data['state']=='uncertain'
    blocker=e.journal.find_blocking_operation()
    assert blocker is not None
    before=(len(a.deliveries),len(b.deliveries))
    for _ in range(4):e.tick()
    assert before==(len(a.deliveries),len(b.deliveries))
    directory=e.path.parent;e.close()
    restored=OfflineAutoTransfer(directory,a,b)
    try:
        assert restored.grant is None and restored.data['state']=='uncertain'
        assert restored.journal.find_blocking_operation().operation_id==blocker.operation_id
        with pytest.raises(ValueError):restored.prepare(TEXT)
    finally:restored.close()


@pytest.mark.parametrize('sent',[False,True])
def test_restart_never_resumes_permission(pair,sent):
    e,a,b=pair;allow(e)
    if sent:send_command(e,a)
    directory=e.path.parent;e.close();restored=OfflineAutoTransfer(directory,a,b)
    try:
        assert restored.data['state']=='paused_restart'
        assert restored.grant is None
        before=len(b.deliveries);restored.tick();assert len(b.deliveries)==before
        with pytest.raises(ValueError):restored.prepare('@Cursor\nNew task')
    finally:restored.close()


def test_pending_blocks_without_rewriting_original_attempt(pair):
    e,a,b=pair
    op=e.journal.begin_send(source=a,recipient=b,raw_source_response='old',send_payload='old')
    record=e.journal.inspect_operations(op)[0]
    with pytest.raises(ValueError):allow(e)
    assert e.journal.inspect_operations(op)[0]==record
    assert not a.deliveries and not b.deliveries


def test_pending_survives_restart_without_new_attempt(pair):
    e,a,b=pair
    op=e.journal.begin_send(source=a,recipient=b,raw_source_response='pending source',send_payload='pending payload')
    directory=e.path.parent;e.close();restored=OfflineAutoTransfer(directory,a,b)
    try:
        assert restored.journal.find_blocking_operation().operation_id==op
        with pytest.raises(ValueError):restored.prepare(TEXT)
        assert not b.deliveries and len(restored.journal.inspect_operations())==1
    finally:restored.close()


def test_stop_while_delivery_result_unknown_keeps_journal_blocked(pair,monkeypatch):
    e,a,b=pair;allow(e)
    original=b.deliver
    def stop_during_delivery(text,op):
        original(text,op)
        e.stop()
    monkeypatch.setattr(b,'deliver',stop_during_delivery)
    assert send_command(e,a)['state']=='uncertain'
    assert e.journal.find_blocking_operation() is not None
    assert not a.deliveries


def test_preview_response_cannot_mutate_permission(pair):
    e,a,b=pair;p=e.prepare(TEXT)['preview'];p['text']='@Cursor\nDifferent'
    e.allow(p['operation_id'],True,gpt_pin=a.pin,cursor_pin=b.pin)
    assert e.grant['text']==TEXT


def test_identical_payload_cannot_be_resent_with_new_message_id(pair):
    e,a,b=pair;allow(e);send_command(e,a);reply(e,b);e.tick();e.tick()
    with pytest.raises(ValueError):e.prepare(TEXT)


def test_expiry_and_concurrent_instance_fail_closed(pair):
    e,a,b=pair;allow(e);e.grant['deadline']=time.monotonic()-1
    assert e.tick()['state']=='blocked' and not b.deliveries
    with pytest.raises(RuntimeError):OfflineAutoTransfer(e.path.parent,a,b)


def test_reject_real_provider_and_live_pin(tmp_path):
    with pytest.raises(ValueError):OfflineMailbox('real-chat-id')
    with pytest.raises(ValueError):OfflineAutoTransfer(tmp_path,object(),OfflineMailbox('offline:cursor'))


def test_corrupt_state_is_not_silently_reset(tmp_path):
    (tmp_path/'state.json').write_text('{not json',encoding='utf-8')
    with pytest.raises(json.JSONDecodeError):OfflineAutoTransfer(tmp_path,OfflineMailbox('offline:gpt'),OfflineMailbox('offline:cursor'))
