"""Dispatcher actual JavaScript regression, no live CDP."""
import pytest
from test_chatgpt_send_dom_integration import node_adapter
from cli_dispatcher.providers.chrome_adapter import DispatcherChatGPTAdapter
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider
from bridge.adapters.base import AdapterSendUncertain


def prepare(make, drop=0, extra='', options=None):
    ad,cdp=make({'h4Labels':True,'oldTexts':['a','b','c','d','e'], **(options or {})})
    ad.__class__=DispatcherChatGPTAdapter
    original=cdp.evaluate
    changed=[False]
    def evaluate(expression, **kw):
        if 'BRIDGE_CG_PHASE=ack' in expression and not changed[0]:
            changed[0]=True
            expression='(() => {for(let i=0;i<'+str(drop)+';i++) userBox.remove(userBox.children[0]);'+extra+';return '+expression+'})()'
        return original(expression,**kw)
    cdp.evaluate=evaluate
    ad.is_generating=lambda:False
    # Fast settle for offline DOM fixture (production uses longer budget/gap).
    ad.reply_stable_samples = 2
    ad.reply_stable_gap = 0.001
    ad.reply_stable_budget = 2.0
    return ad,cdp


@pytest.mark.parametrize('drop',[0,1,3,4])
def test_prefix_removal_one_submit(node_adapter,drop):
    ad,cdp=prepare(node_adapter,drop)
    ad.paste_and_send('offline-new')
    assert ad._dispatcher_ack=='node:6'
    assert cdp.stats()['clicks']==1


@pytest.mark.parametrize('drop,extra,options',[
    (5,'',{}),(0,'',{'extraAck':True}),
    (1,'userBox.children.reverse()',{}),
    (1,"userBox.children[0].children[1].children[0].innerText='edited'",{}),
    (1,"userBox.children.at(-1).children[1].children[0].innerText='wrong'",{}),
    (0,'',{'noAck':True,'recreateOldTurn':True}),
    (0,"location.href='https://chatgpt.com/c/OTHER'",{}),
])
def test_ambiguous_deltas_still_block(node_adapter,drop,extra,options):
    ad,cdp=prepare(node_adapter,drop,extra,options)
    with pytest.raises(AdapterSendUncertain):ad.paste_and_send('offline-new')
    assert cdp.stats()['clicks']==1 and not ad._dispatcher_ack


def test_full_provider_correlates_adjacent_reply_not_array_index(node_adapter):
    extra="""const old=new El('div');old.append(new El('h4',{class:'sr-only'},'ChatGPT said:'));
    old.append(new El('div',{class:'markdown'},'OLD ANSWER'));old.parentElement=userBox;userBox.children.unshift(old);
    const a=userBox.append(new El('div'));a.append(new El('h4',{class:'sr-only'},'ChatGPT said:'));
    a.append(new El('div',{'data-markdown-text-style':'assistant-message'},'NEW ANSWER'));"""
    ad,cdp=prepare(node_adapter,1,extra)
    r=ChromeGptProvider(pin='PINNED-ID-111',adapter=ad,reply_timeout=1).send('offline-new',session_id='PINNED-ID-111')
    assert r.outcome=='ok' and r.text=='NEW ANSWER'
    assert cdp.stats()['clicks']==1


def test_lost_click_is_not_retried(node_adapter):
    ad,cdp=prepare(node_adapter,options={'clickError':True})
    r=ChromeGptProvider(pin='PINNED-ID-111',adapter=ad).send('offline-new',session_id='PINNED-ID-111')
    assert r.outcome=='uncertain' and cdp.stats()['clicks']==1


def test_dispatcher_ack_floors_tiny_cdp_budget(node_adapter, monkeypatch):
    """Near-deadline ACK must not call parent CDP evaluate with a 1ms budget."""
    from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter

    ad, _cdp = prepare(node_adapter, 0)
    seen = []

    def fake_super(self, expression, *, phase, cancel=None, timeout=2.0):
        seen.append(timeout)
        return {"ok": True, "confirmed": True, "turnId": "node:x"}

    monkeypatch.setattr(ChatGPTCdpAdapter, "_evaluate_send_phase", fake_super)
    ad._evaluate_send_phase("ACK_TEMPLATE_PLACEHOLDER", phase="baseline", timeout=0.001)
    assert seen == [0.35]
    assert ad._dispatcher_ack is None

# Bind the production provider method before the native fixture prohibits external calls.
_REAL_SEND = ChromeGptProvider.send
from test_cli_dispatcher_ux_native import gui, desktop_root, _pump
import os


@pytest.mark.skipif(os.environ.get('DISPATCHER_NATIVE_TESTS')!='1',reason='native Tk opt-in')
def test_gui_connect_send_virtual_ack_reply_history_reopen(gui,node_adapter,monkeypatch):
    extra="""const a=userBox.append(new El('div'));a.append(new El('h4',{class:'sr-only'},'ChatGPT said:'));
    a.append(new El('div',{'data-markdown-text-style':'assistant-message'},'GUI CONFIRMED REPLY'));"""
    ad,cdp=prepare(node_adapter,1,extra)
    provider=gui.providers['Chrome GPT']
    def connect(*,pin):
        provider.pin=pin;provider._adapter=ad
        return pin
    monkeypatch.setattr(provider,'connect',connect)
    monkeypatch.setattr(provider,'send',_REAL_SEND.__get__(provider,ChromeGptProvider))
    gui._ux.chrome_chat_ids=['PINNED-ID-111']
    gui._ux.chrome_chat_list.insert('end','Offline dedicated chat')
    gui._ux.chrome_chat_list.selection_set(0)
    gui._chrome_connect_selected()
    _pump(gui,lambda:not getattr(gui,'_chrome_connecting',False))
    gui._open_connected_chrome_chat()
    _pump(gui, lambda: not getattr(gui, '_chrome_connecting', False))
    gui.input.insert('1.0','OFFLINE full GUI flow')
    gui.send_btn.invoke()
    _pump(gui,lambda:not gui._busy)
    assert cdp.stats()['clicks']==1
    assert 'GUI CONFIRMED REPLY' in gui.chat.get('1.0','end')
    from cli_dispatcher.session_store import SessionStore
    restored=SessionStore(gui.store.path)
    assert restored.get_messages('Chrome GPT')[-1].text=='GUI CONFIRMED REPLY'
    assert restored._data['chrome_operations']['PINNED-ID-111']['state']=='ok'
    meta=restored.list_chats(key='Chrome GPT')[0]
    gui._chat_id_by_list_index=[meta.id];gui.chats_list.delete(0,'end');gui.chats_list.insert('end',meta.title);gui.chats_list.selection_set(0)
    gui._open_selected_chat()
    assert gui.provider_name.get()=='Chrome GPT'
    assert gui.session_var.get()=='PINNED-ID-111'
