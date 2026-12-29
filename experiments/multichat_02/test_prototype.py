"""Synthetic checks of the isolated two-channel prototype."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from experiments.multichat_02.channel_registry import ChannelRegistry, RegistryError

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
URL_A = f'https://chatgpt.com/c/{PIN_A}'
URL_B = f'https://chatgpt.com/g/g-p-TEAM1/c/{PIN_B}'
URL_A2 = f'https://chatgpt.com/g/g-p-TEAM1/c/{PIN_A}'


def _ready(tmp_path: Path) -> ChannelRegistry:
    return ChannelRegistry(tmp_path / 'registry.json')


def _connect_pair(reg: ChannelRegistry):
    a = reg.connect(URL_A, tab_id=11, document_id='docA')
    b = reg.connect(URL_B, tab_id=22, document_id='docB')
    return a, b


def test_two_chats_stay_connected_together(tmp_path):
    reg = _ready(tmp_path)
    a, b = _connect_pair(reg)
    assert a['channel_id'] != b['channel_id']
    assert set(reg.pin_index) == {PIN_A, PIN_B}
    assert reg.channels[a['channel_id']]['document']['tab_id'] == 11
    assert reg.channels[b['channel_id']]['document']['tab_id'] == 22


def test_connecting_second_chat_does_not_drop_first(tmp_path):
    reg = _ready(tmp_path)
    a = reg.connect(URL_A, tab_id=1, document_id='docA')
    lease_a = a['document']['lease']
    reg.connect(URL_B, tab_id=2, document_id='docB')
    live = reg.channels[a['channel_id']]
    assert live['document']['lease'] == lease_a
    assert live['state'] == 'connected'


def test_two_documents_of_one_conversation_do_not_open_second_channel(tmp_path):
    reg = _ready(tmp_path)
    first = reg.connect(URL_A, tab_id=1, document_id='docA1')
    with pytest.raises(RegistryError, match='document_owner_busy'):
        reg.connect(URL_A, tab_id=2, document_id='docA2')
    assert list(reg.pin_index) == [PIN_A]
    assert first['channel_id'] == reg.pin_index[PIN_A]
    assert reg.channels[first['channel_id']]['document']['document_id'] == 'docA1'


def test_duplicated_tab_is_a_second_document_of_the_same_pin(tmp_path):
    reg = _ready(tmp_path)
    first = reg.connect(URL_A, tab_id=5, document_id='orig')
    with pytest.raises(RegistryError, match='document_owner_busy'):
        reg.connect(URL_A, tab_id=6, document_id='clone')
    assert reg.channels[first['channel_id']]['document']['tab_id'] == 5


def test_reload_issues_new_lease_and_keeps_channel(tmp_path):
    reg = _ready(tmp_path)
    first = reg.connect(URL_A, tab_id=1, document_id='oldDoc')
    old_lease = first['document']['lease']
    channel_id = first['channel_id']
    reloaded = reg.reload_document(old_document_id='oldDoc', new_document_id='newDoc',
                                   tab_id=1, url=URL_A)
    assert reloaded['channel_id'] == channel_id
    assert reloaded['document']['lease'] != old_lease
    assert reloaded['epoch'] == first['epoch'] + 1
    with pytest.raises(RegistryError, match='document_unverified|lease_stale'):
        reg.poll(channel_id=channel_id, document_id='oldDoc', lease=old_lease)


def test_spa_a_to_b_detaches_document_and_does_not_redirect(tmp_path):
    reg = _ready(tmp_path)
    a, b = _connect_pair(reg)
    reg.set_permissions(a['channel_id'], auto_send=True, auto_return=True)
    task = reg.accept_task(channel_id=a['channel_id'], document_id='docA',
                           lease=a['document']['lease'], response_id='respA',
                           text='same-body', alias='Agent1')
    reg.complete_task(task['task_id'], 'answer-A')
    moved = reg.spa_navigate(document_id='docA', tab_id=11, new_url=URL_B)
    assert moved['new_pin'] == PIN_B
    assert reg.channels[a['channel_id']]['document'] is None
    assert reg.channels[a['channel_id']]['state'] == 'waiting_document'
    with pytest.raises(RegistryError, match='document_unverified'):
        reg.poll(channel_id=a['channel_id'], document_id='docA', lease=a['document']['lease'])
    # Channel B still owns its own document and cannot collect A's result.
    with pytest.raises(RegistryError, match='foreign_result'):
        reg.peek_foreign(channel_id=b['channel_id'], task_id=task['task_id'])
    offered = reg.poll(channel_id=b['channel_id'], document_id='docB',
                       lease=b['document']['lease'])
    assert offered is None


def test_close_and_reopen_waits_then_reattaches_same_channel(tmp_path):
    reg = _ready(tmp_path)
    first = reg.connect(URL_A, tab_id=1, document_id='docA')
    channel_id = first['channel_id']
    reg.set_permissions(channel_id, auto_send=True, auto_return=True)
    task = reg.accept_task(channel_id=channel_id, document_id='docA',
                           lease=first['document']['lease'], response_id='r1',
                           text='job', alias='Agent1')
    reg.complete_task(task['task_id'], 'done')
    reg.disconnect_document('docA')
    assert reg.channels[channel_id]['state'] == 'waiting_document'
    assert reg.results[task['task_id']]['origin']['channel_id'] == channel_id
    reopened = reg.connect(URL_A, tab_id=9, document_id='docA2')
    assert reopened['channel_id'] == channel_id
    offered = reg.poll(channel_id=channel_id, document_id='docA2',
                       lease=reopened['document']['lease'])
    assert offered['item']['task_id'] == task['task_id']


def test_stale_lease_and_old_epoch_are_rejected(tmp_path):
    reg = _ready(tmp_path)
    first = reg.connect(URL_A, tab_id=1, document_id='docA')
    channel_id = first['channel_id']
    stale_lease = first['document']['lease']
    reg.reload_document(old_document_id='docA', new_document_id='docB', tab_id=1, url=URL_A)
    live = reg.channels[channel_id]
    with pytest.raises(RegistryError, match='lease_stale|document_unverified'):
        reg.accept_task(channel_id=channel_id, document_id='docB', lease=stale_lease,
                        response_id='r', text='x', alias='Agent1')
    # Force an old epoch onto the live document record.
    live['document']['epoch'] = live['epoch'] - 1
    reg.documents['docB']['epoch'] = live['epoch'] - 1
    with pytest.raises(RegistryError, match='epoch_stale'):
        reg.poll(channel_id=channel_id, document_id='docB', lease=live['document']['lease'])


def test_restart_keeps_origin_and_drops_live_lease(tmp_path):
    path = tmp_path / 'registry.json'
    reg = ChannelRegistry(path)
    a, b = _connect_pair(reg)
    reg.set_permissions(a['channel_id'], auto_send=True, auto_return=True)
    task = reg.accept_task(channel_id=a['channel_id'], document_id='docA',
                           lease=a['document']['lease'], response_id='rA',
                           text='persist', alias='Agent1')
    reg.complete_task(task['task_id'], 'kept')
    restored = ChannelRegistry(path)
    restored.restore()
    assert set(restored.pin_index) == {PIN_A, PIN_B}
    assert restored.results[task['task_id']]['origin']['channel_id'] == a['channel_id']
    assert restored.channels[a['channel_id']]['document'] is None
    assert restored.channels[a['channel_id']]['delivery_state'] == 'waiting'
    rebound = restored.connect(URL_A, tab_id=3, document_id='docA3')
    restored.set_permissions(a['channel_id'], auto_return=True)
    offered = restored.poll(channel_id=a['channel_id'], document_id='docA3',
                            lease=rebound['document']['lease'])
    assert offered['item']['text'] == 'kept'
    # B is still registered after restart.
    assert restored.channels[b['channel_id']]['pin'] == PIN_B


def test_same_text_different_tasks_keep_distinct_origins(tmp_path):
    reg = _ready(tmp_path)
    a, b = _connect_pair(reg)
    for channel, doc in ((a, 'docA'), (b, 'docB')):
        reg.set_permissions(channel['channel_id'], auto_send=True, auto_return=True)
    ta = reg.accept_task(channel_id=a['channel_id'], document_id='docA',
                         lease=a['document']['lease'], response_id='same',
                         text='identical body', alias='Agent1')
    tb = reg.accept_task(channel_id=b['channel_id'], document_id='docB',
                         lease=b['document']['lease'], response_id='same',
                         text='identical body', alias='Agent1')
    assert ta['digest'] == tb['digest']
    assert ta['task_id'] != tb['task_id']
    ra = reg.complete_task(ta['task_id'], 'identical answer')
    rb = reg.complete_task(tb['task_id'], 'identical answer')
    assert ra['origin']['channel_id'] == a['channel_id']
    assert rb['origin']['channel_id'] == b['channel_id']
    assert ra['digest'] == rb['digest']


def test_channel_b_cannot_obtain_result_a_before_send(tmp_path):
    reg = _ready(tmp_path)
    a, b = _connect_pair(reg)
    reg.set_permissions(a['channel_id'], auto_send=True, auto_return=True)
    reg.set_permissions(b['channel_id'], auto_send=True, auto_return=True)
    task = reg.accept_task(channel_id=a['channel_id'], document_id='docA',
                           lease=a['document']['lease'], response_id='rA',
                           text='secret-A', alias='Agent1')
    reg.complete_task(task['task_id'], 'result-A')
    with pytest.raises(RegistryError, match='foreign_result'):
        reg.peek_foreign(channel_id=b['channel_id'], task_id=task['task_id'])
    offer_b = reg.poll(channel_id=b['channel_id'], document_id='docB',
                       lease=b['document']['lease'])
    assert offer_b is None
    offer_a = reg.poll(channel_id=a['channel_id'], document_id='docA',
                       lease=a['document']['lease'])
    assert offer_a['item']['text'] == 'result-A'
    assert offer_a['offer']['channel_id'] == a['channel_id']
    # Independent offers: polling B must not erase A's grant.
    assert reg.offers[a['channel_id']]['grant'] == offer_a['offer']['grant']


def test_two_chats_share_one_agent_sequentially(tmp_path):
    reg = _ready(tmp_path)
    a, b = _connect_pair(reg)
    for channel, doc, lease_src in ((a, 'docA', a), (b, 'docB', b)):
        reg.set_permissions(channel['channel_id'], auto_send=True, auto_return=True)
    ta = reg.accept_task(channel_id=a['channel_id'], document_id='docA',
                         lease=a['document']['lease'], response_id='ra',
                         text='from A', alias='Shared')
    tb = reg.accept_task(channel_id=b['channel_id'], document_id='docB',
                         lease=b['document']['lease'], response_id='rb',
                         text='from B', alias='Shared')
    assert reg.tasks[ta['task_id']]['state'] == 'running'
    assert reg.tasks[tb['task_id']]['state'] == 'queued'
    assert reg.agent_busy['Shared'] == ta['task_id']
    reg.complete_task(ta['task_id'], 'done-A')
    assert reg.tasks[tb['task_id']]['state'] == 'running'
    done_b = reg.complete_task(tb['task_id'], 'done-B')
    assert done_b['origin']['channel_id'] == b['channel_id']
    assert reg.results[ta['task_id']]['origin']['channel_id'] == a['channel_id']


def test_permissions_and_stop_are_independent_per_channel(tmp_path):
    reg = _ready(tmp_path)
    a, b = _connect_pair(reg)
    reg.set_permissions(a['channel_id'], auto_send=True, auto_return=False)
    reg.set_permissions(b['channel_id'], auto_send=False, auto_return=True)
    task_a = reg.accept_task(channel_id=a['channel_id'], document_id='docA',
                             lease=a['document']['lease'], response_id='ra',
                             text='A', alias='AgentA')
    with pytest.raises(RegistryError, match='auto_send_off'):
        reg.accept_task(channel_id=b['channel_id'], document_id='docB',
                        lease=b['document']['lease'], response_id='rb',
                        text='B', alias='AgentB')
    reg.complete_task(task_a['task_id'], 'ans-A')
    assert reg.poll(channel_id=a['channel_id'], document_id='docA',
                    lease=a['document']['lease']) is None
    reg.stop_channel(a['channel_id'])
    reg.set_permissions(b['channel_id'], auto_send=True, auto_return=True)
    task_b = reg.accept_task(channel_id=b['channel_id'], document_id='docB',
                             lease=b['document']['lease'], response_id='rb',
                             text='B', alias='AgentB')
    assert task_b['origin']['channel_id'] == b['channel_id']
    reg.stop_all()
    with pytest.raises(RegistryError, match='stopped'):
        reg.accept_task(channel_id=b['channel_id'], document_id='docB',
                        lease=b['document']['lease'], response_id='rb2',
                        text='B2', alias='AgentB')


def test_busy_document_waits_without_redirect(tmp_path):
    reg = _ready(tmp_path)
    a, b = _connect_pair(reg)
    reg.set_permissions(a['channel_id'], auto_send=True, auto_return=True)
    task = reg.accept_task(channel_id=a['channel_id'], document_id='docA',
                           lease=a['document']['lease'], response_id='ra',
                           text='A', alias='AgentA')
    reg.complete_task(task['task_id'], 'ans')
    reg.mark_busy_document(a['channel_id'])
    assert reg.channels[a['channel_id']]['delivery_state'] == 'waiting_busy'
    with pytest.raises(RegistryError, match='foreign_result'):
        reg.peek_foreign(channel_id=b['channel_id'], task_id=task['task_id'])


def test_project_container_is_metadata_not_channel_id(tmp_path):
    reg = _ready(tmp_path)
    personal = reg.connect(URL_A, tab_id=1, document_id='p')
    # Same conversation UUID under a project path is still the same pin.
    # Owner is busy, so a second document is refused; the channel stays one.
    with pytest.raises(RegistryError, match='document_owner_busy'):
        reg.connect(URL_A2, tab_id=2, document_id='q')
    assert personal['project_container'] is None
    other = reg.connect(URL_B, tab_id=3, document_id='r')
    assert other['project_container'] == 'g-p-TEAM1'
    assert other['channel_id'] != personal['channel_id']
