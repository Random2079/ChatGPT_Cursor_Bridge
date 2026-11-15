"""Execute production read-only JS in old/new synthetic DOM, never a live chat."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from bridge.adapters.base import AdapterAmbiguity
from cli_dispatcher.auto_transfer_cdp import CdpEndpoint
from cli_dispatcher.auto_transfer_dom import snapshot_js


GPT = '''<main><div data-turn-key="user-native">
 <div data-talvt-turn-state="complete">
  <div><h4 data-conversation-role="user">User label</h4><div data-chatgpt-search-message-ids="user-native"><div data-user-message-bubble="true">Question</div></div></div>
  <div data-chatgpt-search-message-ids="assistant-native assistant-native"><h4 data-conversation-role="assistant">Assistant label</h4>
   <div data-chatgpt-selection-conversation-id="gpt-id" data-chatgpt-selection-message-id="assistant-native"><div data-markdown-text-style="assistant-message">@Cursor\nExact task</div></div>
  </div>
 </div></div></main><div class="ProseMirror" contenteditable="true" role="textbox"><p><br class="ProseMirror-trailingBreak"></p></div>'''
CURSOR = '''<div class="agent-panel" data-glass-agent-id="agent-a"><div class="agent-panel-conversation-shell" data-glass-agent-id="agent-a">
 <div data-message-role="human" data-message-id="human-native">Task</div>
 <div data-message-role="ai" data-message-id="ai-native"><div class="agent-transcript-row-markdown" data-message-id="ai-native">Report</div></div>
 <div aria-label="Prompt" contenteditable="true" data-sidebar-file-drop-editor-agent-id="agent-a"><p><br class="ProseMirror-trailingBreak"></p></div>
 </div></div>'''
SIDE = '''<section data-chat-surface="side"><div class="agent-panel-conversation-shell" data-chat-id="side-b">
 <div data-message-id="side-ai" data-message-role="ai">Unrelated side answer</div><div aria-label="Prompt" contenteditable="true">Side draft</div>
 </div></section>'''


def run_dom(kind,html,mutate='',js=None):
    node=shutil.which('node')
    if not node:pytest.skip('Node unavailable')
    script=r'''const {JSDOM}=require('jsdom');const fs=require('fs');const x=JSON.parse(fs.readFileSync(0,'utf8'));
    const d=new JSDOM(x.html,{url:'https://chatgpt.com/c/gpt-id',runScripts:'outside-only'});
    Object.defineProperty(d.window.HTMLElement.prototype,'innerText',{get(){return this.textContent||'\n';}});
    d.window.HTMLElement.prototype.getClientRects=function(){return [{width:20,height:20}];};
    const a=d.window.eval(x.js);d.window.eval(x.mutate);const b=d.window.eval(x.js);
    console.log(JSON.stringify([a,b]));'''
    result=subprocess.run([node,'-e',script],input=json.dumps(dict(html=html,js=js or snapshot_js(kind),mutate=mutate)),
        text=True,encoding='utf-8',capture_output=True,check=True,cwd=Path(__file__).resolve().parents[1]/'desktop_ui',
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return json.loads(result.stdout)


def test_new_gpt_composer_roles_and_message_ids_without_role_labels():
    data,_=run_dom('chatgpt',GPT)
    assert data['ok'] and data['pin']=='gpt-id' and data['draft']==''
    assert [(r['id'],r['role']) for r in data['rows']]==[('user-native','user'),('assistant-native','assistant')]
    assert data['rows'][-1]['text']=='@Cursor\nExact task'
    assert all(r['complete'] for r in data['rows'])


def test_legacy_textarea_and_message_role_still_supported():
    html='<main><div data-message-id="u" data-message-author-role="user">Q</div><div data-message-id="a" data-message-author-role="assistant">A</div></main><textarea id="prompt-textarea"></textarea>'
    data,_=run_dom('chatgpt',html)
    assert data['ok'] and len(data['rows'])==2


@pytest.mark.parametrize('extra',[
 '<textarea id="prompt-textarea"></textarea>',
 '<div class="ProseMirror" role="textbox" contenteditable="true"></div>'])
def test_two_visible_gpt_composers_are_ambiguous(extra):
    data,_=run_dom('chatgpt',GPT+extra)
    assert not data['ok'] and data['reason']=='composer_ambiguous'


def test_hidden_legacy_composer_is_ignored_not_the_first_choice():
    data,_=run_dom('chatgpt','<textarea id="prompt-textarea" style="display:none"></textarea>'+GPT)
    assert data['ok']


@pytest.mark.parametrize('html',[
 '<main><span>Загрузка более ранних сообщений</span></main><textarea id="prompt-textarea"></textarea>',
 '<main><div data-message-role="assistant" data-message-id="not-real">Загрузка более ранних сообщений</div></main><textarea id="prompt-textarea"></textarea>'])
def test_loading_placeholder_never_counts_as_a_message_or_ready_chat(html):
    data,_=run_dom('chatgpt',html)
    assert data['ok'] is False and data['reason']=='history_loading'


def test_loading_older_history_does_not_create_a_fake_tail_turn():
    html=GPT.replace('<main>','<main><span>Загрузка более ранних сообщений</span>')
    data,_=run_dom('chatgpt',html)
    assert data['ok'] and data['history_loading'] and len(data['rows'])==2
    assert data['rows'][-1]['id']=='assistant-native'


@pytest.mark.parametrize('change',[
 'document.querySelector("[data-talvt-turn-state]").setAttribute("data-talvt-turn-state","streaming");',
 'document.querySelector("main").insertAdjacentHTML("beforeend",`<button data-testid="stop-button">Stop</button>`);'])
def test_unfinished_answer_defers_every_turn(change):
    a,b=run_dom('chatgpt',GPT,change)
    assert a['ok'] and b['ok'] and b['streaming']
    assert not any(r['complete'] for r in b['rows'])


def test_duplicate_and_conflicting_ids_fail_closed():
    html=GPT.replace('data-chatgpt-selection-message-id="assistant-native"','data-chatgpt-selection-message-id="different-native"')
    data,_=run_dom('chatgpt',html)
    assert not data['ok']
    html='<main><div data-message-id="same" data-message-role="user">Q</div><div data-message-id="same" data-message-role="assistant">A</div></main><textarea id="prompt-textarea"></textarea>'
    data,_=run_dom('chatgpt',html)
    assert not data['ok']


def test_message_conversation_pin_mismatch_rejected():
    data,_=run_dom('chatgpt',GPT.replace('conversation-id="gpt-id"','conversation-id="different-chat"'))
    assert data['ok'] is False and data['reason']=='message_pin_mismatch'


def test_main_agent_and_side_chat_are_scoped_not_first_prompt():
    data,_=run_dom('cursor',SIDE+CURSOR)
    assert data['ok'] and data['pin']=='agent-a' and data['draft']==''
    assert [r['role'] for r in data['rows']]==['user','assistant']
    assert [r['id'] for r in data['rows']]==['human-native','ai-native']


def test_two_main_agent_prompts_are_ambiguous():
    data,_=run_dom('cursor',CURSOR+CURSOR.replace('agent-a','agent-b'))
    assert not data['ok'] and data['reason']=='cursor_prompt_ambiguous'


def test_explicit_native_cursor_pin_selects_one_of_multiple_panels_and_never_falls_back():
    html=CURSOR+CURSOR.replace('agent-a','agent-b')
    data,_=run_dom('cursor',html,js=snapshot_js('cursor','agent-b'))
    assert data['ok'] and data['pin']=='agent-b'
    data,_=run_dom('cursor',html,js=snapshot_js('cursor','missing'))
    assert not data['ok'] and data['reason']=='cursor_main_chat_missing'
    data,_=run_dom('cursor',CURSOR+CURSOR,js=snapshot_js('cursor','agent-a'))
    assert not data['ok'] and data['reason']=='cursor_prompt_ambiguous'


def test_cursor_keep_alive_cached_shell_is_readable_only_by_exact_pin():
    hidden='<div data-keep-alive-hidden>'+CURSOR+'</div>'
    other=CURSOR.replace('agent-a','agent-b')
    data,_=run_dom('cursor',hidden+other,js=snapshot_js('cursor','agent-a'))
    assert data['ok'] and data['pin']=='agent-a' and data['surface']=='cached'
    assert data['rows'][0]['id']=='human-native'
    data,_=run_dom('cursor',hidden+other)
    assert data['ok'] and data['pin']=='agent-b' and data['surface']=='active'
    data,_=run_dom('cursor',hidden+other,js=snapshot_js('cursor','missing'))
    assert not data['ok'] and data['reason']=='cursor_main_chat_missing'


def test_cursor_tool_activity_cards_do_not_reuse_group_id_as_assistant_messages():
    tools='''<div class="agent-transcript-row-work-group" data-message-id="human-native/t:call-one">
      <div data-message-kind="tool" data-message-role="ai" data-tool-call-id="call-one" data-tool-status="completed"><div role="button">Read file</div></div>
      <div data-message-kind="tool" data-message-role="ai" data-tool-call-id="call-two" data-tool-status="completed"><div role="button">Run check</div></div>
    </div>'''
    html=CURSOR.replace('<div aria-label="Prompt"',tools+'<div aria-label="Prompt"')
    data,_=run_dom('cursor',html)
    assert data['ok'] and not data['streaming']
    assert [r['id'] for r in data['rows']]==['human-native','ai-native']
    # Real duplicate assistant IDs still fail closed; no blanket deduplication.
    duplicated=html.replace('<div aria-label="Prompt"','<div data-message-id="ai-native" data-message-role="ai">Different answer</div><div aria-label="Prompt"')
    data,_=run_dom('cursor',duplicated)
    assert not data['ok'] and data['reason']=='turn_ids_missing_or_ambiguous'


@pytest.mark.parametrize('status',['running','unknown',''])
def test_unfinished_or_unknown_tool_activity_keeps_cursor_busy(status):
    tool=f'<div data-message-kind="tool" data-message-role="ai" data-tool-call-id="call" data-tool-status="{status}">Working</div>'
    html=CURSOR.replace('<div aria-label="Prompt"',tool+'<div aria-label="Prompt"')
    data,_=run_dom('cursor',html)
    assert data['ok'] and data['streaming'] and not any(r['complete'] for r in data['rows'])


def test_unknown_tool_card_is_not_assigned_its_groups_message_id():
    tool='<div data-message-id="group"><div data-message-kind="tool" data-message-role="ai">Unknown tool</div></div>'
    data,_=run_dom('cursor',CURSOR.replace('<div aria-label="Prompt"',tool+'<div aria-label="Prompt"'))
    assert not data['ok'] and data['reason']=='cursor_tool_id_missing'


@pytest.mark.parametrize('html',[
 CURSOR.replace(' data-glass-agent-id="agent-a"','').replace(' data-sidebar-file-drop-editor-agent-id="agent-a"',''),
 CURSOR.replace('data-sidebar-file-drop-editor-agent-id="agent-a"','data-sidebar-file-drop-editor-agent-id="other"')])
def test_missing_or_mismatched_cursor_chat_id_is_never_synthesized(html):
    data,_=run_dom('cursor',html)
    assert not data['ok'] and data['reason'].startswith('cursor_chat_id_')


def test_cursor_pin_changes_when_owner_changes_active_chat_without_switching_it():
    a,b=run_dom('cursor',CURSOR,"document.querySelectorAll('[data-glass-agent-id]').forEach(e=>e.setAttribute('data-glass-agent-id','agent-b'));document.querySelector('[aria-label=Prompt]').setAttribute('data-sidebar-file-drop-editor-agent-id','agent-b');")
    assert a['ok'] and b['ok'] and a['pin']=='agent-a' and b['pin']=='agent-b'
    endpoint=CdpEndpoint.__new__(CdpEndpoint)
    endpoint.kind='cursor';endpoint.pin='agent-a'
    endpoint.adapter=SimpleNamespace(_cdp=SimpleNamespace(call=lambda *a,**k:None,evaluate=lambda *a,**k:b))
    with pytest.raises(AdapterAmbiguity):endpoint.read()


def test_draft_text_and_spaces_are_not_cleared_as_empty_editor_artifact():
    html=CURSOR.replace('<p><br class="ProseMirror-trailingBreak"></p>','<p> </p>')
    data,_=run_dom('cursor',html)
    assert data['ok'] and data['draft']==' '


def cached_chat(pin,hidden=False):
    transcript,composer=GPT.replace('gpt-id',pin).replace('user-native','user-'+pin).replace('assistant-native','assistant-'+pin).split('</main>')
    transcript=transcript.removeprefix('<main>')
    return f'<main id="surface-{pin}" style="display:{"none" if hidden else "block"}"><div data-chatgpt-conversation-selection-target="{pin}">{transcript}</div><div data-map-composer-conversation="{pin}">{composer}</div></main>'


def test_switching_two_gpt_chats_ignores_cached_hidden_old_main_and_composer():
    html=cached_chat('gpt-id')+cached_chat('gpt-b',hidden=True)
    switch="document.getElementById('surface-gpt-id').style.display='none';document.getElementById('surface-gpt-b').style.display='block';history.replaceState(null,'','/c/gpt-b');"
    a,b=run_dom('chatgpt',html,switch)
    assert a['ok'] and a['pin']=='gpt-id'
    assert b['ok'] and b['pin']=='gpt-b'
    assert [r['id'] for r in b['rows']]==['user-gpt-b','assistant-gpt-b']
    endpoint=CdpEndpoint.__new__(CdpEndpoint);endpoint.kind='chatgpt';endpoint.pin='gpt-id'
    endpoint.adapter=SimpleNamespace(_cdp=SimpleNamespace(call=lambda *a,**k:None,evaluate=lambda *a,**k:b))
    with pytest.raises(AdapterAmbiguity,match='expected=gpt-id; actual=gpt-b'):endpoint.read()


def test_visible_message_editor_is_not_the_chat_composer():
    html=cached_chat('gpt-id').replace('<div data-markdown-text-style="assistant-message">@Cursor\nExact task</div>',
       '<div data-markdown-copy-content="true"><div class="ProseMirror" role="textbox" contenteditable="true">@Cursor\nExact task</div></div>')
    a,_=run_dom('chatgpt',cached_chat('gpt-old',hidden=True)+html)
    assert a['ok'] and a['pin']=='gpt-id'
    assert a['rows'][-1]['text']=='@Cursor\nExact task'


def test_true_visible_conversation_scope_mismatch_is_not_silently_rebound():
    html=cached_chat('gpt-id').replace('selection-target="gpt-id"','selection-target="gpt-other"')
    a,_=run_dom('chatgpt',html)
    assert not a['ok'] and a['reason']=='conversation_scope_pin_mismatch'
    assert a['expectedPin']=='gpt-id' and a['actualPin']=='gpt-other'


def test_foreign_message_inside_active_chat_is_still_rejected_with_exact_ids():
    html=cached_chat('gpt-id').replace('selection-conversation-id="gpt-id"','selection-conversation-id="old-chat"')
    a,_=run_dom('chatgpt',html)
    assert not a['ok'] and a['reason']=='message_pin_mismatch'
    assert a['expectedPin']=='gpt-id' and a['actualPin']=='old-chat'


def test_image_only_user_turn_keeps_native_id_without_fabricated_text():
    html=GPT.replace('<div data-user-message-bubble="true">Question</div>','<button><img src="data:image/png;base64,AA=="/></button>')
    a,_=run_dom('chatgpt',html)
    assert a['ok'] and a['rows'][0]['id']=='user-native'
    assert a['rows'][0]['role']=='user' and a['rows'][0]['text']=='' and a['rows'][0]['non_text']
    assert a['rows'][1]['text']=='@Cursor\nExact task'


def test_unknown_empty_user_markup_is_not_assumed_to_be_an_attachment():
    html=GPT.replace('<div data-user-message-bubble="true">Question</div>','<div></div>')
    a,_=run_dom('chatgpt',html)
    assert not a['ok'] and a['reason']=='message_content_missing'
    assert a['identity_verified'] and a['pin']=='gpt-id' and a['messageId']=='user-native'


def test_cancelled_historical_user_turn_does_not_mark_completed_gpt_answer_streaming():
    cancelled='<div data-talvt-turn-state="cancelled"><div data-message-author-role="user" data-message-id="cancelled-user">Cancelled request</div></div>'
    html=GPT.replace('<main>','<main>'+cancelled,1)
    data,_=run_dom('chatgpt',html)
    assert data['ok'] and not data['streaming'] and all(r['complete'] for r in data['rows'])
    # Genuine Stop and cancelled ASSISTANT remain a block.
    data,_=run_dom('chatgpt',html.replace('</main>','<button data-testid="stop-button">Stop</button></main>'))
    assert data['streaming']
    data,_=run_dom('chatgpt',html.replace('data-message-author-role="user" data-message-id="cancelled-user"','data-message-author-role="assistant" data-message-id="cancelled-assistant"'))
    assert data['streaming'] and not data['rows'][0]['complete']


@pytest.mark.parametrize('media',['<img src="x">','<video></video>','<audio></audio>',
 '<div data-dil-attachment="file">@Cursor\nMisleading file name</div>'])
@pytest.mark.parametrize('role',['user','assistant'])
def test_native_dil_media_keeps_pin_and_id_without_routing_attachment_label(media,role):
    html=f'''<main><div data-talvt-turn-state="complete" data-dil-message-id="dil-1">
     <h4 data-conversation-role="{role}">Role label</h4>{media}</div></main>
     <textarea id="prompt-textarea"></textarea>'''
    a,_=run_dom('chatgpt',html)
    assert a['ok'] and a['identity_verified'] and a['pin']=='gpt-id'
    assert a['rows']==[dict(id='dil-1',role=role,text='',complete=True,non_text=True)]


def test_empty_explicit_text_container_is_not_a_command():
    a,_=run_dom('chatgpt',GPT.replace('Question','').replace('@Cursor\nExact task',''))
    assert a['ok'] and all(r['text']=='' and r['non_text'] for r in a['rows'])


def test_assistant_image_wrapper_label_is_not_a_text_command():
    html=GPT.replace('<div data-markdown-text-style="assistant-message">@Cursor\nExact task</div>',
        '<img src="x"><button>@Cursor\nMisleading attachment title</button>')
    a,_=run_dom('chatgpt',html)
    assert a['ok'] and a['rows'][-1]['non_text'] and a['rows'][-1]['text']==''


def test_missing_content_does_not_hide_foreign_pin_or_unknown_turn_id():
    a,_=run_dom('chatgpt',GPT.replace('<div data-user-message-bubble="true">Question</div>','<div></div>').replace('conversation-id="gpt-id"','conversation-id="foreign"'))
    assert not a['ok'] and a['reason']=='message_pin_mismatch' and not a.get('identity_verified')
    a,_=run_dom('chatgpt','<main><div><h4 data-conversation-role="assistant">Assistant</h4><img src="x"></div></main><textarea id="prompt-textarea"></textarea>')
    assert not a['ok']  # No invented ID for media.


@pytest.mark.parametrize('foreign',[False,True])
def test_action_guard_distinguishes_content_failure_from_pin_and_never_runs_action(foreign):
    from threading import Event
    from cli_dispatcher.auto_transfer_cdp import PinnedCdp
    expressions=[]
    raw=SimpleNamespace(evaluate=lambda x,**k:expressions.append(x))
    endpoint=SimpleNamespace(kind='chatgpt',pin='gpt-id',owner=SimpleNamespace(cancel=Event(),auth=None))
    PinnedCdp(raw,endpoint).evaluate('(()=>{throw Error("UNSAFE_ACTION_RAN")})()')
    script='(()=>{try{return '+expressions[0]+';}catch(e){return {error:e.message};}})()'
    html=GPT.replace('<div data-user-message-bubble="true">Question</div>','<div></div>')
    if foreign:html=html.replace('conversation-id="gpt-id"','conversation-id="foreign"')
    result,_=run_dom('chatgpt',html,js=script)
    assert 'UNSAFE_ACTION_RAN' not in result['error']
    assert ('auto_transfer_pin_unverified' if foreign else 'auto_transfer_content_unverified') in result['error']
    if not foreign:assert 'message=user-native' in result['error']
