"""Catalog/open/select tests: fake browser CDP only; no model calls."""
from copy import deepcopy
import json
from pathlib import Path
import os
import shutil
import subprocess

import pytest
from bridge.cdp.discover import ChatTarget
from cli_dispatcher.auto_transfer_chats import AutoChatCatalog, CURSOR_LIST_JS, chat_link


@pytest.fixture
def catalog(tmp_path,monkeypatch):
    state=dict(tabs=[],calls=[],clicks=[],cursor_pin='cur-a',create_calls=0,fail_create=False,
        cursor_draft='',chrome_down=False,opening_wrong_pin=False)
    cursor=ChatTarget(9226,'window','Agents','file://workbench','ws://cursor','cursor')
    def tabs(_):
        if state['chrome_down']:raise ConnectionError('CDP unavailable')
        return list(state['tabs'])
    class Client:
        def __init__(self,ws,**kwargs):self.ws=ws;state.setdefault('connections',[]).append(ws)
        def close(self):state.setdefault('closed',[]).append(self.ws)
        def call(self,method,params,**kwargs):
            if method=='Emulation.setFocusEmulationEnabled':
                state.setdefault('background',[]).append(params['enabled']);return {}
            state['calls'].append((method,params))
            if method=='Page.navigate':
                assert self.ws!='ws://browser'
                idx=next(i for i,t in enumerate(state['tabs']) if t.ws_url==self.ws)
                old=state['tabs'][idx];pin=chat_link(params['url'])[0]
                state['tabs'][idx]=ChatTarget(9222,old.target_id,'Chat '+pin,params['url'],old.ws_url,'chatgpt')
                if state.get('fail_navigation'):raise TimeoutError('lost navigation response')
                return dict(frameId='frame')
            assert method=='Target.createTarget'
            assert params['background'] is True and params['focus'] is False
            state['create_calls']+=1
            pin=chat_link(params['url'])[0]
            if state['fail_create']:raise TimeoutError('lost create result')
            state['tabs'].append(ChatTarget(9222,'created-'+pin,'Chat '+pin,params['url'],'ws://gpt/'+pin,'chatgpt'))
            return dict(targetId='created-'+pin)
        def evaluate(self,js,**kwargs):
            if self.ws=='ws://cursor':
                if js==CURSOR_LIST_JS:return dict(rows=[dict(pin='cur-a',title='First chat'),dict(pin='cur-b',title='Second chat'),dict(pin='bc-cloud',title='Cloud')],active=[state['cursor_pin']],cached=state.get('cached',[]))
                if '.click()' in js:raise AssertionError('must not switch the visible cursor chat')
                if state.get('cursor_unknown'):return dict(ok=False,reason='unknown_prompt')
                if 'const expectedCursorPin="' in js:
                    wanted=js.split('const expectedCursorPin="',1)[1].split('"',1)[0]
                    if wanted in state.get('mounted',{state['cursor_pin']}):
                        return dict(ok=True,pin=wanted,surface='active' if wanted==state['cursor_pin'] else 'cached',streaming=False,draft=state['cursor_draft'],rows=[dict(id='a',role='assistant',text='A')])
                    return dict(ok=False,reason='cursor_main_chat_missing')
                return dict(ok=True,pin=state['cursor_pin'],streaming=False,draft=state['cursor_draft'],rows=[dict(id='a',role='assistant',text='A')])
            tab=next((t for t in state['tabs'] if t.ws_url==self.ws),None)
            pin=chat_link(tab.url)[0] if tab else self.ws.rsplit('/',1)[1]
            state['reads']=state.get('reads',0)+1
            if state.get('loading_reads',0):
                state['loading_reads']-=1;return dict(ok=False,reason='composer_missing')
            return dict(ok=True,pin='wrong-pin' if state['opening_wrong_pin'] else pin,streaming=False,draft='',rows=[dict(id='a',role='assistant',text='A')])
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.SyncCdp',Client)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.browser_ws_url',lambda _: 'ws://browser')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.owns_bridge_chrome_endpoint',lambda *args:True)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.list_chatgpt_chats',tabs)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.list_targets',lambda _:[dict(type='page',id=t.target_id,title=t.title,url=t.url,webSocketDebuggerUrl=t.ws_url) for t in tabs(9222)])
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.discover_chatgpt_sidebar',lambda _:dict(ok=True,chats=[dict(url='https://chatgpt.com/c/side-chat',title='Sidebar chat')]))
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.list_cursor_workbenches',lambda _:[cursor])
    c=AutoChatCatalog(tmp_path/'chats.json')
    return c,state


@pytest.mark.parametrize('url',[
 'http://chatgpt.com/c/abc','https://evil.com/c/abc','https://chatgpt.com.evil/c/abc',
 'https://chatgpt.com@evil.com/c/abc','https://chatgpt.com:444/c/abc',
 'https://chatgpt.com/share/abc','https://chatgpt.com/backend-api/conversation/abc',
 'javascript:alert(1)','file:///c:/abc','https://chatgpt.com/c/abc?q=secret',
 'https://chatgpt.com/c/%2e%2e','https://chatgpt.com/c/a\nb'])
def test_invalid_link_never_opens_a_target(catalog,url):
    c,state=catalog
    with pytest.raises(ValueError):c.remember(url,'Bad')
    assert not state['calls']


def test_saved_links_titles_and_restart_without_auto_open(catalog):
    c,state=catalog
    c.remember('https://chat.openai.com/c/one/','My title')
    c.remember('https://chatgpt.com/c/two','Second')
    restored=AutoChatCatalog(c.path)
    assert [(r['pin'],r['title']) for r in restored.view()['gpt']]==[('one','My title'),('two','Second')]
    assert restored.data['chats']['one']['url']=='https://chatgpt.com/c/one'
    assert not state['calls']


def test_sidebar_saved_sessions_and_open_tabs_merge_by_native_pin(catalog,tmp_path):
    c,state=catalog
    session=tmp_path/'legacy.json';session.write_text(json.dumps(dict(chats=[dict(key='Chrome GPT',session_id='legacy',title='Legacy title')],chrome_operations={'old':{'state':'uncertain'}})),encoding='utf-8')
    before=session.read_bytes();c.sessions_paths=(session,)
    c.remember('https://chatgpt.com/c/one','Owner title')
    state['tabs']=[ChatTarget(9222,'t1','Changed window title','https://chatgpt.com/c/one','ws://gpt/one','chatgpt')]
    result=c.refresh()
    assert len(result['gpt'])==3
    assert next(r for r in result['gpt'] if r['pin']=='one')['title']=='Owner title'
    assert {r['pin'] for r in result['gpt']}=={'one','legacy','side-chat'}
    assert session.read_bytes()==before and not state['calls']


def test_open_saved_link_once_in_background_then_reuse_existing(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/one','One')
    assert c.open_gpt('gpt:one')==('chatgpt:created-one','one')
    assert c.open_gpt('gpt:one')==('chatgpt:created-one','one')
    assert state['create_calls']==1
    assert c.data['service_tab']['navigation']['state']=='verified'


def test_multiple_user_tabs_are_neither_adopted_nor_redirected(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/one','One')
    state['tabs']=[ChatTarget(9222,'a','One','https://chatgpt.com/c/one','ws://gpt/one','chatgpt'),
                   ChatTarget(9222,'b','One again','https://chatgpt.com/c/one','ws://gpt/one','chatgpt')]
    before=list(state['tabs']);result=c.refresh();assert len([r for r in result['gpt'] if r['pin']=='one'])==1
    assert c.open_gpt('gpt:one:b')==('chatgpt:created-one','one')
    assert state['tabs'][:2]==before and state['create_calls']==1


def test_lost_open_result_survives_restart_no_second_create(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/one','One');state['fail_create']=True
    with pytest.raises(TimeoutError):c.open_gpt('gpt:one')
    restored=AutoChatCatalog(c.path)
    with pytest.raises(ValueError,match='повтор создания запрещён'):restored.open_gpt('gpt:one')
    assert state['create_calls']==1


def test_cdp_down_keeps_saved_titles_without_opening_anything(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/one','One');state['chrome_down']=True
    result=c.refresh()
    assert result['gpt'][0]['pin']=='one' and not result['gpt'][0]['available']
    assert result['errors'] and not state['calls']


def test_pin_change_is_not_accepted_as_success(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/one','One');state['opening_wrong_pin']=True
    with pytest.raises(ValueError,match='сменила выбранный pin'):c.open_gpt('gpt:one')
    assert c.data['service_tab']['target_id']=='created-one'
    assert c.data['selection'].get('gpt_target_id') is None


def test_cursor_selection_reads_cached_pin_and_never_clicks(catalog):
    c,state=catalog;result=c.refresh()
    assert {r['pin'] for r in result['cursor']}=={'cur-a','cur-b','bc-cloud'}
    assert not next(r for r in result['cursor'] if r['pin']=='bc-cloud')['available']
    with pytest.raises(ValueError,match='не переключаю'):c.choose_cursor('cursor-chat:window:cur-b')
    state['mounted']={'cur-a','cur-b'}
    assert c.choose_cursor('cursor-chat:window:cur-b')==('cursor:window','cur-b')
    assert not state['clicks'] and not state['calls'] and c.data['selection']['cursor_pin']=='cur-b'


def test_cursor_draft_and_cloud_prevent_switch(catalog):
    c,state=catalog;c.refresh();state['cursor_draft']='unsent work'
    with pytest.raises(ValueError):c.choose_cursor('cursor-chat:window:cur-b')
    with pytest.raises(ValueError):c.choose_cursor('cursor-chat:window:bc-cloud')
    assert not state['clicks']


def test_corrupt_saved_list_is_not_reset(tmp_path):
    p=tmp_path/'chats.json';p.write_text('{bad',encoding='utf-8')
    with pytest.raises(ValueError):AutoChatCatalog(p)
    assert p.read_text()=='{bad'


def test_unknown_current_cursor_state_is_not_overridden(catalog):
    c,state=catalog;c.refresh();state['cursor_unknown']=True
    with pytest.raises(ValueError,match='безопасно проверить'):c.choose_cursor('cursor-chat:window:cur-b')
    assert not state['clicks']


def test_already_open_selected_panel_needs_no_click_among_multiple_panels(catalog,monkeypatch):
    c,state=catalog;c.refresh()
    import cli_dispatcher.auto_transfer_chats as module
    cls=module.SyncCdp;original=cls.evaluate
    def multiple(self,js,**kw):
        if self.ws=='ws://cursor' and js!=CURSOR_LIST_JS:
            if 'const expectedCursorPin="cur-b"' in js:
                return dict(ok=True,pin='cur-b',draft='',streaming=False,rows=[dict(id='a',role='assistant',text='A')])
            if '.click()' in js:raise AssertionError('must not switch panels')
            return dict(ok=False,reason='cursor_prompt_ambiguous')
        return original(self,js,**kw)
    monkeypatch.setattr(cls,'evaluate',multiple)
    assert c.choose_cursor('cursor-chat:window:cur-b')==('cursor:window','cur-b')
    assert not state['clicks'] and c.data['selection']['cursor_pin']=='cur-b'


def test_actual_cursor_roster_lists_cached_shell_without_clicking(catalog):
    node=shutil.which('node')
    if not node:pytest.skip('Node unavailable')
    script=r'''const {JSDOM}=require('jsdom'),fs=require('fs');const x=JSON.parse(fs.readFileSync(0,'utf8'));
    const d=new JSDOM('<div data-sidebar-file-drop-agent-id="cur-a">First title\n1h</div><div data-sidebar-file-drop-agent-id="cur-b">Second title\n2h</div><div data-keep-alive-hidden><div class="agent-panel-conversation-shell" data-glass-agent-id="cur-b"></div></div><div class="agent-panel-conversation-shell" data-glass-agent-id="cur-a"></div>',{runScripts:'outside-only'});
    d.window.HTMLElement.prototype.getClientRects=function(){return [{width:10,height:10}];};
    Object.defineProperty(d.window.HTMLElement.prototype,'innerText',{get(){return this.textContent;}});
    console.log(JSON.stringify(d.window.eval(x.list)));'''
    r=subprocess.run([node,'-e',script],input=json.dumps(dict(list=CURSOR_LIST_JS)),
        text=True,encoding='utf-8',capture_output=True,check=True,cwd=Path(__file__).resolve().parents[1]/'desktop_ui',
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    result=json.loads(r.stdout)
    assert result['rows'][0]['title']=='First title'
    assert result['active']==['cur-a'] and result['cached']==['cur-b']


def test_selected_main_and_cursor_survive_restart_without_auto_open_or_click(catalog):
    c,state=catalog
    c.remember('https://chatgpt.com/c/main','Main');c.refresh()
    state['mounted']={'cur-a','cur-b'}
    c.open_gpt('gpt:main');c.choose_cursor('cursor-chat:window:cur-b')
    before=(state['create_calls'],len(state['clicks']))
    restored=AutoChatCatalog(c.path)
    disconnected=restored.view()
    assert disconnected['selected']['gpt_key']=='gpt:main'
    assert disconnected['selected']['cursor_key']=='cursor-chat:window:cur-b'
    assert not disconnected['cursor'][0]['available']
    restored.refresh()
    assert restored.view()['selected']['gpt_key']=='gpt:main:created-main'
    assert restored.view()['selected']['cursor_key']=='cursor-chat:window:cur-b'
    assert (state['create_calls'],len(state['clicks']))==before


def test_last_choice_uses_native_pin_when_chrome_target_changes_after_restart(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/main','Main');c.open_gpt('gpt:main')
    state['tabs']=[ChatTarget(9222,'restarted-target','Main','https://chatgpt.com/c/main','ws://gpt/main','chatgpt')]
    restored=AutoChatCatalog(c.path);restored.refresh()
    assert restored.view()['selected']['gpt_key']=='gpt:main'
    assert restored.open_gpt('gpt:main')==('chatgpt:created-main','main')
    assert state['tabs'][0].target_id=='restarted-target'
    assert state['create_calls']==2


def test_saved_last_choice_does_not_guess_between_duplicate_live_tabs(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/main','Main')
    state['tabs']=[ChatTarget(9222,t,'Main','https://chatgpt.com/c/main','ws://gpt/main','chatgpt') for t in ('one','two')]
    c.refresh()
    assert c.view()['selected']['gpt_key']=='gpt:main'
    c.open_gpt('gpt:main:two')
    restored=AutoChatCatalog(c.path);restored.refresh()
    assert restored.view()['selected']['gpt_key']=='gpt:main:created-main'
    assert state['create_calls']==1


def test_auto_refresh_is_bounded_and_unchanged_catalog_is_not_rewritten(catalog,monkeypatch):
    c,state=catalog
    clock=[100.0]
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.time.monotonic',lambda:clock[0])
    c.refresh_auto();before=c.path.stat().st_mtime_ns
    def forbidden():raise AssertionError('duplicate polling')
    original=c.refresh;monkeypatch.setattr(c,'refresh',forbidden)
    c.refresh_auto();clock[0]+=4;c.refresh_auto()
    monkeypatch.setattr(c,'refresh',original);clock[0]+=2;c.refresh_auto()
    assert c.path.stat().st_mtime_ns==before


def test_foreign_profile_not_read_or_navigated(catalog,monkeypatch):
    c,state=catalog;c.remember('https://chatgpt.com/c/one')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.owns_bridge_chrome_endpoint',lambda *a:False)
    def forbidden(*a,**k):raise AssertionError('foreign profile read/start')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.list_chatgpt_chats',forbidden)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.start_bridge_chrome',forbidden)
    assert not c.refresh()['chrome_available']
    with pytest.raises(ValueError,match='другому профилю'):c.open_gpt('gpt:one',auto_start=True)
    assert not state['calls']


def test_closed_selected_target_reopens_same_pin_only(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/one');c.open_gpt('gpt:one')
    state['tabs']=[]
    assert c.open_gpt('gpt:one:created-one')==('chatgpt:created-one','one')
    assert state['create_calls']==2
    assert c.data['selection']['gpt_pin']=='one'


def test_auto_start_uses_owned_background_helper_only(catalog,monkeypatch):
    c,state=catalog;c.remember('https://chatgpt.com/c/one');running=[False];starts=[]
    def ws(_):
        if not running[0]:raise ConnectionError('closed')
        return 'ws://browser'
    def start(**kw):starts.append(kw);running[0]=True;return dict(already=True)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.browser_ws_url',ws)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.start_bridge_chrome',start)
    c.open_gpt('gpt:one',auto_start=True);c.open_gpt('gpt:one',auto_start=True)
    assert len(starts)==1 and starts[0]['background'] and starts[0]['windowless']
    assert starts[0]['url']=='https://chatgpt.com/c/one'


def test_login_and_loading_do_not_confirm_native_pin(catalog,monkeypatch):
    c,state=catalog;c.remember('https://chatgpt.com/c/one')
    monkeypatch.setattr(c,'_read_target',lambda t:dict(auth_required=True,ok=False))
    with pytest.raises(ValueError,match='входа'):c.open_gpt('gpt:one')
    assert c.data['service_tab']['target_id']=='created-one'
    assert c.data['selection'].get('gpt_target_id') is None
    monkeypatch.setattr(c,'_read_target',lambda t:dict(ok=False))
    with pytest.raises(ValueError,match='не подтвердил'):c.open_gpt('gpt:one',seconds=.01)
    assert state['create_calls']==1


def test_delayed_background_composer_is_re_read_without_second_create(catalog,monkeypatch):
    c,state=catalog;c.remember('https://chatgpt.com/c/other');seen=[]
    def probe(t):
        seen.append(t.target_id)
        if len(seen)==1:raise TimeoutError('navigation context not ready')
        if len(seen)==2:return dict(ok=False,reason='composer_missing')
        return dict(ok=True,pin='other',draft='',streaming=False)
    monkeypatch.setattr(c,'_read_target',probe)
    assert c.open_gpt('gpt:other')==('chatgpt:created-other','other')
    assert len(seen)==3 and state['create_calls']==1


def test_main_other_main_restart_persists_verified_target(catalog):
    c,state=catalog
    for pin in ('main','other'):c.remember('https://chatgpt.com/c/'+pin)
    for pin in ('main','other','main'):
        c.open_gpt('gpt:'+pin)
        assert c.data['selection']['gpt_pin']==pin
    restored=AutoChatCatalog(c.path);restored.refresh()
    assert restored.view()['selected']['gpt_key']=='gpt:main:created-main'
    assert state['create_calls']==1
    assert len([x for x in state['calls'] if x[0]=='Page.navigate'])==2


def test_probe_takes_background_lease_before_runtime_evaluation(monkeypatch):
    calls=[]
    class Client:
        def __init__(self,ws,*,enable_runtime):
            assert enable_runtime is False;calls.append('connect-without-runtime-enable')
        def call(self,method,params):
            assert method=='Emulation.setFocusEmulationEnabled'
            calls.append(('background',params['enabled']))
        def evaluate(self,*a,**k):calls.append('read-only-evaluate');return dict(ok=True,pin='other')
        def close(self):calls.append('close')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.SyncCdp',Client)
    assert AutoChatCatalog._probe(type('Target',(),dict(ws_url='ws://other'))())['pin']=='other'
    assert calls==['connect-without-runtime-enable',('background',True),'read-only-evaluate',('background',False),'close']


def test_main_second_third_main_use_one_owned_target_no_user_navigation(catalog):
    c,state=catalog
    user=ChatTarget(9222,'user','User','https://chatgpt.com/c/second','ws://gpt/user','chatgpt')
    state['tabs']=[user]
    for pin in ('main','second','third'):c.remember('https://chatgpt.com/c/'+pin)
    ids=[]
    for pin in ('main','second','third','main'):
        ids.append(c.open_gpt('gpt:'+pin)[0])
        assert state['tabs'][0]==user
        assert len(state['tabs'])==2
    assert len(set(ids))==1 and state['create_calls']==1
    assert [method for method,_ in state['calls']].count('Page.navigate')==3
    restored=AutoChatCatalog(c.path);restored.refresh();restored.open_gpt(restored.view()['selected']['gpt_key'])
    assert state['create_calls']==1 and len(state['tabs'])==2


def test_owned_tab_draft_or_foreign_url_never_navigated(catalog,monkeypatch):
    c,state=catalog
    for pin in ('main','other'):c.remember('https://chatgpt.com/c/'+pin)
    c.open_gpt('gpt:main');original=c._read_target
    monkeypatch.setattr(c,'_read_target',lambda t:dict(ok=True,pin='main',draft='unsent work',streaming=False))
    with pytest.raises(ValueError,match='черновик'):c.open_gpt('gpt:other')
    assert not any(m=='Page.navigate' for m,_ in state['calls'])
    monkeypatch.setattr(c,'_read_target',original)
    tab=state['tabs'][0];state['tabs'][0]=ChatTarget(9222,tab.target_id,'Foreign','https://example.org',tab.ws_url,'page')
    with pytest.raises(ValueError,match='другой сайт'):c.open_gpt('gpt:other')
    assert state['create_calls']==1


def test_missing_third_keeps_last_success_and_can_return_in_same_tab(catalog,monkeypatch):
    c,state=catalog
    for pin in ('main','third'):c.remember('https://chatgpt.com/c/'+pin)
    c.open_gpt('gpt:main');original=c._read_target
    def probe(t):
        if t.url.endswith('/third'):return dict(ok=False,unavailable=True,reason='composer_missing')
        return original(t)
    monkeypatch.setattr(c,'_read_target',probe)
    with pytest.raises(ValueError,match='недоступна'):c.open_gpt('gpt:third')
    assert state['tabs'][0].url.endswith('/third')
    assert c.data['selection']['gpt_pin']=='main'  # preference only; target remains failed third, no silent fallback
    c.open_gpt('gpt:main')
    assert state['create_calls']==1


def test_lost_navigation_response_never_creates_second_tab_or_retries_navigation(catalog):
    c,state=catalog
    for pin in ('main','other'):c.remember('https://chatgpt.com/c/'+pin)
    c.open_gpt('gpt:main');state['fail_navigation']=True
    with pytest.raises(TimeoutError):c.open_gpt('gpt:other')
    restored=AutoChatCatalog(c.path)
    # Native URL/pin proves arrival; read-only confirmation is allowed, no second navigate.
    assert restored.open_gpt('gpt:other')[0]=='chatgpt:created-main'
    assert state['create_calls']==1 and [m for m,_ in state['calls']].count('Page.navigate')==1


def test_cold_start_adopts_only_helper_created_target_without_second_create(catalog,monkeypatch):
    c,state=catalog;c.remember('https://chatgpt.com/c/main');running=[False]
    def ws(_):
        if not running[0]:raise ConnectionError('closed')
        return 'ws://browser'
    def boot(**kw):
        assert kw['background'] and kw['windowless']
        running[0]=True
        state['tabs'].append(ChatTarget(9222,'boot-owned','Main',kw['url'],'ws://gpt/main','chatgpt'))
        return dict(started=True,background_target='boot-owned')
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.browser_ws_url',ws)
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.start_bridge_chrome',boot)
    assert c.open_gpt('gpt:main',auto_start=True)==('chatgpt:boot-owned','main')
    assert not state['create_calls'] and len(state['tabs'])==1
    restored=AutoChatCatalog(c.path);assert restored.open_gpt('gpt:main')[0]=='chatgpt:boot-owned'


def test_home_redirect_is_reported_and_explicit_other_selection_reuses_target(catalog,monkeypatch):
    c,state=catalog
    for pin in ('main','other'):c.remember('https://chatgpt.com/c/'+pin)
    c.open_gpt('gpt:main');tab=state['tabs'][0]
    state['tabs'][0]=ChatTarget(9222,tab.target_id,'Home','https://chatgpt.com/',tab.ws_url,'chatgpt')
    c.data['service_tab']['navigation']=dict(state='acknowledged',pin='other',url='https://chatgpt.com/c/other')
    monkeypatch.setattr(c,'_idle_home',lambda t:t.url=='https://chatgpt.com/')
    assert c.open_gpt('gpt:main')[0]=='chatgpt:created-main'
    assert state['create_calls']==1 and len(state['tabs'])==1


def test_real_home_guard_requires_one_empty_composer_no_generation(monkeypatch):
    scripts=[]
    class Client:
        def __init__(self,*a,**k):pass
        def call(self,method,params):assert method=='Emulation.setFocusEmulationEnabled'
        def evaluate(self,js,**kw):scripts.append(js);return False
        def close(self):pass
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.SyncCdp',Client)
    AutoChatCatalog._idle_home(type('T',(),dict(url='https://chatgpt.com/',ws_url='ws://home'))())
    script=r'''const {JSDOM}=require('jsdom'),fs=require('fs'),js=JSON.parse(fs.readFileSync(0,'utf8'));
    const d=new JSDOM('<textarea id="prompt-textarea"></textarea>',{url:'https://chatgpt.com/',runScripts:'outside-only'});
    Object.defineProperty(d.window.document,'readyState',{get:()=> 'complete'});
    d.window.HTMLElement.prototype.getClientRects=()=>[{width:10,height:10}];
    const empty=d.window.eval(js);d.window.document.querySelector('textarea').value='unsent draft';
    const draft=d.window.eval(js);d.window.document.querySelector('textarea').value='';
    d.window.document.body.insertAdjacentHTML('beforeend','<button data-testid="stop-button">Stop</button>');
    const busy=d.window.eval(js);console.log(JSON.stringify([empty,draft,busy]));'''
    result=subprocess.run([shutil.which('node'),'-e',script],input=json.dumps(scripts[0]),text=True,encoding='utf-8',
        capture_output=True,check=True,cwd=Path(__file__).resolve().parents[1]/'desktop_ui',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert json.loads(result.stdout)==[True,False,False]


def test_hidden_legacy_test_survives_restart_and_rediscovery_without_erasing_data(catalog,tmp_path):
    c,state=catalog
    c.remember('https://chatgpt.com/c/legacy-test','Old test')
    c.remember('https://chatgpt.com/c/main','Main')
    record=c.data['chats']['legacy-test']
    record.update(picker_hidden=True,picker_hidden_reason='Confirmed obsolete test')
    c.data['open_receipts']['legacy-test']=dict(state='unconfirmed',target_id='historical-target')
    c._save();original=deepcopy(c.data)
    sessions=tmp_path/'legacy-sessions.json'
    sessions.write_text(json.dumps(dict(chats=[dict(key='Chrome GPT',session_id='legacy-test',title='Rediscovered test')],
        chrome_operations={'legacy-test':dict(state='uncertain',blocked=['original-digest'])})),encoding='utf-8')
    before=sessions.read_bytes()
    state['tabs']=[ChatTarget(9222,'user-tab','Old test','https://chatgpt.com/c/legacy-test','ws://gpt/legacy-test','chatgpt')]
    restored=AutoChatCatalog(c.path,sessions_paths=(sessions,));view=restored.refresh()
    assert 'legacy-test' not in {r['pin'] for r in view['gpt']}
    assert 'main' in {r['pin'] for r in view['gpt']}
    assert restored.data['chats']['legacy-test']==original['chats']['legacy-test']
    assert restored.data['open_receipts']==original['open_receipts']
    assert restored.data['selection']==original['selection'] and sessions.read_bytes()==before
    with pytest.raises(ValueError,match='скрыта'):restored.open_gpt('gpt:legacy-test:user-tab')
    restored.remember('https://chatgpt.com/c/legacy-test','New name')
    assert restored.data['chats']['legacy-test']['picker_hidden'] is True
    assert not state['calls']


def test_switch_reuses_one_connection_lease_but_never_reuses_snapshot(catalog):
    c,state=catalog
    for pin in ('main','other'):c.remember('https://chatgpt.com/c/'+pin)
    c.open_gpt('gpt:main');state.update(connections=[],closed=[],background=[],reads=0)
    key,pin=c.open_gpt('gpt:other')
    assert key=='chatgpt:created-main' and pin=='other'
    assert state['connections']==['ws://gpt/main']
    assert state['closed']==['ws://gpt/main'] and state['background']==[True,False]
    assert state['reads']>=2  # old source guard + FRESH new pin after Page.navigate
    assert c._read_stack is None and c._read_clients=={}


def test_slow_load_keeps_one_connection_and_does_not_accept_old_dom(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/main');state['loading_reads']=3
    c.open_gpt('gpt:main')
    assert state['reads']==4 and state['create_calls']==1
    assert state['background']==[True,False]
    assert c.data['selection']['gpt_pin']=='main'


def test_wrong_pin_releases_scope_and_cannot_be_cached_as_ready(catalog):
    c,state=catalog;c.remember('https://chatgpt.com/c/main');state['opening_wrong_pin']=True
    with pytest.raises(ValueError,match='pin'):c.open_gpt('gpt:main')
    assert state['background']==[True,False]
    assert c._read_stack is None and c._read_clients=={}
    assert c.data['selection'].get('gpt_target_id') is None


def test_historical_user_state_can_leave_but_never_confirms_destination(catalog,monkeypatch):
    c,state=catalog
    for pin in ('main','other'):c.remember('https://chatgpt.com/c/'+pin)
    c.open_gpt('gpt:main');original=c._read_target
    def probe(t):
        if t.url.endswith('/main'):return dict(ok=True,pin='main',draft='',streaming=True,navigation_idle=True)
        return original(t)
    monkeypatch.setattr(c,'_read_target',probe)
    assert c.open_gpt('gpt:other')[1]=='other'
    # Same historical incomplete status is STILL not ready for observation/send.
    with pytest.raises(ValueError,match='не подтвердил'):c.open_gpt('gpt:main',seconds=.01)


def test_real_navigation_guard_does_not_confuse_archive_state_with_live_stop(monkeypatch):
    scripts=[]
    class Client:
        def __init__(self,*a,**k):pass
        def call(self,*a,**k):return {}
        def evaluate(self,js,**kw):scripts.append(js);return {}
        def close(self):pass
    monkeypatch.setattr('cli_dispatcher.auto_transfer_chats.SyncCdp',Client)
    AutoChatCatalog._probe(type('T',(),dict(ws_url='ws://fake'))())
    script=r'''const {JSDOM}=require('jsdom'),fs=require('fs'),js=JSON.parse(fs.readFileSync(0,'utf8'));
    const d=new JSDOM('<main><div data-message-id="u" data-message-author-role="user" data-talvt-turn-state="in_progress">Q</div><div data-message-id="a" data-message-author-role="assistant">A</div></main><textarea id="prompt-textarea"></textarea>',{url:'https://chatgpt.com/c/main',runScripts:'outside-only'});
    d.window.HTMLElement.prototype.getClientRects=()=>[{width:10,height:10}];
    const first=d.window.eval(js);d.window.document.querySelector('main').insertAdjacentHTML('beforeend','<button data-testid="stop-button">Stop</button>');
    const active=d.window.eval(js);d.window.document.querySelector('button').remove();d.window.document.querySelector('textarea').value='draft';
    const draft=d.window.eval(js);console.log(JSON.stringify([first.streaming,first.navigation_idle,active.navigation_idle,draft.navigation_idle]));'''
    result=subprocess.run([shutil.which('node'),'-e',script],input=json.dumps(scripts[0]),text=True,encoding='utf-8',capture_output=True,
        check=True,cwd=Path(__file__).resolve().parents[1]/'desktop_ui',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert json.loads(result.stdout)==[True,True,False,False]
