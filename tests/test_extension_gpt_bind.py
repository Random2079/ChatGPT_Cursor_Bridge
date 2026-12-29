"""Offline tests for extension GPT pin rebind (CDP list + config write)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from cli_dispatcher.extension_gpt_bind import confirm, conversation_id, list_open_chatgpt, propose, write_pin
from experiments.chrome_handoff.native_host import rebind
from experiments.chrome_handoff.native_store import NativeStore


@pytest.mark.parametrize(('stem', 'valid'), [
    ('https://chatgpt.com/c/', True),
    ('https://chatgpt.com/g/g-p-project_42/c/', True),
    ('https://chatgpt.com.evil/c/', False),
    ('https://name@chatgpt.com/g/g-p-project_42/c/', False),
    ('https://chatgpt.com:444/c/', False),
    ('http://chatgpt.com/c/', False),
    ('https://chatgpt.com/g/g-not-a-project/c/', False),
    ('https://chatgpt.com/g/g-p-/c/', False),
    ('https://chatgpt.com/?next=/g/g-p-project_42/c/', False),
])
def test_chat_url_accepts_only_conversation_routes(stem, valid):
    pin = '0000c003-0000-4000-8000-00000000c003'
    assert conversation_id(stem + pin.upper() + '?from=sidebar#turn') == (pin if valid else '')
    assert conversation_id(stem + pin + '/extra') == ''
    assert conversation_id(stem + '-' * 36) == ''


def test_native_rebind_invalidates_lease_and_preserves_inbox(tmp_path):
    old = '0000c003-0000-4000-8000-00000000c003'
    new = '0000c001-0000-4000-8000-00000000c001'
    config = dict(pin=old, extension_id='a'*32, inbox=str(tmp_path/'inbox.sqlite3'))
    path = tmp_path/'config.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    store = NativeStore(config['inbox'], old)
    store.receive(dict(kind='hello', chat_id=old, document_id='old-doc'))
    with store.connect() as db:
        db.execute("INSERT INTO events(id,pin,response_id,state) VALUES(1,?, 'old-answer','pending')", (old,))
        db.execute("INSERT INTO events(id,pin,response_id,state) VALUES(2,?, 'old-captured','captured')", (old,))
    command = dict(kind='rebind', chat_id=new)
    updated = rebind(config, path, store, command)
    assert json.loads(path.read_text()) == updated
    assert updated['pin'] == new and updated['binding_id']
    with store.connect() as db:
        assert db.execute('SELECT * FROM source').fetchone() is None
        assert db.execute('SELECT state FROM events WHERE id=1').fetchone()['state'] == 'pending'
        assert db.execute('SELECT state FROM events_archive WHERE id=2').fetchone()['state'] == 'expired'
    new_store = NativeStore(config['inbox'], new)
    with pytest.raises(ValueError, match='pin_mismatch'):
        new_store.receive(dict(kind='hello', chat_id=old, document_id='old-doc'))
    assert new_store.receive(dict(kind='hello', chat_id=new, document_id='new-doc'))['ok']
    assert rebind(updated, path, new_store, command) == updated
    # RELEASE.2: rebind of the SAME pin keeps binding_id but drops the document
    # lease, so a permit issued before the rebind cannot still commit.
    with store.connect() as db:
        assert db.execute('SELECT * FROM source').fetchone() is None
    assert new_store.receive(dict(kind='hello', chat_id=new, document_id='new-doc'))['ok']
    with store.connect() as db:
        assert db.execute('SELECT doc FROM source').fetchone()['doc'] == 'new-doc'
    with pytest.raises(ValueError, match='binding_changed'):
        store.receive(dict(kind='hello', chat_id=old, document_id='stale-doc'),
                      current_binding=lambda: (new, updated['binding_id']))


def _chat(pin, title='Chat', target='T1'):
    return SimpleNamespace(
        url=f'https://chatgpt.com/c/{pin}',
        title=title,
        target_id=target,
    )


def test_list_and_propose_skip_non_conversation(tmp_path):
    pin = '0000c001-0000-4000-8000-00000000c001'
    old = '0000c003-0000-4000-8000-00000000c003'
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(
        extension_id='onmcilbboaceckohhpdkmhjlhndcdjea', pin=old, inbox=str(tmp_path / 'x.sqlite3'))), encoding='utf-8')

    def list_chats(_port=9222):
        return [
            _chat(pin, 'Dispatcher setup readiness', '42BB'),
            SimpleNamespace(url='https://chatgpt.com/', title='Home', target_id='H'),
        ]

    empty_sidebar = lambda _port=9222: dict(ok=True, chats=[])
    rows = list_open_chatgpt(list_chats=list_chats)
    assert len(rows) == 1 and rows[0]['pin'] == pin and rows[0]['title'].startswith('Dispatcher')
    found = propose(config_path=config, list_chats=list_chats, discover=empty_sidebar)
    assert found['current_pin'] == old
    assert found['chats'][0]['pin'] == pin
    assert 'Наблюдать' in found['instruction']
    # Saved pin that is not open remains visible as saved-unavailable.
    assert any(row['pin'] == old and row['availability'] == 'saved-unavailable' for row in found['chats'])


def test_confirm_writes_pin_and_refuses_missing(tmp_path):
    pin = '0000c001-0000-4000-8000-00000000c001'
    old = '0000c003-0000-4000-8000-00000000c003'
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(
        extension_id='onmcilbboaceckohhpdkmhjlhndcdjea', pin=old, inbox=str(tmp_path / 'x.sqlite3'))), encoding='utf-8')

    def list_chats(_port=9222):
        return [_chat(pin, 'New', 'TID')]

    empty_sidebar = lambda _port=9222: dict(ok=True, chats=[])
    out = confirm(config_path=config, pin=pin, target_id='TID', list_chats=list_chats, discover=empty_sidebar)
    assert out['pin'] == pin and out['previous_pin'] == old and out['observe_required'] is True
    saved = json.loads(config.read_text(encoding='utf-8'))
    assert saved['pin'] == pin
    assert saved['extension_id'] == 'onmcilbboaceckohhpdkmhjlhndcdjea'

    with pytest.raises(ValueError, match='не открыт|недоступен'):
        confirm(config_path=config, pin='00000000-0000-4000-8000-000000000001',
                list_chats=list_chats, discover=empty_sidebar)


def test_write_pin_keeps_inbox_and_extension_id(tmp_path):
    config = tmp_path / 'config.json'
    inbox = str(tmp_path / 'inbox.sqlite3')
    config.write_text(json.dumps(dict(extension_id='abc', pin='0000c003-0000-4000-8000-00000000c003', inbox=inbox)), encoding='utf-8')
    pin = '0000c001-0000-4000-8000-00000000c001'
    write_pin(config, pin)
    data = json.loads(config.read_text(encoding='utf-8'))
    assert data.pop('binding_id')
    assert data == dict(extension_id='abc', pin=pin, inbox=inbox)
