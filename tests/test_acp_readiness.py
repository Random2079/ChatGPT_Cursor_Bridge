import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import pytest

from cli_dispatcher.acp_readiness import source_state
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.observation_order import arm_observation


def fixture_state(tmp_path):
    directory=tmp_path/'auto_transfer_cdp';directory.mkdir()
    rows=[dict(id='anchor',role='assistant',text='old',complete=True)]
    saved=arm_observation(rows, dict(state='stopped',closure_outcome='abandoned',seen=[],used_payloads=[]), 'main')
    (directory/'state.json').write_text(json.dumps(saved),encoding='utf-8')
    snap=dict(ok=True,pin='main',draft='',streaming=False,rows=[
        dict(id='anchor',role='assistant',text='old',complete=True),
        dict(id='new',role='assistant',text='@Cursor\nNew limited task',complete=True)])
    return directory,saved,snap


def test_source_detects_only_after_arm_without_mutation(tmp_path):
    directory,_,snap=fixture_state(tmp_path);before=(directory/'state.json').read_bytes()
    for _ in range(2):
        result=source_state(directory,tmp_path/'missing.sqlite3','main','target',legacy_check=lambda _:True,probe=lambda *_:snap)
        assert result['source_ready'] and result['confirmed_gpt_pin']=='main'
        assert result['detected_message_id']=='new'
        assert not result['live_available'] and not result['permitted'] and result['preview'] is None
    assert before==(directory/'state.json').read_bytes()
    assert not (tmp_path/'missing.sqlite3').exists()


@pytest.mark.parametrize('change',[{'pin':'wrong'},{'streaming':True},{'draft':'text'},{'ok':False}])
def test_source_fails_closed(tmp_path,change):
    directory,_,snap=fixture_state(tmp_path);snap.update(change)
    result=source_state(directory,tmp_path/'missing','main','t',legacy_check=lambda _:True,probe=lambda *_:snap)
    assert result['error'] and not result.get('source_ready') and not result['live_available']
    if 'pin' in change or 'ok' in change:assert result['confirmed_gpt_pin'] is None


@pytest.mark.parametrize('state',['uncertain','paused_restart','blocked','finalizing_unsent','sending_cursor'])
def test_durable_blocker_never_probes_or_changes_state(tmp_path,state):
    directory,saved,_=fixture_state(tmp_path);saved['state']=state
    path=directory/'state.json';path.write_text(json.dumps(saved));before=path.read_bytes()
    def forbidden(*_):pytest.fail('must not probe blocked source')
    result=source_state(directory,tmp_path/'missing','main','t',legacy_check=lambda _:True,probe=forbidden)
    assert result['error'] and path.read_bytes()==before


def test_pending_journal_blocks_even_gpt_probe(tmp_path):
    directory,_,_=fixture_state(tmp_path);path=tmp_path/'journal'
    with sqlite3.connect(path) as db:
        db.execute('create table send_operations(phase text,result text)')
        db.execute("insert into send_operations values ('pending','none')")
    result=source_state(directory,path,'main','t',legacy_check=lambda _:True,probe=lambda *_:pytest.fail('probe'))
    assert 'pending/uncertain' in result['error']


@pytest.mark.parametrize('actual,confirmed', [('main', 'main'), ('other', None)])
def test_unreadable_content_proves_only_matching_pin(tmp_path, actual, confirmed):
    from cli_dispatcher.auto_transfer_cdp import UnreadableTurn
    directory, _, _ = fixture_state(tmp_path)
    def unreadable(*_):
        raise UnreadableTurn(actual, 'message_content_missing', 'turn-1')
    result = source_state(directory, tmp_path/'missing', 'main', 'target',
                          legacy_check=lambda _:True, probe=unreadable)
    assert result['confirmed_gpt_pin'] == confirmed
    assert not result['source_ready'] and not result['live_available']
    assert result['connection_error_domain'] == ('content' if confirmed else 'gpt')


def test_seen_and_known_tip_never_replay_scroll_history(tmp_path):
    directory,saved,snap=fixture_state(tmp_path);path=directory/'state.json'
    saved['seen']=list(dict.fromkeys(list(saved.get('seen') or [])+['new']));path.write_text(json.dumps(saved))
    check=lambda:source_state(directory,tmp_path/'missing','main','t',legacy_check=lambda _:True,probe=lambda *_:snap)
    assert check().get('detected_message_id') is None
    snap['rows']=snap['rows'][1:]
    idle=check();assert idle.get('source_ready') and idle.get('ordering_status')=='idle'
    assert idle.get('detected_message_id') is None and not idle.get('live_available')
    snap['rows']=[dict(id='historic-unknown',role='assistant',text='@Cursor\nX',complete=True),
                  dict(id='anchor',role='assistant',text='old',complete=True)]
    still=check();assert still.get('source_ready') and still.get('ordering_status')=='idle'
    assert still.get('detected_message_id') is None
    saved['observation_arms']=[];path.write_text(json.dumps(saved))
    missing=check();assert missing.get('baseline_required') and not missing.get('source_ready')


def test_service_acp_poll_never_calls_old_cdp_observer(tmp_path,monkeypatch):
    directory,_,snap=fixture_state(tmp_path)
    (directory/'cursor_transport.json').write_text('{"mode":"acp"}')
    service=DesktopService(tmp_path,[],lambda *_:pytest.fail('provider'),'',is_fixture=False,chrome_session_id='main')
    def forbidden(*_,**__):pytest.fail('Cursor CDP / old observer called')
    service.auto_transfer_live=SimpleNamespace(observe=forbidden)
    service.auto_transfer_binding=dict(selected_gpt_key='gpt:main:t',opened_gpt_target_id='t',
        confirmed_gpt_pin=None,connection_error='cursor_main_chat_missing',connection_error_domain='cursor')
    service.auto_chat_catalog=SimpleNamespace(ensure_profile=lambda:None)
    monkeypatch.setattr('cli_dispatcher.acp_readiness.probe_gpt',lambda *_:snap)
    monkeypatch.setattr('bridge.send_journal.get_journal_path',lambda:tmp_path/'missing')
    try:
        state=service.get_auto_transfer_live_state()
        assert state['confirmed_gpt_pin']=='main' and not state['error']
        assert state['cursor_cdp_status']=='not_required' and state['source_ready']
        assert state['acp_handoff_available']
    finally:
        service.auto_transfer_live=None;service.close()


def test_acp_connect_ignores_cursor_key_and_does_not_construct_pair(tmp_path,monkeypatch):
    directory,_,snap=fixture_state(tmp_path)
    (directory/'cursor_transport.json').write_text('{"mode":"acp"}')
    service=DesktopService(tmp_path,[],lambda *_:pytest.fail('provider'),'',is_fixture=False,chrome_session_id='main')
    calls=[]
    service.auto_chat_catalog=SimpleNamespace(ensure_profile=lambda:None,
        open_gpt=lambda key,**kw:calls.append(key) or ('chatgpt:t','main'),
        view=lambda:dict(gpt=[],cursor=[],errors=[]),
        choose_cursor=lambda *_:pytest.fail('must not choose Cursor'))
    monkeypatch.setattr('bridge.send_journal.get_journal_path',lambda:tmp_path/'missing')
    monkeypatch.setattr('cli_dispatcher.acp_readiness.probe_gpt',lambda *_:snap)
    monkeypatch.setattr(service,'_get_auto_transfer_live',lambda:pytest.fail('pair must not be constructed'))
    monkeypatch.setattr(service,'_connect_acp_pair',lambda *_:service._get_acp_source_state())
    try:
        result=service.auto_connect_auto_transfer_chats('gpt:main:t','cursor-chat:stale:wrong')
        assert result['source_ready'] and result['confirmed_cursor_pin'] is None
        assert calls==['gpt:main:t'] and not result['error']
        with pytest.raises(ValueError,match='ACP'):
            service.initialize_auto_transfer_baseline('main','wrong',True)
    finally:service.close()


def test_acp_catalog_refresh_never_discovers_cursor(tmp_path,monkeypatch):
    from cli_dispatcher.auto_transfer_chats import AutoChatCatalog
    catalog=AutoChatCatalog(tmp_path/'chats.json')
    monkeypatch.setattr(catalog,'ensure_profile',lambda:None)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.list_chatgpt_chats',lambda _:[])
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.discover_chatgpt_sidebar',lambda _:dict(ok=True,chats=[]))
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.list_cursor_workbenches',lambda _:pytest.fail('Cursor CDP called'))
    assert catalog.refresh(include_cursor=False)['cursor']==[]
