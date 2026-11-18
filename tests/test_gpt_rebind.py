"""Offline rebind of the saved ChatGPT pin. No Chrome, no send, no Live E2E."""
import json
import threading
from types import SimpleNamespace

import pytest

from bridge.cdp.discover import ChatTarget
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_rebind import INSTRUCTION


OLD = 'old-pin-aaaa'
NEW = 'new-pin-bbbb'
OTHER = 'other-pin-cccc'


def _target(pin, target_id, title):
    return ChatTarget(9222, target_id, title, 'https://chatgpt.com/c/' + pin,
                      'ws://127.0.0.1/devtools/page/' + target_id, 'chatgpt')


class _Alive:
    def is_alive(self):
        return True


class _Auth:
    def __init__(self):
        self.revoked = False

    def revoke(self):
        self.revoked = True


class _Pair:
    def __init__(self, *, alive=False, draft='DRAFT-MUST-NOT-MOVE'):
        self.worker = _Alive() if alive else None
        self.auth = _Auth() if alive else None
        self.engine = SimpleNamespace(data={'operation_id': 'op-live'} if alive else {},
                                      grant={'active': True} if alive else None,
                                      preview={'payload': draft})
        self.cancel = threading.Event()
        self.closed = False
        self.stopped = False

    def stop(self, operation_id):
        self.stopped = operation_id

    def close(self):
        self.closed = True


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    state = tmp_path / 'state'
    state.mkdir()
    chats = {
        'version': 1,
        'chats': {OLD: {'pin': OLD, 'url': 'https://chatgpt.com/c/' + OLD, 'title': 'Main', 'owner_named': True}},
        'open_receipts': {},
        'selection': {'gpt_pin': OLD, 'gpt_target_id': 'target-old', 'cursor_pin': 'cursor-keep',
                      'cursor_target_id': 'cursor-target'},
    }
    path = state / 'auto_transfer_chats.json'
    path.write_text(json.dumps(chats), encoding='utf-8')
    world = SimpleNamespace(targets=[])
    monkeypatch.setattr('cli_dispatcher.gpt_rebind.list_chatgpt_chats', lambda port=9222: list(world.targets))
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.browser_ws_url', lambda port: 'ws://bridge-profile')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.owns_bridge_chrome_endpoint', lambda port, profile: True)
    journal = tmp_path / 'journal.sqlite3'
    monkeypatch.setattr('bridge.send_journal.get_journal_path', lambda: journal)
    service = DesktopService(state, [project], lambda *_: pytest.fail('provider'), '',
                             is_fixture=False, chrome_session_id='main')
    service.world = world
    service.chat_path = path
    service.project_path = str(project.resolve())
    return service


def _pin(service):
    return json.loads(service.chat_path.read_text(encoding='utf-8'))['selection']['gpt_pin']


def test_one_open_chat_waits_for_confirmation_then_keeps_project(bridge):
    bridge.world.targets = [_target(NEW, 'target-new', 'Side')]
    before = bridge.chat_path.read_bytes()
    project = bridge.catalog.selected
    found = bridge.propose_gpt_chat_rebind()
    assert found['proposal'] == 'confirm_one'
    assert found['chats'][0]['pin'] == NEW
    assert found['project'] == project
    assert bridge.chat_path.read_bytes() == before
    pair = _Pair()
    bridge.acp_pair = pair
    bridge.task_authorization = _Auth()
    result = bridge.confirm_gpt_chat_rebind(NEW, 'target-new')
    saved = json.loads(bridge.chat_path.read_text(encoding='utf-8'))
    assert saved['selection']['gpt_pin'] == NEW
    assert saved['selection']['gpt_target_id'] == 'target-new'
    assert saved['selection']['cursor_pin'] == 'cursor-keep'
    assert saved['chats'][OLD]['title'] == 'Main'
    assert 'DRAFT-MUST-NOT-MOVE' not in bridge.chat_path.read_text(encoding='utf-8')
    assert bridge.catalog.selected == project == bridge.project_path
    assert result['preview'] is None and result['permitted'] is False
    assert result['live_available'] is False and result['acp_live_armed'] is False
    assert result['gpt_status'] == 'rebound_disarmed'
    assert pair.closed is True and bridge.acp_pair is None
    assert bridge.task_authorization is None


def test_several_open_chats_are_listed_and_not_chosen_randomly(bridge):
    bridge.world.targets = [_target(OTHER, 'target-b', 'Other'), _target(NEW, 'target-a', 'Side')]
    found = bridge.propose_gpt_chat_rebind()
    assert found['proposal'] == 'choose'
    assert [row['pin'] for row in found['chats']] == [NEW, OTHER]
    assert _pin(bridge) == OLD
    bridge.confirm_gpt_chat_rebind(OTHER, 'target-b')
    assert _pin(bridge) == OTHER


def test_unavailable_old_pin_offers_the_other_open_chat(bridge):
    bridge.world.targets = [_target(NEW, 'target-new', 'Side')]
    found = bridge.propose_gpt_chat_rebind()
    assert OLD not in {row['pin'] for row in found['chats']}
    assert found['proposal'] == 'confirm_one'
    assert _pin(bridge) == OLD
    bridge.confirm_gpt_chat_rebind(NEW, 'target-new')
    assert _pin(bridge) == NEW


def test_cancel_leaves_the_saved_pin(bridge):
    bridge.world.targets = [_target(NEW, 'target-new', 'Side'), _target(OTHER, 'target-b', 'Other')]
    before = bridge.chat_path.read_bytes()
    found = bridge.propose_gpt_chat_rebind()
    assert found['proposal'] == 'choose'
    # The user closes the list. No confirm call is made.
    assert bridge.chat_path.read_bytes() == before
    assert _pin(bridge) == OLD


def test_no_suitable_chat_explains_how_to_open_one(bridge):
    bridge.world.targets = [_target(OLD, 'target-old', 'Main')]
    before = bridge.chat_path.read_bytes()
    found = bridge.propose_gpt_chat_rebind()
    assert found['proposal'] == 'none'
    assert found['chats'] == []
    assert 'профиль Bridge' in found['instruction']
    assert '9222' in found['instruction']
    assert 'Сменить GPT-чат' in found['instruction']
    assert found['instruction'] == INSTRUCTION
    assert bridge.chat_path.read_bytes() == before


def test_rebind_during_operation_does_not_change_pin(bridge):
    bridge.world.targets = [_target(NEW, 'target-new', 'Side')]
    (bridge.data_dir / 'auto_transfer_cdp').mkdir()
    (bridge.data_dir / 'auto_transfer_cdp' / 'state.json').write_text(
        json.dumps({'state': 'uncertain', 'operation_id': 'op-old'}), encoding='utf-8')
    with pytest.raises(ValueError, match='Незавершённая передача'):
        bridge.confirm_gpt_chat_rebind(NEW, 'target-new')
    assert _pin(bridge) == OLD
    (bridge.data_dir / 'auto_transfer_cdp' / 'state.json').unlink()
    pair = _Pair(alive=True)
    bridge.acp_pair = pair
    bridge.busy = True
    with pytest.raises(ValueError, match='Смена чата запрещена'):
        bridge.confirm_gpt_chat_rebind(NEW, 'target-new')
    assert _pin(bridge) == OLD
    assert pair.cancel.is_set() and pair.auth.revoked and pair.stopped == 'op-live'
    assert pair.closed is False
    assert bridge.acp_pair is pair


def test_send_stays_blocked_until_a_new_permission(bridge):
    bridge.world.targets = [_target(NEW, 'target-new', 'Side')]
    result = bridge.confirm_gpt_chat_rebind(NEW, 'target-new')
    assert result['live_available'] is False and result['permitted'] is False and result['preview'] is None
    with pytest.raises(ValueError, match='Сначала подключите GPT'):
        bridge.start_acp_pair_live('op-next', True, NEW, 'acp:bridge')
    assert bridge.busy is False and bridge.acp_pair is None


def test_binding_persists_after_restart(bridge):
    bridge.world.targets = [_target(NEW, 'target-new', 'Side')]
    project = bridge.catalog.selected
    bridge.confirm_gpt_chat_rebind(NEW, 'target-new')
    bridge.instance.close()
    restored = DesktopService(bridge.data_dir, [bridge.data_dir.parent / 'project'],
                              lambda *_: pytest.fail('provider'), '',
                              is_fixture=False, chrome_session_id='main')
    try:
        catalog = restored._get_auto_chat_catalog()
        assert catalog.data['selection']['gpt_pin'] == NEW
        assert catalog.data['selection']['gpt_target_id'] == 'target-new'
        assert catalog.data['selection']['cursor_pin'] == 'cursor-keep'
        assert restored.catalog.selected == project
    finally:
        restored.instance.close()
