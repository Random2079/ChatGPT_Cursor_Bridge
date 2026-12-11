from types import SimpleNamespace
import json
import pytest
from cli_dispatcher.transfer_window import TransferWindowHost
from test_transfer_window import Window


def test_position_persistence_ignores_old_topmost_and_keeps_picker(tmp_path):
    shown=[];prefs=tmp_path/'mini_window_prefs.json'
    prefs.write_text('{"topmost":true,"side":"right"}')
    host=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs,show_main=lambda:shown.append(1))
    assert not host.topmost and host.collapsed and host.position is None
    with pytest.raises(ValueError):host.set_topmost(True)
    host.remember_position(-100,45)
    saved=json.loads(prefs.read_text())
    assert saved['layout_version']==3 and saved['position']==[-100,45] and saved['side']=='right'
    assert saved['mode']=='hidden' and saved['docked'] is True and saved['size']==[338,680]
    restored=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
    assert restored.position==(-100,45) and not restored.topmost and restored.size==(338,680)
    host.resize_panel(400,520)
    assert json.loads(prefs.read_text())['size']==[400,520]
    again=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
    assert again.size==(400,520)
    host.resize_panel(720,520)
    assert host.size==(400,520)
    host.open_chat_picker();assert shown==[1] and host.worker is None


def test_expanded_size_is_independent_and_restored_after_restart(tmp_path):
    prefs=tmp_path/'mini.json'
    host=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
    host.resize_panel(365,610)
    assert host.set_panel_expanded(True)['size']==[760,680]
    assert host.resize_panel(740,755)['size']==[740,755]
    assert host.set_panel_expanded(False)['size']==[365,610]
    restarted=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
    assert restarted.size==(365,610)
    assert restarted.set_panel_expanded(True)['size']==[740,755]


def test_selected_chat_name_pin_target_loss_and_refresh_without_another_observer():
    state=dict(state='observing',cursor_transport='acp',selected_gpt_pin='main',confirmed_gpt_pin='main')
    service=SimpleNamespace(get_auto_transfer_live_state=lambda:dict(state),acp_pair=None,auto_transfer_live=None,
        auto_chat_catalog=SimpleNamespace(data={'chats':{'main':{'title':'Main'},'other':{'title':'Other'}}}))
    host=TransferWindowHost(service,Window)
    host.poll_once();assert host.snapshot()['mini_chat_title']=='Main' and host.snapshot()['mini_chat_available']
    state.update(confirmed_gpt_pin=None,error='target missing');host.poll_once()
    assert host.snapshot()['mini_chat_title']=='Main' and not host.snapshot()['mini_chat_available']
    state.update(selected_gpt_pin='other',confirmed_gpt_pin='main',error='');host.poll_once()
    assert host.snapshot()['mini_chat_title']=='Other' and not host.snapshot()['mini_chat_available']
    state['confirmed_gpt_pin']='other';host.poll_once();assert host.snapshot()['mini_chat_available']
    assert host.worker is None and host.window is None


@pytest.mark.parametrize('side',['top','left','right'])
@pytest.mark.parametrize('mode',['hidden','tab','panel'])
def test_edge_position_and_collapsed_mode_survive_restart_without_extra_worker(tmp_path,side,mode):
 prefs=tmp_path/'mini.json'
 host=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
 host.side=side;host.position=(-1000,120);host.mode=mode;host.collapsed=mode!='panel';host.docked=True;host._save_preferences()
 other=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
 assert (other.side,other.position,other.mode,other.collapsed,other.docked)==(side,(-1000,120),'hidden' if mode=='tab' else mode,mode!='panel',True)
 assert other.worker is None and other.window is None


def test_handle_is_hidden_on_pointer_leave_without_rewriting_placement(tmp_path,monkeypatch):
 host=TransferWindowHost(SimpleNamespace(),Window,preferences=tmp_path/'mini.json')
 host.window=Window();host.mode='tab';host.collapsed=True
 calls=[];monkeypatch.setattr(host,'show_tab',lambda **kw:calls.append(kw))
 host.release_tab()
 assert calls==[] and host.window.calls==['hide']
 assert host.mode=='tab'  # Hover changes visibility only, not persisted placement.
 host.mode='hidden';host.release_tab();assert host.window.calls==['hide','hide']


@pytest.mark.parametrize('rect,side,position',[
 ((4,200,330,420),'left',(0,200)),((1586,200,330,420),'right',(1590,200)),
 ((600,4,330,420),'top',(600,0)),((600,400,330,420),'top',(600,0)),
 ((300,400,330,420),'left',(0,400)),((1300,300,330,420),'right',(1590,300)),
])
def test_production_drag_always_docks_and_saves_snapped_coordinates(tmp_path,monkeypatch,rect,side,position):
 calls=[];samples=iter([(rect,(0,0,1920,1040),1),((*position,330,420),(0,0,1920,1040),1)])
 monkeypatch.setattr('cli_dispatcher.window_behavior.drag',lambda w:None)
 monkeypatch.setattr('cli_dispatcher.window_behavior.capture_position',lambda w:next(samples))
 monkeypatch.setattr('cli_dispatcher.window_behavior.place',lambda w,**kw:calls.append(kw))
 host=TransferWindowHost(SimpleNamespace(),Window,preferences=tmp_path/'mini.json')
 host.window=Window();host.collapsed=False
 host.begin_drag()
 assert host.docked and host.side==side and host.position==position
 assert calls==[dict(position=rect[:2],side=side,size=(338,680),expanded=False,raise_window=False)]
 assert json.loads(host.preferences.read_text())['position']==list(position)
 assert host.collapsed and host.mode=='hidden' and host.window.calls[-1]=='hide'


@pytest.mark.parametrize('side',['top','left','right'])
def test_legacy_floating_hide_restores_as_docked_without_losing_position(tmp_path,side):
 host=TransferWindowHost(SimpleNamespace(),Window,preferences=tmp_path/'mini.json')
 host.window=Window();host.position=(300,220);host.side=side;host.docked=False;host.collapsed=False;host.mode='panel'
 host.set_collapsed(True)
 assert host.mode=='hidden' and not host.docked and host.position==(300,220)
 restored=TransferWindowHost(SimpleNamespace(),Window,preferences=host.preferences)
 assert restored.restore_view() is None and restored.window is None and restored.worker is None
 assert (restored.position,restored.side,restored.docked)==((300,220),side,True)


@pytest.mark.parametrize('fail',[False,True])
def test_drag_transaction_blocks_idle_redock_until_snap_finishes(tmp_path,monkeypatch,fail):
 host=TransferWindowHost(SimpleNamespace(),Window,preferences=tmp_path/'mini.json')
 host.window=Window();host.collapsed=False;host.docked=True
 calls=[]
 def drag(window):
  assert host.dragging
  if fail:raise RuntimeError('cancelled native drag')
 def finish():
  assert host.dragging
  calls.append('settled')
 monkeypatch.setattr('cli_dispatcher.window_behavior.drag',drag)
 monkeypatch.setattr(host,'_finish_drag',finish)
 if fail:
  with pytest.raises(RuntimeError):host.begin_drag()
 else:host.begin_drag()
 assert not host.dragging and calls==([] if fail else ['settled'])



def test_stale_hover_cannot_show_handle_after_explicit_hide(tmp_path):
 host=TransferWindowHost(SimpleNamespace(),lambda:pytest.fail('Stale hover must not create a window'),preferences=tmp_path/'mini.json')
 revision=host.view_revision;host.hide()
 host.show_tab(expected_revision=revision)
 assert host.window is None and host.worker is None


def test_stale_auto_hide_cannot_cancel_a_new_explicit_open(tmp_path):
 service=SimpleNamespace(acp_pair=None,auto_transfer_live=None,get_auto_transfer_live_state=lambda:{'state':'idle'})
 host=TransferWindowHost(service,Window,preferences=tmp_path/'mini.json')
 host.docked=True;host.open();revision=host.view_revision;host.open()
 try:
  host.auto_hide(revision)
  assert not host.collapsed and 'hide' not in host.window.calls
  host.auto_hide(host.view_revision);assert host.collapsed and host.window.calls[-1]=='hide'
 finally:host.shutdown();host.worker.join(1)



def test_new_console_is_already_docked_right_without_any_pin_action():
 host=TransferWindowHost(SimpleNamespace(),Window)
 assert host.side=='right' and host.docked and host.collapsed


def test_all_saved_float_modes_migrate_to_mandatory_dock(tmp_path):
 prefs=tmp_path/'mini.json'
 prefs.write_text('{"position":[300,200],"side":"top","mode":"hidden","docked":false}')
 host=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
 assert host.side=='right' and host.docked and host.position==(300,200)
 host.side='left';host.docked=False;host._save_preferences()
 other=TransferWindowHost(SimpleNamespace(),Window,preferences=prefs)
 assert other.side=='left' and other.docked
