"""No network/models: bootstrap navigation, non-activation and single-flight."""
import threading
import time
from pathlib import Path
import pytest
from cli_dispatcher import chrome_connection as c
from cli_dispatcher import desktop_r2 as r2
from bridge.cdp import launch


def setup_ready(monkeypatch, *, already=False, pages=None):
    calls=[]
    monkeypatch.setattr(c,'owns_bridge_endpoint',lambda *a:True)
    monkeypatch.setattr(c,'minimize_bridge_chrome_windows',lambda *a:dict(ok=True))
    monkeypatch.setattr(c,'start_bridge_chrome',lambda **kw: calls.append(kw) or dict(started=not already,already=already))
    monkeypatch.setattr(c,'cdp_json_version',lambda p: {'webSocketDebuggerUrl':'ws://local'})
    monkeypatch.setattr(c,'list_targets',lambda p: pages if pages is not None else [dict(type='page',url='https://chatgpt.com/c/test-pin')])
    monkeypatch.setattr(r2,'_probe_chat_readonly',lambda *a:dict(authorized=True,ok=True,draft_chars=0))
    monkeypatch.setattr(c,'create_tab',lambda *a,**kw:calls.append(('create',a,kw)))
    return calls


def test_cold_start_has_exact_pin_background_and_never_send(monkeypatch):
    calls=setup_ready(monkeypatch)
    result=c.connect_chrome_readonly('test-pin')
    assert result['state']=='connected' and result['started']
    assert calls==[dict(port=9222,profile=c.BRIDGE_CHROME_PROFILE,url='https://chatgpt.com/c/test-pin',background=True,windowless=True)]


def test_existing_missing_pin_creates_only_one_background_target(monkeypatch):
    calls=setup_ready(monkeypatch,already=True,pages=[])
    result=c.connect_chrome_readonly('test-pin',timeout=.3)
    assert result['state']=='not_ready'
    assert len([x for x in calls if isinstance(x,tuple)])==1


def test_fresh_launch_does_not_duplicate_loading_tab(monkeypatch):
    calls=setup_ready(monkeypatch,pages=[dict(type='page',url='about:blank')])
    result=c.connect_chrome_readonly('test-pin',timeout=.1)
    assert result['state']=='not_ready' and len(calls)==1


def test_login_is_not_connection_ready(monkeypatch):
    setup_ready(monkeypatch,pages=[dict(type='page',url='https://chatgpt.com/auth/login')])
    assert c.connect_chrome_readonly('test-pin')['state']=='login_required'


def test_duplicate_pins_rejected(monkeypatch):
    setup_ready(monkeypatch,pages=[dict(type='page',url='https://chatgpt.com/c/test-pin')]*2)
    assert c.connect_chrome_readonly('test-pin')['state']=='failed'


def test_bootstrap_singleflight_close(monkeypatch):
    waiting=threading.Event(); calls=[]
    def connect(*a,**kw):
        calls.append(a);waiting.wait(2);return dict(state='connected')
    connection=c.ChromeConnection('test-pin',connector=connect)
    try:
        for _ in range(6):assert connection.start()['state']=='connecting'
        assert len(calls)==1
        connection.close();waiting.set();connection.worker.join(2)
        assert connection.start()['state']=='stopped'
    finally:waiting.set()


def test_existing_chrome_no_minimize_or_launch(monkeypatch):
    monkeypatch.setattr(launch,'cdp_json_version',lambda p: {'webSocketDebuggerUrl':'ws://local'})
    def forbidden(*a,**kw):raise AssertionError('must not manipulate existing window')
    monkeypatch.setattr(launch,'minimize_bridge_chrome_windows',forbidden)
    monkeypatch.setattr(launch.subprocess,'Popen',forbidden)
    assert launch.start_bridge_chrome(background=True)['already']


def test_occupied_non_cdp_port_no_launch(monkeypatch):
    monkeypatch.setattr(launch,'cdp_json_version',lambda p:None)
    monkeypatch.setattr(launch,'port_open',lambda *a:True)
    def forbidden(*a,**kw):raise AssertionError('must not launch into occupied port')
    monkeypatch.setattr(launch.subprocess,'Popen',forbidden)
    assert 'occupied' in launch.start_bridge_chrome(background=True)['error']


def test_cold_launcher_creates_minimized_unfocused_cdp_window(monkeypatch,tmp_path):
    states=iter([None,{'webSocketDebuggerUrl':'ws://local'}])
    monkeypatch.setattr(launch,'cdp_json_version',lambda *a:next(states))
    monkeypatch.setattr(launch,'port_open',lambda *a:False)
    monkeypatch.setattr(launch,'find_chrome_exe',lambda:Path('fake-chrome.exe'))
    calls=[]
    class _Proc:
        pid=7777
    def fake_popen(args,**kw):
        calls.append(('process',args,kw));return _Proc()
    monkeypatch.setattr(launch.subprocess,'Popen',fake_popen)
    from bridge.cdp import client
    class Cdp:
        def __init__(self,*a,**kw):pass
        def call(self,method,params,**kw):
            calls.append((method,params));return {'targetId':'new-pin'}
        def close(self):pass
    monkeypatch.setattr(client,'SyncCdp',Cdp)
    monkeypatch.setattr(client,'browser_ws_url',lambda p:'ws://local')
    launch._clear_chrome_ownership()
    result=launch.start_bridge_chrome(profile=tmp_path/'profile',background=True,windowless=True,url='https://chatgpt.com/c/test-pin')
    assert result['background_target']=='new-pin'
    assert result['owned'] is True and result['pid']==7777
    assert '--no-startup-window' in calls[0][1]
    assert not any(x.startswith('https://') for x in calls[0][1])
    assert calls[1]==('Target.createTarget',dict(url='https://chatgpt.com/c/test-pin',background=True,focus=False,newWindow=True,windowState='minimized'))
    if launch.os.name=='nt':assert calls[0][2]['startupinfo'].wShowWindow==7


def test_foreign_profile_no_tab_access_or_start(monkeypatch):
    monkeypatch.setattr(c,'cdp_json_version',lambda p:{'webSocketDebuggerUrl':'ws://foreign'})
    monkeypatch.setattr(c,'owns_bridge_endpoint',lambda *a:False)
    def forbidden(*a,**kw):raise AssertionError('foreign browser must be untouched')
    monkeypatch.setattr(c,'list_targets',forbidden)
    monkeypatch.setattr(c,'start_bridge_chrome',forbidden)
    monkeypatch.setattr(c,'minimize_bridge_chrome_windows',forbidden)
    assert c.connect_chrome_readonly('test-pin')['state']=='failed'


def test_existing_verified_bridge_is_minimized_on_reconnect(monkeypatch):
    setup_ready(monkeypatch,already=True)
    calls=[]
    monkeypatch.setattr(c,'minimize_bridge_chrome_windows',lambda port:calls.append(port) or dict(ok=True))
    assert c.connect_chrome_readonly('test-pin')['state']=='connected'
    assert calls==[9222]


def test_failed_background_transition_does_not_claim_ready(monkeypatch):
    setup_ready(monkeypatch,already=True)
    monkeypatch.setattr(c,'minimize_bridge_chrome_windows',lambda port:dict(ok=False))
    assert c.connect_chrome_readonly('test-pin')['state']=='failed'


def test_login_window_only_opens_after_explicit_call_for_owned_profile(monkeypatch):
    calls=[]
    monkeypatch.setattr(c,'owns_bridge_endpoint',lambda *a:True)
    monkeypatch.setattr(c,'show_bridge_chrome_windows',lambda port:calls.append(port) or dict(ok=True))
    connection=c.ChromeConnection('test-pin')
    assert not calls
    connection.show_login();assert calls==[9222]
    monkeypatch.setattr(c,'owns_bridge_endpoint',lambda *a:False)
    with pytest.raises(ValueError):connection.show_login()
    assert calls==[9222]

def test_creation_receipt_bound_to_browser_profile_and_port(monkeypatch,tmp_path):
    from bridge.cdp import launch
    monkeypatch.setattr(launch,'_created_bridge_tab',dict(port=9222,
        profile=str(tmp_path.resolve()),browser_ws='ws://new-browser',
        target_id='created',url='https://chatgpt.com/c/main'))
    assert launch.created_bridge_tab(9222,tmp_path,'ws://new-browser')['target_id']=='created'
    assert launch.created_bridge_tab(9222,tmp_path,'ws://old-browser') is None
    assert launch.created_bridge_tab(9223,tmp_path,'ws://new-browser') is None
    assert launch.created_bridge_tab(9222,tmp_path/'other','ws://new-browser') is None
