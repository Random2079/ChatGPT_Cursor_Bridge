from types import SimpleNamespace
import json
import threading
import time

import pytest

from cli_dispatcher.transfer_window import TransferWindowHost
from cli_dispatcher.desktop_service import DesktopApi


class Event:
    def __init__(self):self.handlers=[]
    def __iadd__(self,fn):self.handlers.append(fn);return self


class Window:
    def __init__(self):
        self.events=SimpleNamespace(closing=Event(),closed=Event(),before_show=Event(),loaded=Event())
        self.calls=[]
    def show(self):self.calls.append('show')
    def restore(self):self.calls.append('restore')
    def hide(self):self.calls.append('hide')
    def minimize(self):self.calls.append('minimize')
    def destroy(self):self.calls.append('destroy')
    def load_url(self,url):self.calls.append('load_url')


def test_existing_small_panel_grows_once_and_later_resize_is_preserved(tmp_path):
    prefs=tmp_path/'mini.json'
    prefs.write_text(json.dumps({'layout_version':2,'size':[330,480],
                                 'position':[100,200],'side':'right','docked':True}), encoding='utf-8')
    host=TransferWindowHost(SimpleNamespace(), lambda: None, preferences=prefs)
    assert host.size==(330,680)
    assert host.position==(100,200) and host.side=='right'
    host._save_preferences()
    saved=json.loads(prefs.read_text(encoding='utf-8'))
    assert saved['layout_version']==3 and saved['size']==[330,680]
    saved['size']=[330,500]
    prefs.write_text(json.dumps(saved), encoding='utf-8')
    assert TransferWindowHost(SimpleNamespace(), lambda: None, preferences=prefs).size==(330,500)


def test_lifecycle_diagnostics_distinguish_autohide_load_and_creation(monkeypatch):
    rows=[]
    service=SimpleNamespace(events=SimpleNamespace(append=lambda *a,**kw:rows.append((a,kw))))
    window=Window()
    host=TransferWindowHost(service,lambda:window)
    # No running observer or live dependencies in this window-only test.
    monkeypatch.setattr(host,'_run',lambda:None)
    host.open();worker=host.worker
    window.events.loaded.handlers[0]()
    host.auto_hide(host.view_revision)
    host.open();host.hide();host.open()
    snapshot=host.snapshot()['mini_window_lifecycle']
    assert snapshot['created']==1 and snapshot['loaded']==1
    assert snapshot['opened']==3 and snapshot['hidden']==2
    assert snapshot['mouse_leave_autohide']==1
    assert host.worker is worker and 'load_url' not in window.calls
    assert all(a[1]=='mini_window' and kw['source']=='view' for a,kw in rows)
    snapshot['created']=99
    assert host.snapshot()['mini_window_lifecycle']['created']==1
    host.shutdown();worker.join(1)


def test_snapshot_shows_codex_while_poll_waits_for_its_turn(tmp_path):
    from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand

    entered, release = threading.Event(), threading.Event()
    def deliver(_task):
        entered.set()
        assert release.wait(3)
        return {'status': 'sent', 'text': 'ok'}

    hub=MultiAgentHub(tmp_path, deliver=deliver,
                      probe_executor=lambda _agent: {'available': True})
    hub.register(alias='Codex', executor='codex', repo=str(tmp_path), project_id='Bridge')
    hub.route(ParsedCommand(body='Адаптировать интерфейс', target='Codex'), source_id='event-1')
    service=SimpleNamespace(_multi_agent_hub=hub,
        automatic_cursor_view=lambda **_kw: {'multi_agents': {'agents': [{
            'alias':'Codex', 'status':'available', 'availability':'available'}]}},
        get_auto_transfer_live_state=lambda: (hub.process_ready() and
            {'transfer_source':'extension', 'state':'watching', 'extension':{}}))
    host=TransferWindowHost(service, lambda: None)
    thread=threading.Thread(target=host.poll_once)
    thread.start()
    try:
        assert entered.wait(3)
        agent=host.snapshot()['multi_agents']['agents'][0]
        assert agent['alias']=='Codex' and agent['busy'] is True
        assert agent['status']=='busy' and agent['current_title']=='Адаптировать интерфейс'
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive()
    assert host.snapshot()['multi_agents']['agents'][0]['busy'] is False


def test_poll_publishes_an_arm_that_happened_during_the_slow_read():
    class Service:
        def __init__(self):
            self.mode = 'disarmed'
            self.pin = 'old'

        def automatic_cursor_view(self, *, refresh=True):
            return {
                'automatic_send': {'mode': self.mode},
                'automatic_cursor': {'pin': self.pin},
            }

        def get_auto_transfer_live_state(self):
            self.mode = 'on'
            self.pin = 'cur-b'
            return {'transfer_source': 'extension', 'state': 'watching', 'extension': {}}

    host = TransferWindowHost(Service(), lambda: None)
    host.poll_once()
    snap = host.snapshot()
    assert snap['automatic_send']['mode'] == 'on'
    assert snap['automatic_cursor']['pin'] == 'cur-b'
    assert snap['state'] == 'watching'


def test_observer_runs_before_slow_catalog_refresh(monkeypatch):
    clock=[100.0];order=[]
    monkeypatch.setattr('cli_dispatcher.transfer_window.time.monotonic',lambda:clock[0])
    def read():
        order.append(('observe',clock[0]))
        return dict(state='watching',cursor_transport='cdp')
    def catalog(_):
        order.append(('catalog',clock[0]));clock[0]+=4
        return dict(gpt=[],chrome_available=True)
    service=SimpleNamespace(get_auto_transfer_live_state=read,list_auto_transfer_chats=catalog,
                            auto_transfer_live=None,acp_pair=None)
    host=TransferWindowHost(service,lambda:None)
    host.collapsed=False
    host.poll_once()
    assert order==[('observe',100.0),('catalog',100.0)]
    assert not host.snapshot().get('mini_poll_error')
    # Previously the same synchronous catalogue delayed this observer by 4 s.
    assert clock[0]==104.0 and host.worker is None


def test_one_window_one_poll_owner_close_minimize_restore_never_stop_or_send():
    windows=[];polls=[];gate=threading.Event()
    def read():
        polls.append(1);gate.set()
        return dict(state='uncertain',return_text='saved',operation_id='old',cursor_transport='acp')
    service=SimpleNamespace(get_auto_transfer_live_state=read,acp_pair=None,auto_transfer_live=None)
    def create():w=Window();windows.append(w);return w
    host=TransferWindowHost(service,create,interval=.02)
    api=DesktopApi(service,window_host=host)
    try:
        threads=[threading.Thread(target=api.open_transfer_window) for _ in range(4)]
        for t in threads:t.start()
        for t in threads:t.join()
        assert gate.wait(1) and len(windows)==1
        worker=host.worker
        assert windows[0].events.closing.handlers[0]() is False
        api.minimize_transfer_window()
        before=len(polls);deadline=time.monotonic()+1
        while len(polls)==before and time.monotonic()<deadline:time.sleep(.01)
        assert len(polls)>before and host.worker is worker and worker.is_alive()
        # Two view readers receive copies, without causing observer polls.
        with host.poll_lock:
            before=len(polls)
            for _ in range(10):
                state=api.get_transfer_window_state()['data']
                assert state['return_text']=='saved' and state['state']=='uncertain'
                state['state']='complete'
            assert len(polls)==before and host.snapshot()['state']=='uncertain'
        api.open_transfer_window()
        assert len(windows)==1 and 'show' in windows[0].calls
        assert 'restore' not in windows[0].calls
        assert set(windows[0].calls)<={'show','restore','hide','minimize'}
    finally:host.shutdown();worker.join(1)


def test_poll_completion_and_error_do_not_show_or_focus_window():
    w=Window()
    state=dict(state='complete',return_text='answer',cursor_transport='acp')
    service=SimpleNamespace(get_auto_transfer_live_state=lambda:dict(state),acp_pair=None,auto_transfer_live=None)
    host=TransferWindowHost(service,lambda:w)
    host.window=w  # Offline poll, no worker or native UI.
    host.poll_once();host.poll_once()
    assert w.calls==[] and host.snapshot()['return_text']=='answer'
    def fail():raise ValueError('target missing')
    service.get_auto_transfer_live_state=fail
    host.poll_once()
    assert host.snapshot()['return_text']=='answer'
    assert host.snapshot()['mini_poll_error']=='target missing' and not host.snapshot()['live_available']
    assert w.calls==[]


def test_view_uses_current_bound_project_and_existing_executor_without_constructing_one():
    engine=SimpleNamespace(grant={'project':'C:/exact-copy','payload':'Bound task'},data={'history':[]})
    lane=SimpleNamespace(engine=engine,command=None)
    service=SimpleNamespace(acp_pair=lane,auto_transfer_live=None,
        _resolve_acp_project=lambda:'C:/other-selection',
        get_auto_transfer_live_state=lambda:dict(state='waiting_cursor',cursor_transport='acp'))
    host=TransferWindowHost(service,lambda:None)
    host.poll_once()
    assert host.snapshot()['mini_project']=='C:/exact-copy'
    assert host.snapshot()['mini_task']=='Bound task'
    assert host.snapshot()['mini_executor']=='Cursor CLI Auto'
    assert service.acp_pair.engine is engine


@pytest.mark.parametrize('receipt_pin,executor,receipt_project,preview,verified', [
    ('m1', 'agent_p', 'C:/copy', None, True),
    ('main', 'agent_p', 'C:/copy', None, False),
    ('m1', None, 'C:/copy', None, False),
    ('m1', 'agent_p', 'C:/other', None, False),
    ('m1', 'agent_p', 'C:/copy', {'operation_id': 'next'}, False),
])
def test_cli_verification_requires_the_current_chat_project_and_completed_result(
        receipt_pin, executor, receipt_project, preview, verified, monkeypatch):
    monkeypatch.setattr('cli_dispatcher.providers.cursor_cli.find_agent_cmd', lambda: ['agent'])
    receipt = dict(event='local_cli_result', operation_id='done', gpt_pin=receipt_pin,
                   project=receipt_project, verified_executor=executor)
    engine = SimpleNamespace(grant=None, data=dict(state='complete', operation_id='done', history=[receipt]))
    service = SimpleNamespace(acp_pair=SimpleNamespace(engine=engine), auto_transfer_live=None,
        _resolve_acp_project=lambda: 'C:/copy', get_auto_transfer_live_state=lambda: dict(
            state='observing', operation_id='done', cursor_transport='acp', gpt_pin='m1',
            confirmed_gpt_pin='m1', preview=preview))
    host = TransferWindowHost(service, lambda: None)
    host.poll_once()
    assert host.snapshot()['mini_cli_transfer_verified'] is verified


def test_real_launcher_creates_mini_with_same_api_and_without_focus(monkeypatch,tmp_path):
    import sys
    import desktop_fixture_main
    windows=[];configs=[]
    def create(title,url,**kw):
        w=Window();windows.append(w);configs.append(kw);return w
    def start(**kw):
        api=configs[0]['js_api']
        assert api.get_snapshot()['data']['mini_window_available']
        assert api.open_transfer_window()['ok']
        assert api.open_transfer_window()['ok']
        assert len(windows)==2 and configs[1]['js_api'] is api
        assert configs[1]['focus'] is False and configs[1]['on_top'] is False
        assert configs[1]['frameless'] is True and configs[1]['easy_drag'] is False
        assert windows[1].events.closing.handlers[0]() is False
        lifetime=windows[0]._bridge_lifetime
        lifetime.tray=SimpleNamespace(dispose=lambda:None)
        assert windows[0].events.closing.handlers[0]() is False
        assert windows[1].calls.count('destroy')==0 and api._window_host.worker.is_alive()
        assert api.open_transfer_window()['ok'] and len(windows)==2
        lifetime.request_exit()
        assert windows[1].calls.count('destroy')==1 and windows[0].calls.count('destroy')==1
        for handler in windows[0].events.closed.handlers:handler()
    fake=SimpleNamespace(settings={},create_window=create,start=start,FileDialog=SimpleNamespace(FOLDER=1,OPEN=2))
    monkeypatch.setitem(sys.modules,'webview',fake)
    monkeypatch.setattr('bridge.cdp.launch.stop_owned_bridge_chrome',lambda **kw:None)
    service=SimpleNamespace(is_fixture=False,busy=False,acp_pair=None,auto_transfer_live=None,
        get_auto_transfer_live_state=lambda:dict(state='uncertain'),get_snapshot=lambda:dict(busy=False),
        close=lambda:None,events=SimpleNamespace(append=lambda *a,**kw:None))
    desktop_fixture_main.launch(service,tmp_path)
    assert 'destroy' in windows[1].calls
    assert windows[1].calls.count('destroy')==1


def test_sidebar_exact_chat_selection_blocked_when_transfer_unfinished():
    import pytest
    calls=[]
    service=SimpleNamespace(auto_connect_auto_transfer_chats=lambda *a:calls.append(a))
    host=TransferWindowHost(service,lambda:None)
    host.chat_list={'gpt':[{'key':'gpt:exact:target'}]}
    host.data={'state':'uncertain'}
    with pytest.raises(ValueError):host.select_chat('gpt:exact:target')
    assert not calls
    host.data={'state':'complete'}
    with pytest.raises(ValueError):host.select_chat('same title is not a key')
    host.select_chat('gpt:exact:target')
    assert calls==[('gpt:exact:target','')]


def test_cached_observer_ready_expires_without_mutating_backend():
    host=TransferWindowHost(SimpleNamespace(),lambda:None)
    host.data={'observer_ready':True,'gpt_boundary_found':True,'live_available':True,'_mini_cached_at':time.monotonic()-6}
    assert not host.snapshot()['observer_ready'] and not host.snapshot()['live_available']
    assert not host.snapshot()['gpt_boundary_found']
    assert host.data['observer_ready'] is True


def test_pinned_chat_and_picker_update_together_when_boundary_recovers():
    pin='m1'
    state=dict(state='observing', selected_gpt_key='', confirmed_gpt_pin=pin,
               gpt_pin=pin, opened_gpt_target_id='fresh', gpt_cdp_available=True,
               gpt_boundary_found=False, observer_ready=False, boundary_retry_pending=True)
    service=SimpleNamespace(acp_pair=None, auto_transfer_live=None, get_auto_transfer_live_state=lambda: dict(state),
                            auto_chat_catalog=SimpleNamespace(data={'chats': {pin: {'pin':pin, 'title':'M_1'}}}))
    host=TransferWindowHost(service, lambda: None)
    host.chat_list=dict(gpt=[dict(pin=pin, key='gpt:m1', status='Отключён', available=False, title='M_1')])
    host.poll_once()
    waiting=host.snapshot()
    assert waiting['selected_gpt_key']=='gpt:m1:fresh'
    assert waiting['gpt_pin_confirmed'] and not waiting['gpt_boundary_found'] and not waiting['observer_ready']
    assert waiting['mini_chats'][0]['available'] and waiting['mini_chats'][0]['status']=='Открыт · pin подтверждён'
    state.update(gpt_boundary_found=True, observer_ready=True, boundary_retry_pending=False)
    host.poll_once()
    restored=host.snapshot()
    assert restored['gpt_boundary_found'] and restored['observer_ready'] and not restored['boundary_retry_pending']
    assert restored['mini_chats']==waiting['mini_chats']


def _cursor_view():
    return {'automatic_cursor': {'reason': 'same_chat', 'verified': True, 'available': True}}


def test_slow_gpt_read_does_not_block_same_chat():
    from cli_dispatcher.transfer_window import _GPT_STATUS_TIMEOUT
    entered = threading.Event()
    release = threading.Event()
    seen = []

    def slow(status_timeout=None):
        seen.append(status_timeout)
        entered.set()
        assert release.wait(2)
        return dict(state='observing', cursor_transport='cdp', confirmed_gpt_pin='p')

    service = SimpleNamespace(
        acp_pair=None, auto_transfer_live=None,
        get_auto_transfer_live_state=slow, automatic_cursor_view=_cursor_view,
    )
    host = TransferWindowHost(service, lambda: None)
    worker = threading.Thread(target=host.poll_once)
    worker.start()
    assert entered.wait(1)
    cursor = host.snapshot()['automatic_cursor']
    assert cursor['reason'] == 'same_chat' and cursor['verified'] is True and cursor['available'] is True
    release.set()
    worker.join(2)
    assert not worker.is_alive()
    assert seen == [_GPT_STATUS_TIMEOUT]
    assert host.snapshot()['automatic_cursor']['reason'] == 'same_chat'


def test_gpt_status_timeout_keeps_same_chat():
    def timed_out(status_timeout=None):
        assert status_timeout == 2
        raise TimeoutError('CDP call timed out after 2.00s')

    service = SimpleNamespace(
        acp_pair=None, auto_transfer_live=None,
        get_auto_transfer_live_state=timed_out, automatic_cursor_view=_cursor_view,
    )
    host = TransferWindowHost(service, lambda: None)
    host.data.update(observer_ready=True, gpt_boundary_found=True, live_available=True)
    host.poll_once()
    snap = host.snapshot()
    assert snap['automatic_cursor']['reason'] == 'same_chat'
    assert snap['automatic_cursor']['verified'] is True
    assert 'timed out' in snap['mini_poll_error']
    assert not snap['observer_ready'] and not snap['gpt_boundary_found'] and not snap['live_available']

