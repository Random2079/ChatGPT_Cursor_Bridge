"""Background CDP never activates a native window, even on failure/Stop."""
import pytest
from bridge.cdp.background import background_page
from bridge.adapters.base import AdapterSendUncertain
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from cli_dispatcher.providers.chrome_adapter import DispatcherChatGPTAdapter


class Cdp:
    def __init__(self):
        self.calls = []
    def call(self, method, params):
        assert method == 'Emulation.setFocusEmulationEnabled'
        self.calls.append(params['enabled'])
        return {}


@pytest.mark.parametrize('failed',[False,True])
def test_nested_emulation_released_on_success_or_error(failed):
    c = Cdp()
    try:
        with background_page(c):
            with background_page(c):
                assert c.calls == [True]
            assert c.calls == [True]
            if failed:
                raise AdapterSendUncertain('do not retry')
    except AdapterSendUncertain:
        assert failed
    assert c.calls == [True,False]
    assert c._bridge_background_depth == 0


def test_adapter_uncertain_is_not_retried_and_releases_emulation(monkeypatch):
    ad = DispatcherChatGPTAdapter.__new__(DispatcherChatGPTAdapter)
    ad._cdp = Cdp()
    ad.pinned_conversation_id = 'test-pin'
    ad.send_button_timeout, ad.ack_timeout, ad.send_poll_interval = 8,15,.15
    attempts = []
    def send(self,*a,**kw):
        attempts.append(1)
        raise AdapterSendUncertain('lost click')
    monkeypatch.setattr(ChatGPTCdpAdapter,'_send_phases',send)
    with pytest.raises(AdapterSendUncertain,match='lost click'):
        ad.paste_and_send('new')
    assert attempts == [1]
    assert ad._cdp.calls == [True,False]


def test_stop_before_send_does_not_touch_cdp():
    ad = DispatcherChatGPTAdapter.__new__(DispatcherChatGPTAdapter)
    ad._cdp = Cdp()
    with pytest.raises(AdapterSendUncertain):
        ad.paste_and_send('new',cancel=lambda:True)
    assert ad._cdp.calls == []


def test_concurrent_send_is_refused_before_background_lock(monkeypatch):
    import threading
    from bridge.adapters.base import AdapterAmbiguity
    ad = DispatcherChatGPTAdapter.__new__(DispatcherChatGPTAdapter)
    ad._cdp = Cdp()
    ad.pinned_conversation_id = 'test-pin'
    ad.send_button_timeout, ad.ack_timeout, ad.send_poll_interval = 8,15,.15
    entered, release = threading.Event(),threading.Event()
    calls = []
    def send(self,*a,**kw):
        calls.append(1)
        entered.set()
        assert release.wait(3)
    monkeypatch.setattr(ChatGPTCdpAdapter,'_send_phases',send)
    worker=threading.Thread(target=lambda:ad.paste_and_send('first'))
    worker.start()
    try:
        assert entered.wait(2)
        with pytest.raises(AdapterAmbiguity,match='already in progress'):
            ad.paste_and_send('second')
    finally:
        release.set();worker.join(3)
    assert calls == [1] and ad._cdp.calls == [True,False]


def test_new_pinned_chat_is_created_in_background(monkeypatch):
    from cli_dispatcher.chrome_setup import create_tab
    calls = []
    class Browser:
        def __init__(self,*a,**kw): pass
        def call(self,method,params,**kw):
            calls.append((method,params))
            return {'targetId':'new-target'}
        def close(self): calls.append(('closed',None))
    monkeypatch.setattr('bridge.cdp.client.SyncCdp',Browser)
    monkeypatch.setattr('bridge.cdp.client.browser_ws_url',lambda p:'ws://offline')
    result = create_tab(9222,'https://chatgpt.com/c/test')
    assert result['id']=='new-target'
    assert calls == [('Target.createTarget',{'url':'https://chatgpt.com/c/test','background':True}),('closed',None)]
