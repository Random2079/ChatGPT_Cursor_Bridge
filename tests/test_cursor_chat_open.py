"""Offline sidebar open + exact editor identity. No real CDP, input or send."""
import json
import subprocess
import time
from pathlib import Path

import pytest

from cli_dispatcher.automatic_cursor import AutomaticCursor, cursor_open_script, open_cursor_chat


def test_sidebar_open_real_scripts_fail_closed_and_preserve_drafts():
    harness = r'''
const {JSDOM}=require('jsdom'),assert=require('node:assert/strict');
const scripts=JSON.parse(require('fs').readFileSync(0,'utf8'));
const panel=(pin,draft='')=>'<div class="agent-panel"><div aria-label="Prompt" contenteditable="true" data-sidebar-file-drop-editor-agent-id="'+pin+'">'+draft+'</div></div>';
for(const scenario of ['open','different_chat','missing','duplicate','draft','target_draft','two_editors','duplicate_sidebar','already_open','old_shell','busy','foreign_stop']){
 const dom=new JSDOM('<div data-sidebar-file-drop-agent-id="wanted">Bridge test</div><main>'+panel('empty-state-draft',scenario==='draft'?'keep me':'')+'</main>',{runScripts:'outside-only'});
 const w=dom.window,proto=w.HTMLElement.prototype;
 proto.getClientRects=()=>[{}];
 Object.defineProperty(proto,'isContentEditable',{get(){return this.getAttribute('contenteditable')==='true'}});
 let clicks=0;
 const main=w.document.querySelector('main');
 if(scenario==='already_open')main.innerHTML=panel('wanted');
 if(scenario==='target_draft')main.innerHTML=panel('wanted','private draft');
 if(scenario==='busy'){main.innerHTML=panel('wanted');main.querySelector('.agent-panel').insertAdjacentHTML('beforeend','<button aria-label="Stop">Stop</button>');}
 if(scenario==='foreign_stop'){main.innerHTML=panel('other');main.querySelector('.agent-panel').insertAdjacentHTML('beforeend','<button aria-label="Stop">Stop</button>');}
 if(scenario==='duplicate_sidebar')w.document.body.insertAdjacentHTML('beforeend','<div data-sidebar-file-drop-agent-id="wanted">Duplicate</div>');
 w.document.querySelector('[data-sidebar-file-drop-agent-id]').addEventListener('click',()=>{
  clicks++;
  if(scenario==='missing')return;
  main.innerHTML=scenario==='different_chat'?panel('other'):panel('wanted');
  if(scenario==='duplicate')main.innerHTML+=panel('wanted');
  if(scenario==='two_editors')main.querySelector('.agent-panel').insertAdjacentHTML('beforeend',panel('wanted').replace('<div class="agent-panel">','<div>'));
  if(scenario==='old_shell')main.innerHTML='<div class="agent-panel" data-glass-agent-id="wanted"><div class="agent-panel-conversation-shell" data-glass-agent-id="wanted">'+panel('wanted')+'</div></div>';
 });
 w.document.execCommand=()=>{throw Error('no insertion allowed')};
 proto.focus=()=>{throw Error('no focus allowed')};
 const before=main.innerHTML;
 const first=w.eval(scripts.open);
 const result=w.eval(scripts.probe);
 const expected=['open','already_open','old_shell','foreign_stop'].includes(scenario);
 assert.equal(result.ok,expected,scenario+JSON.stringify(result));
 if(expected)assert.equal(result.pin,'wanted');
 assert.equal(clicks,['draft','target_draft','already_open','duplicate_sidebar','busy'].includes(scenario)?0:1,scenario);
 if(['draft','target_draft','busy'].includes(scenario))assert.equal(main.innerHTML,before);
 dom.window.close();
}
'''
    subprocess.run(['node', '-e', harness], input=json.dumps({
        'open': cursor_open_script('wanted', click=True), 'probe': cursor_open_script('wanted')}),
        text=True, check=True, cwd=Path(__file__).resolve().parents[1] / 'desktop_ui', timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


class OpenPage:
    def __init__(self, results):
        self.results = iter(results)
        self.scripts = []
        self.calls = []
        self.closed = False

    def evaluate(self, js, **_):
        self.scripts.append(js)
        result = next(self.results)
        if isinstance(result, Exception):
            raise result
        return result

    def call(self, method, params, **_):
        self.calls.append(method)
        assert method == 'Emulation.setFocusEmulationEnabled'

    def close(self):
        self.closed = True


def row(pin='wanted', available=False):
    return dict(key='cursor-chat:wb:'+pin, pin=pin, target_id='wb', title=pin,
                available=available, selectable=True, ws_url='ws://offline')


def test_sidebar_open_clicks_the_inner_button_once():
    harness = r'''
const {JSDOM}=require('jsdom'),assert=require('node:assert/strict');
const open=JSON.parse(require('fs').readFileSync(0,'utf8'));
const dom=new JSDOM('<div data-sidebar-file-drop-agent-id="wanted"><div role="button">Chat</div></div><main></main>',{runScripts:'outside-only'});
const w=dom.window,proto=w.HTMLElement.prototype;
proto.getClientRects=()=>[{}];
Object.defineProperty(proto,'isContentEditable',{get(){return this.getAttribute('contenteditable')==='true'}});
let clicks=0;
w.document.querySelector('[role="button"]').addEventListener('click',()=>{
 clicks++;
 w.document.querySelector('main').innerHTML='<div class="agent-panel"><div aria-label="Prompt" contenteditable="true" data-sidebar-file-drop-editor-agent-id="wanted"></div></div>';
});
w.document.querySelector('[data-sidebar-file-drop-agent-id]').addEventListener('click',()=>{throw Error('wrapper')});
assert.equal(w.eval(open).reason,'opening');
assert.equal(clicks,1);
assert.equal(w.eval(open.replace('const openChat=true','const openChat=false')).pin,'wanted');
dom.window.close();
'''
    subprocess.run(['node', '-e', harness], input=json.dumps(cursor_open_script('wanted', click=True)),
        text=True, check=True, cwd=Path(__file__).resolve().parents[1] / 'desktop_ui', timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def test_bounded_opener_clicks_once_checks_exact_pin_and_closes_client(monkeypatch):
    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.sleep', lambda _: None)
    page = OpenPage([dict(ok=False, reason='opening'), dict(ok=False, reason='panel_not_found'),
                     dict(ok=True, pin='wanted')])
    open_cursor_chat(row(), open_client=lambda _: page)
    assert len(page.scripts) == 3
    assert sum('const openChat=true;' in js for js in page.scripts) == 1
    assert page.closed and set(page.calls) == {'Emulation.setFocusEmulationEnabled'}


def test_lost_click_ack_is_reconciled_only_by_reading_without_second_click(monkeypatch):
    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.sleep', lambda _: None)
    page = OpenPage([TimeoutError('ack lost'), dict(ok=True, pin='wanted')])
    open_cursor_chat(row(), open_client=lambda _: page)
    assert len(page.scripts) == 2
    assert sum('const openChat=true;' in js for js in page.scripts) == 1
    assert page.closed


@pytest.mark.parametrize('result', [dict(ok=False, reason='draft_exists'),
    dict(ok=False, reason='ambiguous'), dict(ok=False, reason='panel_not_found'),
    dict(ok=True, pin='other'), None])
def test_unconfirmed_open_refuses_without_send_or_insertion(result):
    page = OpenPage([result])
    with pytest.raises(ValueError, match='не подтверждён'):
        open_cursor_chat(row(), open_client=lambda _: page, seconds=0)
    assert page.closed and len(page.scripts) == 1


def test_select_inactive_opens_then_verifies_roster_without_touching_other_files(tmp_path, monkeypatch):
    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.sleep', lambda _: None)
    state = {'rows': [row('old', True), row()]}
    def opened(_):
        assert chosen._busy
        page = OpenPage([dict(ok=False, reason='opening'), dict(ok=True, pin='wanted')])
        state['rows'] = [row('old', False), row('wanted', True)]
        return page
    chosen = AutomaticCursor(tmp_path/'choice.json', list_chats=lambda: state['rows'], open_client=opened)
    chosen.select(row('old')['key'])
    chosen.select(row()['key'])
    assert chosen.pin == 'wanted' and chosen.available and not chosen._busy
    assert chosen.inserts == chosen.sends == 0
    assert set(p.name for p in tmp_path.iterdir()) == {'choice.json'}


def test_missing_chat_keeps_an_explicit_choice_when_the_panel_does_not_mount(tmp_path, monkeypatch):
    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.sleep', lambda _: None)
    calls = {'n': 0}

    def monotonic():
        calls['n'] += 1
        return 0 if calls['n'] == 1 else 100

    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.monotonic', monotonic)
    path = tmp_path / 'choice.json'
    page = OpenPage([dict(ok=False, reason='panel_not_found')])
    chosen = AutomaticCursor(path, list_chats=lambda: [row('wanted')], open_client=lambda _: page)
    chosen.pin = 'missing'
    chosen.target_id = 'old-window'
    chosen.title = 'Bridge_test_1'
    chosen.available = False
    chosen.reason = 'not_in_window'
    before = int(time.time() * 1000)
    chosen.select(row('wanted')['key'])
    assert chosen.pin == 'wanted' and chosen.target_id == 'wb' and chosen.title == 'wanted'
    assert chosen.available is False and chosen.reason == 'panel_not_found'
    assert chosen.bound_at_ms >= before and chosen.inserts == chosen.sends == 0
    assert json.loads(path.read_text(encoding='utf-8'))['pin'] == 'wanted'
    assert chosen.verify() is False and len(page.scripts) == 1


def test_draft_still_refuses_to_replace_a_missing_chat(tmp_path):
    path = tmp_path / 'choice.json'
    page = OpenPage([dict(ok=False, reason='draft_exists')])
    chosen = AutomaticCursor(path, list_chats=lambda: [row('wanted')], open_client=lambda _: page)
    chosen.pin = 'missing'
    chosen.target_id = 'old-window'
    chosen.available = False
    chosen.reason = 'not_in_window'
    with pytest.raises(ValueError, match='draft_exists'):
        chosen.select(row('wanted')['key'])
    assert chosen.pin == 'missing' and not path.exists() and len(page.scripts) == 1


def test_failed_open_does_not_replace_saved_pin_or_repeat_on_verify(tmp_path):
    path = tmp_path/'choice.json'
    state = {'rows': [row('old', True)]}
    page = OpenPage([dict(ok=False, reason='draft_exists')])
    chosen = AutomaticCursor(path, list_chats=lambda: state['rows'], open_client=lambda _: page)
    chosen.select(row('old')['key'])
    before = path.read_bytes()
    state['rows'] = [row('old', False), row()]
    with pytest.raises(ValueError, match='draft_exists'):
        chosen.select(row()['key'])
    assert path.read_bytes() == before and chosen.pin == 'old' and not chosen.available
    assert not chosen.verify()  # Read-only polling must never click the sidebar.
    assert len(page.scripts) == 1 and chosen.inserts == chosen.sends == 0


def test_reopen_saved_pin_on_new_target_only_after_identity_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr('cli_dispatcher.automatic_cursor.time.sleep', lambda _: None)
    state = {'rows': [row('wanted', True)]}
    chosen = AutomaticCursor(tmp_path/'choice.json', list_chats=lambda: state['rows'])
    chosen.select(row()['key'])
    saved_key = chosen.key
    moved = dict(row(), target_id='new-wb', key='cursor-chat:new-wb:wanted')
    state['rows'] = [moved]
    def opened(item):
        assert item['target_id'] == 'new-wb'
        state['rows'] = [dict(moved, available=True)]
        return OpenPage([dict(ok=True, pin='wanted')])
    chosen.open_client = opened
    chosen.select(saved_key)
    assert chosen.pin == 'wanted' and chosen.target_id == 'new-wb' and chosen.available


def test_panel_lost_after_open_never_leaves_previous_selection_ready(tmp_path):
    path = tmp_path/'choice.json'
    state = {'rows': [row('old', True)]}
    chosen = AutomaticCursor(path, list_chats=lambda: state['rows'],
        open_client=lambda _: OpenPage([dict(ok=True, pin='wanted')]))
    chosen.select(row('old')['key'])
    before = path.read_bytes()
    state['rows'] = [row('old', False), row('wanted', False)]
    with pytest.raises(ValueError, match='неоднозначен'):
        chosen.select(row()['key'])
    assert chosen.pin == 'old' and not chosen.available and chosen.reason == 'panel_not_found'
    assert path.read_bytes() == before and chosen.inserts == chosen.sends == 0
